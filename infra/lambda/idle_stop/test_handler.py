"""Run with: python -m pytest infra/lambda/idle_stop -q"""
# ruff: noqa: S101

from datetime import UTC, datetime, timedelta
from typing import Any

import handler as idle
import pytest
from handler import Usage, decide

NOW = datetime.now(UTC)


@pytest.mark.parametrize(
    ("usage", "stop", "reason"),
    [
        (Usage(30, 0, 0, 1.0), False, "started 30 minutes ago"),
        (Usage(120, 3, 0, 1.0), False, "3 API requests"),
        (Usage(120, 0, 2, 1.0), False, "2 jobs finished"),
        (Usage(120, 0, 0, None), False, "no CPU data"),
        (Usage(120, 0, 0, 55.0), False, "CPU reached 55.0%"),
        (Usage(120, 0, 0, 4.2), True, "idle for 60 minutes"),
    ],
)
def test_decide(usage: Usage, stop: bool, reason: str) -> None:
    decision, why = decide(usage, 60, 20)
    assert decision is stop
    assert reason in why


class FakeAutoScaling:
    def __init__(self, desired: int, instances: list[str]) -> None:
        self.desired, self.instances = desired, instances
        self.updates: list[dict[str, Any]] = []

    def describe_auto_scaling_groups(self, AutoScalingGroupNames: list[str]) -> dict[str, Any]:
        group = {"DesiredCapacity": self.desired, "Instances": [{"InstanceId": i} for i in self.instances]}
        return {"AutoScalingGroups": [group]}

    def update_auto_scaling_group(self, **kwargs: Any) -> None:
        self.updates.append(kwargs)


class FakeEc2:
    def __init__(self, launched: list[datetime]) -> None:
        self.launched = launched

    def describe_instances(self, InstanceIds: list[str]) -> dict[str, Any]:
        instances = [{"InstanceId": i, "LaunchTime": t} for i, t in zip(InstanceIds, self.launched, strict=False)]
        return {"Reservations": [{"Instances": instances}]}


class FakeCloudWatch:
    def __init__(self, requests: list[float], cpu: list[float]) -> None:
        self.values = {"requests": requests, "jobs": [], "cpu": cpu}
        self.queries: list[dict[str, Any]] = []

    def get_metric_data(self, MetricDataQueries: list[dict[str, Any]], StartTime: datetime, EndTime: datetime) -> Any:
        assert EndTime - StartTime == timedelta(minutes=60)
        self.queries = MetricDataQueries
        return {"MetricDataResults": [{"Id": q["Id"], "Values": self.values[q["Id"]]} for q in MetricDataQueries]}


class FakeRds:
    def __init__(self, error: str | None = None) -> None:
        self.error = error
        self.stopped: list[str] = []

    def stop_db_instance(self, DBInstanceIdentifier: str) -> None:
        if self.error:
            exc = RuntimeError(self.error)
            exc.response = {"Error": {"Code": self.error}}  # type: ignore[attr-defined]
            raise exc
        self.stopped.append(DBInstanceIdentifier)


@pytest.fixture(autouse=True)
def env(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {"ASG_NAME": "cloudguard", "DB_INSTANCE_ID": "cloudguard", "METRIC_NAMESPACE": "CloudGuard"}
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("IDLE_MINUTES", "60")


def run(group: FakeAutoScaling, ec2: FakeEc2, cloudwatch: FakeCloudWatch, rds: FakeRds) -> dict[str, Any]:
    return idle.handler({}, None, group, ec2, cloudwatch, rds)


def test_scales_an_idle_group_to_zero_and_stops_the_database() -> None:
    group, rds = FakeAutoScaling(1, ["i-1"]), FakeRds()
    cloudwatch = FakeCloudWatch([0, 0], [3.0, 5.5])
    result = run(group, FakeEc2([NOW - timedelta(hours=3)]), cloudwatch, rds)
    assert result["action"] == "stopped"
    assert group.updates == [{"AutoScalingGroupName": "cloudguard", "MinSize": 0, "DesiredCapacity": 0}]
    assert (rds.stopped, result["database"]) == (["cloudguard"], "stopping")
    cpu = next(q for q in cloudwatch.queries if q["Id"] == "cpu")["MetricStat"]["Metric"]
    assert cpu["Dimensions"] == [{"Name": "AutoScalingGroupName", "Value": "cloudguard"}]


def test_keeps_a_used_group_running() -> None:
    group = FakeAutoScaling(2, ["i-1", "i-2"])
    result = run(group, FakeEc2([NOW - timedelta(hours=3)] * 2), FakeCloudWatch([4], [3.0]), FakeRds())
    assert (result["action"], group.updates) == ("none", [])


def test_a_new_instance_counts_as_a_fresh_start() -> None:
    launched = [NOW - timedelta(hours=3), NOW - timedelta(minutes=10)]
    result = run(FakeAutoScaling(2, ["i-1", "i-2"]), FakeEc2(launched), FakeCloudWatch([], [2.0]), FakeRds())
    assert (result["action"], result["reason"]) == ("none", "started 10 minutes ago")


def test_a_pending_instance_counts_as_a_fresh_start() -> None:
    result = run(FakeAutoScaling(1, []), FakeEc2([]), FakeCloudWatch([], [2.0]), FakeRds())
    assert result["reason"] == "started 0 minutes ago"


def test_dry_run_only_reports(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRY_RUN", "true")
    group = FakeAutoScaling(1, ["i-1"])
    result = run(group, FakeEc2([NOW - timedelta(hours=3)]), FakeCloudWatch([], [2.0]), FakeRds())
    assert (result["action"], group.updates) == ("would_stop", [])


def test_a_group_at_zero_stops_a_database_that_restarted() -> None:
    group, rds = FakeAutoScaling(0, []), FakeRds()
    result = run(group, FakeEc2([]), FakeCloudWatch([], []), rds)
    assert result["reason"] == "the group is already at zero instances"
    assert (result["action"], result["database"]) == ("none", "stopping")
    assert (rds.stopped, group.updates) == (["cloudguard"], [])


def test_a_group_at_zero_leaves_a_stopped_database_alone() -> None:
    result = run(FakeAutoScaling(0, []), FakeEc2([]), FakeCloudWatch([], []), FakeRds("InvalidDBInstanceState"))
    assert result["database"] == "not stopped: InvalidDBInstanceState"


def test_dry_run_at_zero_does_not_stop_the_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRY_RUN", "true")
    rds = FakeRds()
    result = run(FakeAutoScaling(0, []), FakeEc2([]), FakeCloudWatch([], []), rds)
    assert (rds.stopped, result["database"]) == ([], "would stop if running")


def test_a_database_that_cannot_stop_is_reported() -> None:
    rds = FakeRds("InvalidDBInstanceState")
    result = run(FakeAutoScaling(1, ["i-1"]), FakeEc2([NOW - timedelta(hours=3)]), FakeCloudWatch([], [1.0]), rds)
    assert (result["action"], result["database"]) == ("stopped", "not stopped: InvalidDBInstanceState")
