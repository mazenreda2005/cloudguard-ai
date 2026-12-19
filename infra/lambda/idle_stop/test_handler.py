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


class FakeEc2:
    def __init__(self, state: str, launched: datetime) -> None:
        self.state, self.launched = state, launched
        self.stopped: list[str] = []

    def describe_instances(self, InstanceIds: list[str]) -> dict[str, Any]:
        instance = {"InstanceId": InstanceIds[0], "State": {"Name": self.state}, "LaunchTime": self.launched}
        return {"Reservations": [{"Instances": [instance]}]}

    def stop_instances(self, InstanceIds: list[str]) -> None:
        self.stopped += InstanceIds


class FakeCloudWatch:
    def __init__(self, requests: list[float], cpu: list[float]) -> None:
        self.values = {"requests": requests, "jobs": [], "cpu": cpu}
        self.queries: list[dict[str, Any]] = []

    def get_metric_data(self, MetricDataQueries: list[dict[str, Any]], StartTime: datetime, EndTime: datetime) -> Any:
        assert EndTime - StartTime == timedelta(minutes=60)
        self.queries = MetricDataQueries
        return {"MetricDataResults": [{"Id": q["Id"], "Values": self.values[q["Id"]]} for q in MetricDataQueries]}


@pytest.fixture(autouse=True)
def env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {"INSTANCE_ID": "i-123", "METRIC_NAMESPACE": "CloudGuard", "IDLE_MINUTES": "60"}.items():
        monkeypatch.setenv(name, value)


def test_stops_an_idle_instance() -> None:
    ec2, cloudwatch = FakeEc2("running", NOW - timedelta(hours=3)), FakeCloudWatch([0, 0], [3.0, 5.5])
    result = idle.handler({}, None, ec2, cloudwatch)
    assert (result["action"], ec2.stopped) == ("stopped", ["i-123"])
    cpu = next(q for q in cloudwatch.queries if q["Id"] == "cpu")["MetricStat"]["Metric"]
    assert cpu["Dimensions"] == [{"Name": "InstanceId", "Value": "i-123"}]


def test_keeps_a_used_instance_running() -> None:
    ec2 = FakeEc2("running", NOW - timedelta(hours=3))
    result = idle.handler({}, None, ec2, FakeCloudWatch([4], [3.0]))
    assert (result["action"], ec2.stopped) == ("none", [])


def test_dry_run_only_reports(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRY_RUN", "true")
    ec2 = FakeEc2("running", NOW - timedelta(hours=3))
    assert idle.handler({}, None, ec2, FakeCloudWatch([], [2.0]))["action"] == "would_stop"
    assert ec2.stopped == []


def test_ignores_a_stopped_instance() -> None:
    ec2 = FakeEc2("stopped", NOW - timedelta(hours=3))
    assert idle.handler({}, None, ec2, FakeCloudWatch([], []))["reason"] == "the instance is stopped"
