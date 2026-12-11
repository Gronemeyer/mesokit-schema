"""Read a session NWB file as one dataset row, with h5py and a table of plain data.

The NWB file (written by ``mesofield nwb build``) is the archive and sharing
format; the ``.npz`` dataset is the analysis format. Both reach analysis as the
same table shape: one row per recording, ``(Source, Feature)`` columns, and a
``time_elapsed_s`` feature per source on the session timeline. :data:`NWB_MAP`
is the whole mapping between the two, as data: a reader needs only h5py, never
pynwb or mesofield.

Rules are matched in order on each series' or table's path inside the file; the
first match wins:

* a *series* (an HDF5 group holding ``data`` and ``timestamps`` or
  ``starting_time``) gives ``(source, feature) = data`` and
  ``(source, "time_elapsed_s") = timestamps``;
* a *table* (a DynamicTable) gives one feature per column; a table under
  ``intervals/`` also gives ``time_elapsed_s`` = its ``start_time``;
* a rule with source ``None`` skips the object (segmentation tables hold one
  image mask per region; the traces already carry the region names);
* ``{name}`` is the series' or table's own name; a feature ``{columns}`` names
  one feature per column of 2-D data, taken from the ``acronym`` column of the
  ROI table it references (``roi_000``... when there is none); ``{rows}`` reads a
  two-column ``parameter``/``value`` table as one scalar feature per row.

Values are as stored: multiply by the series' ``conversion`` (listed in
:func:`read_nwb`'s ``units``) for SI units. Raw imaging stays outside: an
external ``ImageSeries`` gives its frame times and its ``external_file``.
"""

from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Optional

import numpy as np

from mesokit_schema.bids import parse_entities

TIME_FEATURE = "time_elapsed_s"

#: (NWB path pattern, source, feature of the data). See the module docstring.
NWB_MAP: tuple[tuple[str, Optional[str], Optional[str]], ...] = (
    ("processing/ophys/*/mesomap_regions", None, None),
    ("acquisition/treadmill_speed", "treadmill", "speed_mm"),
    ("acquisition/treadmill_distance", "treadmill", "distance_mm"),
    ("processing/ophys/mesomap_fluorescence/traces", "mesomap", "{columns}"),
    ("processing/ophys/*/F", "suite2p", "F"),
    ("processing/ophys/*/Fneu", "suite2p", "Fneu"),
    ("processing/ophys/*/dff", "suite2p", "dff"),
    ("processing/pupil/PupilTracking/pupil_diameter", "pupil_dlc", "pupil_diameter_mm"),
    ("processing/pupil/dlc_keypoints", "dlc_keypoints", "{columns}"),
    ("scratch/experiment_configuration", "session_config", "{rows}"),
    ("intervals/*", "{name}", "{columns}"),
    ("acquisition/*", "{name}", "data"),
    ("processing/*", "{name}", "data"),
)

#: Session-level facts every row carries, as ``("nwb", feature)``.
NWB_FEATURES: tuple[str, ...] = (
    "file", "identifier", "session_start_time", "t0_tier", "t0_unix_s", "advisories", "provenance",
)

__all__ = ["NWB_FEATURES", "NWB_MAP", "TIME_FEATURE", "NwbRow", "match_rule", "read_nwb", "require_h5py"]


def require_h5py():
    """Import h5py, or raise an ImportError that names the install command."""
    try:
        import h5py
    except ImportError as exc:  # pragma: no cover - h5py is a declared dependency
        raise ImportError("Reading NWB files needs h5py: `pip install h5py`") from exc
    return h5py


@dataclass
class NwbRow:
    """One NWB file read as a dataset row."""

    path: Path
    key: tuple[str, str, str]                     # (Subject, Session, Task): ("SYN01", "ses-01", "task-align")
    cells: dict[tuple[str, str], Any] = field(default_factory=dict)
    units: dict[tuple[str, str], str] = field(default_factory=dict)
    nwb_paths: dict[tuple[str, str], str] = field(default_factory=dict)


def match_rule(path: str) -> Optional[tuple[str, str]]:
    """``(source, feature)`` for an NWB object path by :data:`NWB_MAP`; None when no rule matches or the rule skips it."""
    name = path.rsplit("/", 1)[-1]
    for pattern, source, feature in NWB_MAP:
        if fnmatch.fnmatchcase(path, pattern):
            if source is None or feature is None:
                return None
            return source.replace("{name}", name), feature.replace("{name}", name)
    return None


def read_nwb(path: str | Path) -> NwbRow:
    """Read *path* as one dataset row: every mapped series and table, and the ``nwb`` facts."""
    h5py = require_h5py()
    path = Path(path)
    entities = parse_entities(path.name, allow_positional=False)
    key = (entities.subject, f"ses-{entities.session}", f"task-{entities.task or 'session'}")
    row = NwbRow(path=path, key=key)
    with h5py.File(path, "r") as f:
        for obj_path, group in _objects(f):
            rule = match_rule(obj_path)
            if rule is None:
                continue
            source, feature = rule
            if _is_series(group):
                _read_series(row, f, obj_path, group, source, feature)
            elif _is_table(group):
                _read_table(row, obj_path, group, source, feature)
        _read_facts(row, f)
    return row


# --------------------------------------------------------------------------- #
# Walking the file
# --------------------------------------------------------------------------- #
_ROOTS = ("acquisition", "processing", "intervals", "scratch")


def _objects(f) -> Iterator[tuple[str, Any]]:
    """Every series and table under the data roots, in sorted path order; nested series inside series are not."""
    h5py = require_h5py()
    found: list[tuple[str, Any]] = []

    def visit(prefix: str, group) -> None:
        for name in sorted(group):
            obj = group.get(name, getlink=False)
            if not isinstance(obj, h5py.Group):
                continue
            path = f"{prefix}/{name}"
            if _is_series(obj) or _is_table(obj):
                found.append((path, obj))
            else:
                visit(path, obj)

    for root in _ROOTS:
        if root in f:
            visit(root, f[root])
    yield from found


def _is_series(group) -> bool:
    return "data" in group and ("timestamps" in group or "starting_time" in group)


def _is_table(group) -> bool:
    return "colnames" in group.attrs


def _decode(value: Any) -> Any:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    if isinstance(value, np.ndarray) and value.dtype.kind in ("O", "S"):
        return np.array([_decode(v) for v in value.tolist()], dtype=object)
    return value


def _times(group) -> np.ndarray:
    if "timestamps" in group:
        return np.asarray(group["timestamps"][()], dtype=np.float64)
    start = group["starting_time"]
    rate = float(start.attrs["rate"])
    n = group["data"].shape[0]
    return float(start[()]) + np.arange(n, dtype=np.float64) / rate


def _unit(group) -> str:
    data = group["data"]
    unit = _decode(data.attrs.get("unit", ""))
    conversion = float(data.attrs.get("conversion", 1.0))
    return unit if conversion == 1.0 else f"{unit} (x{conversion:g} from stored values)"


def _set(row: NwbRow, source: str, feature: str, value: Any, *, unit: str = "", nwb: str = "") -> None:
    column = (source, feature)
    if column in row.cells:
        raise ValueError(
            f"{row.path.name}: two NWB objects map to {column} ({row.nwb_paths[column]} and {nwb}); "
            "add an explicit rule to mesokit_schema.nwbmap.NWB_MAP"
        )
    row.cells[column] = value
    row.nwb_paths[column] = nwb
    if unit:
        row.units[column] = unit


def _read_series(row: NwbRow, f, path: str, group, source: str, feature: str) -> None:
    times = _times(group)
    if (source, TIME_FEATURE) in row.cells:
        if not np.array_equal(row.cells[(source, TIME_FEATURE)], times):
            raise ValueError(
                f"{row.path.name}: {path} maps to source {source!r} but its timestamps differ from that "
                "source's time_elapsed_s; give it its own source in mesokit_schema.nwbmap.NWB_MAP"
            )
    else:
        _set(row, source, TIME_FEATURE, times, unit="s", nwb=f"{path}/timestamps")

    if "external_file" in group:
        files = _decode(group["external_file"][()])
        _set(row, source, "external_file", str(files[0]) if len(files) == 1 else list(files), nwb=f"{path}/external_file")
        return
    data = _decode(group["data"][()])
    unit = _unit(group)
    if feature == "{columns}":
        names = _roi_names(f, group, data.shape[1] if data.ndim == 2 else 1)
        values = data.reshape(len(times), -1)
        for i, name in enumerate(names):
            _set(row, source, name, np.ascontiguousarray(values[:, i]), unit=unit, nwb=f"{path}/data[:, {i}]")
        return
    _set(row, source, feature, data, unit=unit, nwb=f"{path}/data")


def _roi_names(f, group, n: int) -> list[str]:
    """Column names of a ``(T, R)`` series: the ``acronym`` column of the ROI table it references."""
    if "rois" in group:
        rois = group["rois"]
        table = f[rois.attrs["table"]]
        if "acronym" in table:
            labels = _decode(table["acronym"][()])
            return [str(labels[i]) for i in rois[()]]
    return [f"roi_{i:03d}" for i in range(n)]


def _read_table(row: NwbRow, path: str, group, source: str, feature: str) -> None:
    columns = [str(_decode(c)) for c in group.attrs["colnames"]]
    if feature == "{rows}":
        names = _decode(group[columns[0]][()])
        values = _decode(group[columns[1]][()])
        for name, value in zip(names, values):
            _set(row, source, str(name), value, nwb=f"{path}/{columns[1]}")
        return
    if path.startswith("intervals/"):
        columns = ["start_time", "stop_time", *[c for c in columns if c not in ("start_time", "stop_time")]]
        _set(row, source, TIME_FEATURE, np.asarray(group["start_time"][()], dtype=np.float64), unit="s",
             nwb=f"{path}/start_time")
    for column in columns:
        if column not in group or f"{column}_index" in group:
            continue                              # ragged columns are not table cells
        dataset = group[column]
        if dataset.dtype.kind == "O" and dataset.dtype.metadata and dataset.dtype.metadata.get("ref"):
            continue                              # object references (ROI regions) are not data
        _set(row, source, column, _decode(dataset[()]), nwb=f"{path}/{column}")


def _read_facts(row: NwbRow, f) -> None:
    provenance: dict = {}
    if "scratch/provenance" in f:
        provenance = json.loads(_decode(f["scratch/provenance"][()]))
    advisories = _decode(f["scratch/advisories"][()]) if "scratch/advisories" in f else ""
    facts = {
        "file": row.path.name,
        "identifier": str(_decode(f["identifier"][()])),
        "session_start_time": str(_decode(f["session_start_time"][()])),
        "t0_tier": provenance.get("session_t0_tier", ""),
        "t0_unix_s": float(provenance.get("session_t0_unix_s", np.nan)),
        "advisories": str(advisories),
        "provenance": json.dumps(provenance, sort_keys=True),
    }
    for feature in NWB_FEATURES:
        _set(row, "nwb", feature, facts[feature], nwb="scratch/provenance" if feature != "file" else "")
