"""Stop the CloudGuard instance when nobody has used it for a while.

EventBridge runs this every 15 minutes. The instance is stopped only when all of these hold
over the last IDLE_MINUTES:
  - it has been running for at least that long (a fresh start is never stopped),
  - the API served no requests (the health check is not logged, so it does not count),
  - no queued job finished,
  - CPU never went above CPU_LIMIT percent in any 5-minute period (a scan or evaluation keeps it busy).
Missing CPU data counts as busy, so the function never stops an instance it cannot see.
Every decision is logged as one JSON line in CloudWatch Logs.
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
        return False, "no CPU data, so the instance may be busy"
    if usage.cpu_peak >= cpu_limit:
        return False, f"CPU reached {usage.cpu_peak:.1f}%"
    return True, f"idle for {idle_minutes} minutes (CPU peak {usage.cpu_peak:.1f}%)"


def _query(query_id: str, namespace: str, name: str, stat: str, dimensions: list[dict[str, str]]) -> dict[str, Any]:
    metric = {"Namespace": namespace, "MetricName": name, "Dimensions": dimensions}
    return {"Id": query_id, "MetricStat": {"Metric": metric, "Period": PERIOD, "Stat": stat}}


def measure(
    cloudwatch: Any, instance_id: str, namespace: str, launched: datetime, now: datetime, minutes: int
) -> Usage:

    instance = [{"Name": "InstanceId", "Value": instance_id}]
    response = cloudwatch.get_metric_data(
        MetricDataQueries=[
            _query("requests", namespace, "ApiRequests", "Sum", []),
            _query("jobs", namespace, "JobsFinished", "Sum", []),
            _query("cpu", "AWS/EC2", "CPUUtilization", "Maximum", instance),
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


def handler(event: dict[str, Any], context: Any, ec2: Any = None, cloudwatch: Any = None) -> dict[str, Any]:
    if ec2 is None or cloudwatch is None:
        import boto3

        ec2, cloudwatch = boto3.client("ec2"), boto3.client("cloudwatch")
    instance_id = os.environ["INSTANCE_ID"]
    minutes = int(os.environ.get("IDLE_MINUTES", "60"))
    cpu_limit = float(os.environ.get("CPU_LIMIT", "20"))
    dry_run = os.environ.get("DRY_RUN", "false").lower() == "true"
    now = datetime.now(UTC)

    instance = ec2.describe_instances(InstanceIds=[instance_id])["Reservations"][0]["Instances"][0]
    state = instance["State"]["Name"]
    record: dict[str, Any] = {"event": "idle_check", "instance_id": instance_id, "state": state}
    if state != "running":
        record |= {"action": "none", "reason": f"the instance is {state}"}
    else:
        usage = measure(cloudwatch, instance_id, os.environ["METRIC_NAMESPACE"], instance["LaunchTime"], now, minutes)
        stop, reason = decide(usage, minutes, cpu_limit)
        record |= {"usage": asdict(usage), "reason": reason}
        if stop and dry_run:
            record["action"] = "would_stop"
        elif stop:
            ec2.stop_instances(InstanceIds=[instance_id])
            record["action"] = "stopped"
        else:
            record["action"] = "none"
    logger.info(json.dumps(record))
    return record
