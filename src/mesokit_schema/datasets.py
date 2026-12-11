"""The dataset contract: one table shape, two file formats, one function to open either.

The table
    Rows: a ``MultiIndex`` ``(Subject, Session, Task)`` with values like
    ``("SYN01", "ses-01", "task-align")``; :func:`session_key` spells a row as
    ``sub-SYN01_ses-01_task-align``, the key every stage uses.
    Columns: a ``MultiIndex`` ``(Source, Feature)``, e.g. ``("treadmill", "speed_mm")``.
    Every time series source has a ``time_elapsed_s`` feature: seconds on the
    session timeline that mesofield's NWB builder set (t0 = the first frame's
    exposure edge, when the rig has a frame-TTL counter).

Format 1, analysis: a dataset folder
    ``dataset.npz``    the archive (:mod:`mesokit_schema.archive`); opens with numpy alone
    ``manifest.json``  :class:`~mesokit_schema.DatasetManifest`: versions, sha256 of the archive, inputs
    ``DATASET.md``     one line per ``(Source, Feature)``: dtype, shape, unit, NWB path

Format 2, archive and sharing: per-session NWB files, read through
:mod:`mesokit_schema.nwbmap` (h5py only).

:func:`open_dataset` returns the same frame from either: a dataset folder, its
``dataset.npz``, one ``.nwb`` file, or a folder holding ``.nwb`` files (an
experiment folder). :func:`write_dataset` writes a dataset folder.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

from mesokit_schema.archive import read_archive, write_archive
from mesokit_schema.compat import require_compatible, write_text_atomic
from mesokit_schema.dataset import DatasetManifest, SourceVersion, hash_file
from mesokit_schema.nwbmap import TIME_FEATURE, NwbRow, read_nwb
from mesokit_schema.time import TimeBasis

INDEX_NAMES: tuple[str, str, str] = ("Subject", "Session", "Task")
COLUMN_NAMES: tuple[str, str] = ("Source", "Feature")
DATASET_FILE = "dataset.npz"
MANIFEST_FILE = "manifest.json"
COLUMNS_FILE = "DATASET.md"
SESSION_TIMELINE = TimeBasis(
    clock_source="derived",
    description="Seconds on each session's timeline, as mesofield's NWB builder set it (t0 = first frame edge).",
)

__all__ = [
    "COLUMNS_FILE",
    "COLUMN_NAMES",
    "DATASET_FILE",
    "INDEX_NAMES",
    "MANIFEST_FILE",
    "TIME_FEATURE",
    "columns_table",
    "find_nwb",
    "frame_from_nwb",
    "frame_hash",
    "open_dataset",
    "parse_session_key",
    "session_key",
    "write_dataset",
]


# --------------------------------------------------------------------------- #
# Keys
# --------------------------------------------------------------------------- #
def session_key(subject: str, session: str, task: str) -> str:
    """``sub-<S>_ses-<N>_task-<T>`` for a row, whether its parts carry prefixes or not."""
    parts = []
    for prefix, value in (("sub-", subject), ("ses-", session), ("task-", task)):
        value = str(value)
        parts.append(value if value.startswith(prefix) else f"{prefix}{value}")
    return "_".join(parts)


def parse_session_key(key: str) -> tuple[str, str, str]:
    """The row index ``(Subject, Session, Task)`` of a ``sub-<S>_ses-<N>_task-<T>`` key."""
    fields = dict(part.split("-", 1) for part in key.split("_") if "-" in part)
    missing = [p for p in ("sub", "ses", "task") if p not in fields]
    if missing:
        raise ValueError(f"{key!r} is not a session key sub-<S>_ses-<N>_task-<T> (missing {', '.join(missing)})")
    return fields["sub"], f"ses-{fields['ses']}", f"task-{fields['task']}"


# --------------------------------------------------------------------------- #
# NWB -> frame
# --------------------------------------------------------------------------- #
def find_nwb(root: str | Path) -> list[Path]:
    """Every ``.nwb`` file for *root*: the file itself, or those under a folder, sorted by path."""
    root = Path(root)
    if root.is_file():
        return [root]
    return sorted(p for p in root.rglob("*.nwb") if p.is_file() and not p.name.startswith("."))


def _rows_to_frame(rows: Sequence[NwbRow]) -> pd.DataFrame:
    keys = [row.key for row in rows]
    duplicates = sorted({k for k in keys if keys.count(k) > 1})
    if duplicates:
        raise ValueError(
            f"two NWB files share the row {duplicates[0]}: "
            + ", ".join(str(r.path) for r in rows if r.key == duplicates[0])
            + ". Keep one NWB per session (rebuild with `mesofield nwb build <session>`)."
        )
    columns = sorted({c for row in rows for c in row.cells})
    data = {c: [row.cells.get(c, np.nan) for row in rows] for c in columns}
    frame = pd.DataFrame(data, index=pd.MultiIndex.from_tuples(keys, names=INDEX_NAMES), dtype=object)
    frame.columns = pd.MultiIndex.from_tuples(columns, names=COLUMN_NAMES)
    frame = frame.sort_index()
    frame.attrs["units"] = {f"{s}/{f}": u for row in rows for (s, f), u in sorted(row.units.items())}
    frame.attrs["nwb_paths"] = {f"{s}/{f}": p for row in rows for (s, f), p in sorted(row.nwb_paths.items()) if p}
    return frame


def frame_from_nwb(paths: Iterable[str | Path]) -> pd.DataFrame:
    """The dataset frame of one or more session NWB files (one row each)."""
    rows = [read_nwb(p) for p in paths]
    if not rows:
        raise FileNotFoundError("no NWB files given; build them with `mesofield nwb build <session>`")
    return _rows_to_frame(rows)


# --------------------------------------------------------------------------- #
# open
# --------------------------------------------------------------------------- #
def open_dataset(path: str | Path) -> pd.DataFrame:
    """The dataset frame at *path*, in either format.

    *path* may be a dataset folder (``dataset.npz`` + ``manifest.json``), a
    ``.npz`` archive, a ``.nwb`` file, or a folder with ``.nwb`` files below it.
    Large archive cells arrive as :class:`~mesokit_schema.archive.LazyCell`;
    ``np.asarray(cell)`` loads one.
    """
    path = Path(path)
    if path.is_dir() and (path / DATASET_FILE).is_file():
        manifest_path = path / MANIFEST_FILE
        if manifest_path.is_file():
            manifest = DatasetManifest.read(manifest_path)
            require_compatible(manifest.schema_version, what=str(manifest_path),
                               fix="rebuild the dataset with `datakit build`")
        return read_archive(path / DATASET_FILE)
    if path.suffix == ".npz" and path.is_file():
        return read_archive(path)
    if path.suffix == ".nwb" and path.is_file():
        return frame_from_nwb([path])
    if path.is_dir():
        found = find_nwb(path)
        if found:
            return frame_from_nwb(found)
    raise FileNotFoundError(
        f"no dataset at {path}. Give a dataset folder (dataset.npz + manifest.json), a .npz, a .nwb, "
        "or a folder holding .nwb files. Build one with `datakit build <experiment-dir>` "
        "(after `mesofield nwb build <session>`)."
    )


# --------------------------------------------------------------------------- #
# write
# --------------------------------------------------------------------------- #
def _built_at() -> datetime:
    """``SOURCE_DATE_EPOCH`` when set (reproducible builds), else now, in UTC."""
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch:
        return datetime.fromtimestamp(int(epoch), tz=timezone.utc)
    return datetime.now(timezone.utc).replace(microsecond=0)


def write_dataset(
    frame: pd.DataFrame,
    out_dir: str | Path,
    *,
    producer: str,
    producer_version: str,
    inputs: Sequence[Mapping[str, Any]] = (),
    source_versions: Sequence[SourceVersion] = (),
    notes: str = "",
) -> Path:
    """Write *frame* as a dataset folder at *out_dir*: ``dataset.npz``, ``manifest.json``, ``DATASET.md``.

    *inputs* lists what the frame was built from (for example each session's
    key, NWB file and acquisition-manifest hash); it goes into the manifest's
    ``extra["inputs"]``. Every file is written beside its final name and moved
    into place, so a reader never sees a partial dataset.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _check_frame(frame)
    archive = out_dir / DATASET_FILE
    write_archive(frame, archive, source={"producer": producer, "producer_version": producer_version})
    manifest = DatasetManifest(
        datakit_version=producer_version,
        built_at=_built_at(),
        data_file=DATASET_FILE,
        data_content_hash=hash_file(archive),
        time_basis=SESSION_TIMELINE,
        source_versions=list(source_versions),
        index_levels=list(INDEX_NAMES),
        columns=[(str(s), str(f)) for s, f in frame.columns],
        extra={
            "producer": producer,
            "rows": [session_key(*key) for key in frame.index],
            "inputs": [dict(i) for i in inputs],
            "units": dict(frame.attrs.get("units", {})),
            "frame_sha256": frame_hash(frame),
            "notes": notes,
        },
    )
    manifest.write(out_dir / MANIFEST_FILE)
    write_text_atomic(out_dir / COLUMNS_FILE, _columns_markdown(frame, manifest))
    return out_dir


def _check_frame(frame: pd.DataFrame) -> None:
    if list(frame.index.names) != list(INDEX_NAMES):
        raise ValueError(f"dataset rows must be indexed by {INDEX_NAMES}; got {list(frame.index.names)}")
    if list(frame.columns.names) != list(COLUMN_NAMES):
        raise ValueError(f"dataset columns must be named {COLUMN_NAMES}; got {list(frame.columns.names)}")


# --------------------------------------------------------------------------- #
# summaries
# --------------------------------------------------------------------------- #
def _shape(value: Any) -> tuple:
    shape = getattr(value, "shape", None)
    if shape is not None:
        return tuple(shape)
    if isinstance(value, (list, tuple)):
        return (len(value),)
    return ()


def _dtype(value: Any) -> str:
    dtype = getattr(value, "dtype", None)
    if dtype is not None:
        return str(dtype)
    if isinstance(value, str):
        return "str"
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return "-"
    return type(value).__name__


def columns_table(frame: pd.DataFrame) -> pd.DataFrame:
    """One row per ``(Source, Feature)``: rows present, dtype and shape of the first present cell, unit."""
    units = frame.attrs.get("units", {})
    nwb_paths = frame.attrs.get("nwb_paths", {})
    records = []
    for column in frame.columns:
        values = frame[column]
        present = [v for v in values if not (isinstance(v, float) and np.isnan(v)) and v is not None]
        first = present[0] if present else None
        records.append({
            "source": column[0], "feature": column[1], "rows": f"{len(present)}/{len(values)}",
            "dtype": _dtype(first), "shape": "x".join(str(n) for n in _shape(first)) or "scalar",
            "unit": units.get(f"{column[0]}/{column[1]}", ""),
            "nwb": nwb_paths.get(f"{column[0]}/{column[1]}", ""),
        })
    return pd.DataFrame(records)


def _columns_markdown(frame: pd.DataFrame, manifest: DatasetManifest) -> str:
    table = columns_table(frame)
    lines = [
        "# Dataset columns",
        "",
        f"Written by {manifest.extra.get('producer')} {manifest.datakit_version} at {manifest.built_at:%Y-%m-%d %H:%M:%S %Z}; "
        f"schema {manifest.schema_version}. Generated: do not edit. Describe it with `mesokit describe <this folder>`.",
        "",
        f"Rows ({len(frame)}): " + ", ".join(session_key(*k) for k in frame.index),
        "",
        "| Source | Feature | Rows | dtype | Shape (first row) | Unit | NWB path |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in table.itertuples(index=False):
        lines.append(f"| {r.source} | {r.feature} | {r.rows} | {r.dtype} | {r.shape} | {r.unit} | {r.nwb} |")
    return "\n".join(lines) + "\n"


def frame_hash(frame: pd.DataFrame, *, exclude_sources: Sequence[str] = ()) -> str:
    """sha256 of the frame's content, independent of its file format.

    Two frames hash alike when they hold the same rows, columns and values,
    whether one came from NWB and the other from ``dataset.npz``. Use
    *exclude_sources* to leave out session facts (``"nwb"``) that carry
    software versions.
    """
    h = hashlib.sha256()
    columns = sorted(c for c in frame.columns if c[0] not in set(exclude_sources))
    for key in sorted(frame.index):
        h.update(repr(tuple(key)).encode())
        row = frame.loc[key]
        for column in columns:
            h.update(repr(tuple(column)).encode())
            _hash_value(h, row[column])
    return h.hexdigest()


def _hash_value(h, value: Any) -> None:
    if hasattr(value, "load") and hasattr(value, "member"):      # LazyCell
        value = value.load()
    if isinstance(value, np.ndarray):
        if value.dtype.kind == "O":
            h.update(b"O" + repr(value.shape).encode())
            for item in value.ravel().tolist():
                _hash_value(h, item)
            return
        array = np.ascontiguousarray(value)
        h.update(f"{array.dtype.str}{array.shape}".encode())
        h.update(array.tobytes())
        return
    if isinstance(value, (float, np.floating)):
        h.update(b"nan" if np.isnan(value) else struct.pack("<d", float(value)))
        return
    if isinstance(value, (list, tuple)):
        h.update(b"L")
        for item in value:
            _hash_value(h, item)
        return
    if isinstance(value, dict):
        h.update(json.dumps(value, sort_keys=True, default=str).encode())
        return
    h.update(f"{type(value).__name__}:{value}".encode())
