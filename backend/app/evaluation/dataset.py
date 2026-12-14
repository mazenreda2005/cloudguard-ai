"""Load the labelled benchmark."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.iac.blocks import BlockIndex
from app.scanners.controls import get_catalogue


@dataclass(frozen=True)
class Unit:
    """One labelled question: does this resource violate this control?"""

    case_id: str
    resource: str
    control_id: str
    vulnerable: bool


@dataclass(frozen=True)
class Case:
    id: str
    title: str
    files: dict[str, str]
    units: tuple[Unit, ...]


@dataclass(frozen=True)
class Dataset:
    name: str
    sha256: str
    cases: tuple[Case, ...]

    @property
    def units(self) -> list[Unit]:
        return [unit for case in self.cases for unit in case.units]

    @property
    def control_ids(self) -> list[str]:
        return sorted({unit.control_id for unit in self.units})


def default_dataset_dir() -> Path:
    """datasets/ sits next to app/ in the image and one level higher in the repository."""
    root = Path(__file__).resolve().parents[2]
    base = root / "datasets" if (root / "datasets").is_dir() else root.parent / "datasets"
    return base / "iac-bench"


def load_dataset(directory: Path) -> Dataset:
    """Load and validate every case. A bad label is an error, not a skipped row."""
    digest = hashlib.sha256()
    cases: list[Case] = []
    known = get_catalogue().controls
    for folder in sorted(p for p in (directory / "cases").iterdir() if p.is_dir()):
        raw = (folder / "labels.yaml").read_text(encoding="utf-8")
        files = {
            p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(folder.rglob("*"))
            if p.is_file() and p.name != "labels.yaml"
        }
        digest.update(repr((folder.name, raw, sorted(files.items()))).encode())
        labels = yaml.safe_load(raw)
        resources = {address for _, address in BlockIndex(files).resources()}
        units: list[Unit] = []
        for entry in labels["labels"]:
            if entry["resource"] not in resources:
                raise ValueError(f"{folder.name}: no resource {entry['resource']}")
            for vulnerable, key in ((True, "vulnerable"), (False, "secure")):
                for control_id in entry.get(key, []):
                    if control_id not in known:
                        raise ValueError(f"{folder.name}: unknown control {control_id}")
                    units.append(Unit(folder.name, entry["resource"], control_id, vulnerable))
        if len({(u.resource, u.control_id) for u in units}) != len(units):
            raise ValueError(f"{folder.name}: a resource and control are labelled twice")
        cases.append(Case(folder.name, labels["title"], files, tuple(units)))
    return Dataset(directory.name, digest.hexdigest(), tuple(cases))
