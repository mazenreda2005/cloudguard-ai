"""Load the labelled benchmark."""

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.iac.blocks import BlockIndex
from app.scanners.controls import get_catalogue
from app.storage.artifacts import ArtifactStore

DATASET_PREFIX = "raw/datasets/"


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
    """Load the benchmark from a folder (the copy bundled in the image)."""
    files = {
        path.relative_to(directory).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted((directory / "cases").rglob("*"))
        if path.is_file()
    }
    return parse_dataset(directory.name, files)


def load_dataset_from_store(store: ArtifactStore, name: str) -> Dataset:
    """Load the benchmark straight from the artifact store (S3 on AWS), without a local copy."""
    prefix = f"{DATASET_PREFIX}{name}/"
    files = {key.removeprefix(prefix): store.get(key).decode("utf-8") for key in store.keys(f"{prefix}cases/")}
    if not files:
        raise ValueError(f"There is no dataset under {prefix}cases/ in the {store.name} store.")
    return parse_dataset(name, files)


def parse_dataset(name: str, files: Mapping[str, str]) -> Dataset:
    """Validate every case. Keys are paths like cases/<case>/main.tf. A bad label is an error, not a skipped row."""
    digest = hashlib.sha256()
    cases: list[Case] = []
    known = get_catalogue().controls
    folders: dict[str, dict[str, str]] = {}
    for path, text in files.items():
        parts = path.split("/", 2)
        if len(parts) != 3 or parts[0] != "cases":
            raise ValueError(f"unexpected dataset file {path}")
        folders.setdefault(parts[1], {})[parts[2]] = text
    for case_id in sorted(folders):
        case_files = folders[case_id]
        if "labels.yaml" not in case_files:
            raise ValueError(f"{case_id}: labels.yaml is missing")
        raw = case_files.pop("labels.yaml")
        digest.update(repr((case_id, raw, sorted(case_files.items()))).encode())
        labels = yaml.safe_load(raw)
        resources = {address for _, address in BlockIndex(case_files).resources()}
        units: list[Unit] = []
        for entry in labels["labels"]:
            if entry["resource"] not in resources:
                raise ValueError(f"{case_id}: no resource {entry['resource']}")
            for vulnerable, key in ((True, "vulnerable"), (False, "secure")):
                for control_id in entry.get(key, []):
                    if control_id not in known:
                        raise ValueError(f"{case_id}: unknown control {control_id}")
                    units.append(Unit(case_id, entry["resource"], control_id, vulnerable))
        if len({(u.resource, u.control_id) for u in units}) != len(units):
            raise ValueError(f"{case_id}: a resource and control are labelled twice")
        cases.append(Case(case_id, labels["title"], dict(sorted(case_files.items())), tuple(units)))
    return Dataset(name, digest.hexdigest(), tuple(cases))
