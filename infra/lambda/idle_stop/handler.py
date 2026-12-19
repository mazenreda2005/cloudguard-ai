"""Scale CloudGuard to zero when nobody has used it for a while.

EventBridge runs this every 15 minutes. The Auto Scaling group is set to 0 instances and the RDS database is
stopped only when all of these hold over the last IDLE_MINUTES:
  - no instance in the group started within that window (a fresh start is never stopped),
  - the API served no requests (the load balancer's health check is not logged, so it does not count),
  - no queued job finished,
  - the group's CPU never went above CPU_LIMIT percent in any 5-minute period (a scan or evaluation keeps it busy).
Missing CPU data counts as busy, so the function never stops a group it cannot see.
Every decision is logged as one JSON line in CloudWatch Logs.
Start again with scripts/aws-start.ps1, which starts the database and sets the group back to one instance.
"""

import json
import logging
import os
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

logger = logging.getLogger()
logger.setLevel(logging.INFO)
PERIOD = 300


@dataclass(frozen=True)
class Usage:
    uptime_minutes: float
    requests: float
    jobs: float
    cpu_peak: float | None


def decide(usage: Usage, idle_minutes: int, cpu_limit: float) -> tuple[bool, str]:
    """Return whether to stop, and why. Kept free of AWS calls so it can be tested directly."""
    if usage.uptime_minutes < idle_minutes:
        return False, f"started {usage.uptime_minutes:.0f} minutes ago"
    if usage.requests > 0:
        return False, f"{usage.requests:.0f} API requests in the last {idle_minutes} minutes"
    if usage.jobs > 0:
        return False, f"{usage.jobs:.0f} jobs finished in the last {idle_minutes} minutes"
    if usage.cpu_peak is None:
        return False, "no CPU data, so the group may be busy"
    if usage.cpu_peak >= cpu_limit:
        return False, f"CPU reached {usage.cpu_peak:.1f}%"
    return True, f"idle for {idle_minutes} minutes (CPU peak {usage.cpu_peak:.1f}%)"


def _query(query_id: str, namespace: str, name: str, stat: str, dimensions: list[dict[str, str]]) -> dict[str, Any]:
    metric = {"Namespace": namespace, "MetricName": name, "Dimensions": dimensions}
    return {"Id": query_id, "MetricStat": {"Metric": metric, "Period": PERIOD, "Stat": stat}}


def measure(cloudwatch: Any, group: str, namespace: str, launched: datetime, now: datetime, minutes: int) -> Usage:
    dimensions = [{"Name": "AutoScalingGroupName", "Value": group}]
    response = cloudwatch.get_metric_data(
        MetricDataQueries=[
            _query("requests", namespace, "ApiRequests", "Sum", []),
            _query("jobs", namespace, "JobsFinished", "Sum", []),
            _query("cpu", "AWS/EC2", "CPUUtilization", "Maximum", dimensions),
        ],
        StartTime=now - timedelta(minutes=minutes),
        EndTime=now,
    )
    values = {result["Id"]: result["Values"] for result in response["MetricDataResults"]}
    cpu = values.get("cpu") or []
    return Usage(
        uptime_minutes=(now - launched).total_seconds() / 60,
        requests=sum(values.get("requests") or []),
        jobs=sum(values.get("jobs") or []),
        cpu_peak=max(cpu) if cpu else None,
    )


def newest_launch(ec2: Any, instance_ids: list[str], now: datetime) -> datetime:
    """The latest launch time in the group. An instance that is not described yet counts as just started."""
    if not instance_ids:
        return now
    reservations = ec2.describe_instances(InstanceIds=instance_ids)["Reservations"]
    times = [instance["LaunchTime"] for reservation in reservations for instance in reservation["Instances"]]
    return max(times) if len(times) == len(instance_ids) else now


def stop_database(rds: Any, identifier: str) -> str:
    try:
        rds.stop_db_instance(DBInstanceIdentifier=identifier)
    except Exception as exc:  # botocore error classes exist only on a live client
        code = getattr(exc, "response", {}).get("Error", {}).get("Code", exc.__class__.__name__)
        return f"not stopped: {code}"
    return "stopping"


def handler(
    event: dict[str, Any],
    context: Any,
    autoscaling: Any = None,
    ec2: Any = None,
    cloudwatch: Any = None,
    rds: Any = None,
) -> dict[str, Any]:
    if autoscaling is None or ec2 is None or cloudwatch is None or rds is None:
        import boto3

        autoscaling, ec2 = boto3.client("autoscaling"), boto3.client("ec2")
        cloudwatch, rds = boto3.client("cloudwatch"), boto3.client("rds")
    group_name = os.environ["ASG_NAME"]
    database = os.environ["DB_INSTANCE_ID"]
    minutes = int(os.environ.get("IDLE_MINUTES", "60"))
    cpu_limit = float(os.environ.get("CPU_LIMIT", "20"))
    dry_run = os.environ.get("DRY_RUN", "false").lower() == "true"
    now = datetime.now(UTC)

    group = autoscaling.describe_auto_scaling_groups(AutoScalingGroupNames=[group_name])["AutoScalingGroups"][0]
    desired = group["DesiredCapacity"]
    record: dict[str, Any] = {"event": "idle_check", "group": group_name, "desired": desired}
    if desired == 0:
        # RDS starts a stopped database again after 7 days. Stopping it here keeps it stopped; a database that is
        # already stopped or still starting refuses the call, which is reported and changes nothing.
        record |= {"reason": "the group is already at zero instances"}
        if dry_run:
            record |= {"action": "none", "database": "would stop if running"}
        else:
            record |= {"action": "none", "database": stop_database(rds, database)}
    else:
        launched = newest_launch(ec2, [i["InstanceId"] for i in group["Instances"]], now)
        usage = measure(cloudwatch, group_name, os.environ["METRIC_NAMESPACE"], launched, now, minutes)
        stop, reason = decide(usage, minutes, cpu_limit)
        record |= {"usage": asdict(usage), "reason": reason}
        if stop and dry_run:
            record["action"] = "would_stop"
        elif stop:
            autoscaling.update_auto_scaling_group(AutoScalingGroupName=group_name, MinSize=0, DesiredCapacity=0)
            record |= {"action": "stopped", "database": stop_database(rds, database)}
        else:
            record["action"] = "none"
    logger.info(json.dumps(record))
    return record
