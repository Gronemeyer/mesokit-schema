"""The version contract of the suite: one major version, shared.

``mesokit-schema``, ``mesofield``, ``mesomap`` and ``datakit`` work together
when they share a major version. A minor or patch release never breaks the
others:

* every package pins ``mesokit-schema>=1.2,<2``, so pip cannot install a
  mixed set;
* a reader accepts any manifest whose ``schema_version`` has its major, through
  :func:`require_compatible`;
* a reader drops fields it does not know from a manifest written by a newer
  minor release (:func:`prune_unknown`), so an additive change in 1.3 still
  reads in 1.2;
* ``mesokit doctor`` lists the installed version of each package and names any
  with the wrong major.
"""

from __future__ import annotations

import json
import os
import typing
import warnings
from importlib import metadata
from pathlib import Path
from typing import Any, NamedTuple, Optional, TypeVar

from pydantic import BaseModel

from mesokit_schema.version import SCHEMA_VERSION

#: The packages bound by the same-major rule, in install order.
SUITE: tuple[str, ...] = ("mesokit-schema", "mesomap", "datakit", "mesofield")
#: Packages that read the contract but keep their own version line.
READERS: tuple[str, ...] = ("databench", "paperkit")
#: The major version this mesokit-schema reads and writes.
MAJOR: int = int(SCHEMA_VERSION.split(".")[0])

__all__ = [
    "MAJOR",
    "READERS",
    "SUITE",
    "IncompatibleVersionError",
    "PackageVersion",
    "installed_versions",
    "is_compatible",
    "major_of",
    "minor_of",
    "prune_unknown",
    "read_model",
    "require_compatible",
    "write_text_atomic",
]

M = TypeVar("M", bound=BaseModel)


class IncompatibleVersionError(ValueError):
    """A manifest or package has a major version this suite does not read."""


def major_of(version: str) -> int:
    """The major number of a ``MAJOR.MINOR.PATCH`` string (``"1.2.0"`` -> 1)."""
    try:
        return int(str(version).split(".")[0])
    except ValueError:
        raise IncompatibleVersionError(f"{version!r} is not a MAJOR.MINOR.PATCH version") from None


def minor_of(version: str) -> int:
    """The minor number of a ``MAJOR.MINOR.PATCH`` string (``"1.2.0"`` -> 2); 0 when absent."""
    parts = str(version).split(".")
    try:
        return int(parts[1]) if len(parts) > 1 else 0
    except ValueError:
        return 0


def is_compatible(version: str, *, major: int = MAJOR) -> bool:
    """True when *version* has the major this suite reads."""
    try:
        return major_of(version) == major
    except IncompatibleVersionError:
        return False


def require_compatible(version: str, *, what: str, fix: str, major: int = MAJOR) -> None:
    """Raise :class:`IncompatibleVersionError` unless *version* has *major*.

    *what* names the thing refused (a manifest path); *fix* is the command that
    resolves it, so the error carries its own next step.
    """
    if not is_compatible(version, major=major):
        raise IncompatibleVersionError(
            f"{what} has schema_version {version}, but this suite reads major {major} "
            f"(mesokit-schema {SCHEMA_VERSION}). Fix: {fix}"
        )


def prune_unknown(model: type[BaseModel], data: Any, *, source: str = "manifest") -> Any:
    """*data* with every key that *model* (and its nested models) does not declare removed.

    Every model is ``extra="forbid"``, which catches typos when a manifest is
    written. A manifest written by a newer minor release can carry fields this
    release does not know; :meth:`read` methods prune them first, with one
    warning listing what was dropped, so the newer file still reads.
    """
    dropped: list[str] = []
    pruned = _prune(model, data, "", dropped)
    if dropped:
        warnings.warn(
            f"{source}: ignored fields unknown to mesokit-schema {SCHEMA_VERSION}: "
            f"{', '.join(dropped)} (written by a newer minor release; upgrade with "
            "`pip install -U mesokit-schema` to read them)",
            stacklevel=3,
        )
    return pruned


def _prune(model: type[BaseModel], data: Any, prefix: str, dropped: list[str]) -> Any:
    if not isinstance(data, dict):
        return data
    if model.model_config.get("extra") != "forbid":
        return data
    out: dict[str, Any] = {}
    for key, value in data.items():
        field = model.model_fields.get(key)
        if field is None:
            dropped.append(f"{prefix}{key}")
            continue
        out[key] = _prune_value(field.annotation, value, f"{prefix}{key}.", dropped)
    return out


def _prune_value(annotation: Any, value: Any, prefix: str, dropped: list[str]) -> Any:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return _prune(annotation, value, prefix, dropped)
    args = typing.get_args(annotation)
    models = [a for a in args if isinstance(a, type) and issubclass(a, BaseModel)]
    if not models:
        return value
    if isinstance(value, list):
        return [_prune(models[0], item, f"{prefix.rstrip('.')}[{i}].", dropped) for i, item in enumerate(value)]
    if isinstance(value, dict):
        return _prune(models[0], value, prefix, dropped)
    return value


class PackageVersion(NamedTuple):
    """One row of :func:`installed_versions`."""

    name: str
    version: Optional[str]      # None when the package is not installed
    ok: bool                    # same major as mesokit-schema (always True for READERS)
    note: str


def installed_versions() -> list[PackageVersion]:
    """The installed version of every suite and reader package, and whether it fits."""
    rows: list[PackageVersion] = []
    for name in SUITE + READERS:
        try:
            version: Optional[str] = metadata.version(name)
        except metadata.PackageNotFoundError:
            version = None
        if version is None:
            rows.append(PackageVersion(name, None, True, "not installed"))
        elif name in READERS:
            rows.append(PackageVersion(name, version, True, "reads the contract; own version line"))
        elif is_compatible(version):
            rows.append(PackageVersion(name, version, True, f"major {MAJOR}"))
        else:
            rows.append(PackageVersion(
                name, version, False,
                f"major {major_of(version)} != {MAJOR}: install a {MAJOR}.x release of {name}",
            ))
    return rows


def read_model(model: type[M], path: str | Path) -> M:
    """Read a JSON manifest at *path* as *model*.

    A same-major manifest from a newer minor release is pruned of fields this
    release does not know (:func:`prune_unknown`) before validation. Other
    majors are validated as they are; callers that build on the manifest call
    :func:`require_compatible` to refuse them with a fix.
    """
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    version = str(raw.get("schema_version", "")) if isinstance(raw, dict) else ""
    if is_compatible(version) and minor_of(version) > minor_of(SCHEMA_VERSION):
        raw = prune_unknown(model, raw, source=str(path))
    return model.model_validate(raw)


def write_text_atomic(path: str | Path, text: str) -> Path:
    """Write *text* to a temporary sibling of *path*, then move it into place.

    ``os.replace`` is atomic within one volume, so a reader never sees a
    half-written manifest at the final path.
    """
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path
