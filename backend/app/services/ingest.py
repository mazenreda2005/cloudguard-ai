"""Validate untrusted uploads and turn them into a path -> text mapping."""

import io
import re
import stat
import zipfile
from collections.abc import Iterable
from pathlib import PurePosixPath

import yaml

from app.config import Settings
from app.iac.syntax import syntax_error

ALLOWED_SUFFIXES = (".tf", ".tfvars", ".yaml", ".yml")
_SEGMENT = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._ -]{0,99}$")
_IGNORED_DIRS = {".terraform", ".git", "__MACOSX", "node_modules"}


class UploadError(ValueError):
    """The upload is invalid. The message is safe to show to the user."""


def safe_path(raw: str) -> str:
    """Return a normalized relative path, or raise if it could escape or confuse."""
    path = raw.replace("\\", "/")
    parts = PurePosixPath(path).parts
    if not parts or path.startswith("/") or ":" in path or "\x00" in path:
        raise UploadError(f"File name is not allowed: {raw[:80]!r}")
    if any(not _SEGMENT.match(part) or part.endswith((".", " ")) for part in parts):
        raise UploadError(f"File name is not allowed: {raw[:80]!r}")
    if len(path) > 300 or len(parts) > 12:
        raise UploadError(f"File path is too long: {raw[:80]!r}")
    return "/".join(parts)


def _ignored(raw: str) -> bool:
    return any(part in _IGNORED_DIRS for part in PurePosixPath(raw.replace("\\", "/")).parts)


def _from_zip(data: bytes, settings: Settings) -> Iterable[tuple[str, bytes]]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise UploadError("The zip file is damaged or is not a zip file.") from exc
    with archive:
        entries = [e for e in archive.infolist() if not e.is_dir() and not _ignored(e.filename)]
        if len(entries) > settings.max_files * 5:
            raise UploadError("The zip file contains too many files.")
        for entry in entries:
            name = entry.filename.lower()
            if stat.S_ISLNK(entry.external_attr >> 16):
                raise UploadError(f"Symbolic links are not allowed: {entry.filename[:80]!r}")
            if entry.flag_bits & 0x1:
                raise UploadError("Password-protected zip files are not supported.")
            if name.endswith(".zip"):
                raise UploadError("Nested zip files are not supported.")
            safe_path(entry.filename)
            if not name.endswith(ALLOWED_SUFFIXES):
                continue
            if entry.file_size > settings.max_file_bytes:
                raise UploadError(f"{entry.filename[:80]!r} is larger than the per-file limit.")
            if entry.file_size > max(entry.compress_size, 1) * settings.max_zip_ratio:
                raise UploadError(f"{entry.filename[:80]!r} has a suspicious compression ratio.")
            try:
                # Read one byte past the limit: sizes in the header can lie.
                with archive.open(entry) as handle:
                    yield entry.filename, handle.read(settings.max_file_bytes + 1)
            except (zipfile.BadZipFile, EOFError, NotImplementedError) as exc:
                raise UploadError("The zip file is damaged.") from exc


def _strip_common_root(files: dict[str, str]) -> dict[str, str]:
    """Drop a single wrapping folder, as produced by most zip tools."""
    roots = {path.split("/")[0] for path in files}
    if len(roots) == 1 and all("/" in path for path in files):
        prefix = f"{roots.pop()}/"
        return {path.removeprefix(prefix): text for path, text in files.items()}
    return files


def is_kubernetes(text: str) -> bool:
    try:
        return any(isinstance(d, dict) and "kind" in d and "apiVersion" in d for d in yaml.safe_load_all(text))
    except yaml.YAMLError:
        return False


def ingest(uploads: Iterable[tuple[str, bytes]], settings: Settings) -> dict[str, str]:
    """Validate uploads (files or zip archives) and return their text by safe path."""
    raw: list[tuple[str, bytes]] = []
    for name, data in uploads:
        if name.lower().endswith(".zip"):
            raw.extend(_from_zip(data, settings))
        elif name.lower().endswith(ALLOWED_SUFFIXES):
            raw.append((name, data))
        else:
            raise UploadError(f"{name[:80]!r} is not supported. Upload .tf, .tfvars, .yaml, .yml or .zip files.")

    files: dict[str, str] = {}
    total = 0
    for name, data in raw:
        path = safe_path(name)
        total += len(data)
        if len(data) > settings.max_file_bytes:
            raise UploadError(f"{path!r} is larger than the per-file limit.")
        if total > settings.max_total_bytes:
            raise UploadError("The upload is larger than the total size limit.")
        if path.lower() in {existing.lower() for existing in files}:
            raise UploadError(f"{path!r} appears more than once.")
        if len(files) >= settings.max_files:
            raise UploadError(f"The upload has more than {settings.max_files} files.")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise UploadError(f"{path!r} is not a UTF-8 text file.") from exc
        if "\x00" in text:
            raise UploadError(f"{path!r} is not a text file.")
        files[path] = text.replace("\r\n", "\n")

    if not files:
        raise UploadError("No Terraform or Kubernetes files were found in the upload.")
    files = _strip_common_root(files)
    for path, text in files.items():
        if error := syntax_error(path, text):
            raise UploadError(f"{path!r} could not be parsed: {error}")
    has_terraform = any(path.endswith(".tf") for path in files)
    if not has_terraform and not any(is_kubernetes(t) for p, t in files.items() if p.endswith((".yaml", ".yml"))):
        raise UploadError("The upload has no Terraform files and no Kubernetes manifests.")
    return dict(sorted(files.items()))
