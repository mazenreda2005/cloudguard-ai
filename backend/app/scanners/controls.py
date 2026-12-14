"""Load the control catalogue and map scanner rules to controls."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from app.models import Severity

TOOLS = ("checkov", "kics", "trivy")


@dataclass(frozen=True)
class Control:
    id: str
    title: str
    severity: Severity
    category: str


@dataclass(frozen=True)
class Catalogue:
    controls: dict[str, Control]
    by_rule: dict[tuple[str, str], str]
    by_title_prefix: tuple[tuple[str, str, str], ...]

    def control_for(self, tool: str, rule_id: str, title: str) -> Control | None:
        # AI findings already name the control.
        control_id = rule_id if tool == "ai" else self.by_rule.get((tool, rule_id))
        if control_id is None:
            control_id = next(
                (c for t, prefix, c in self.by_title_prefix if t == tool and title.startswith(prefix)), None
            )
        return self.controls.get(control_id) if control_id else None


@lru_cache
def get_catalogue() -> Catalogue:
    data = yaml.safe_load(Path(__file__).with_name("controls.yaml").read_text(encoding="utf-8"))
    controls: dict[str, Control] = {}
    by_rule: dict[tuple[str, str], str] = {}
    prefixes: list[tuple[str, str, str]] = []
    for control_id, entry in data.items():
        controls[control_id] = Control(control_id, entry["title"], Severity(entry["severity"]), entry["category"])
        for tool in (*TOOLS, "cloudguard"):
            for rule in entry.get(tool, []):
                if rule.startswith("title:"):
                    prefixes.append((tool, rule.removeprefix("title:"), control_id))
                elif (tool, rule) in by_rule:
                    raise ValueError(f"{tool} rule {rule} is mapped to two controls")
                else:
                    by_rule[tool, rule] = control_id
    return Catalogue(controls, by_rule, tuple(prefixes))
