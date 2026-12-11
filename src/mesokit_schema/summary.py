"""``describe``: a fixed, short summary of any artifact in the pipeline.

One call answers "what is in this?" for every stage, so neither a person nor
an agent opens CSV, NWB or npz files to find out:

    experiment folder  sessions, whether each has a manifest and an NWB file
    session folder     identity, schema version, producers and their files
    .nwb file          the dataset row it reads as: sources, features, time spans
    dataset folder     rows, sources, features, time spans, hashes

:func:`describe` returns the text (at most :data:`MAX_LINES` lines, the same
layout every time); :func:`describe_data` returns the same facts as a dict
(``mesokit describe PATH --json``). Each summary ends with the next command.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from mesokit_schema.compat import is_compatible
from mesokit_schema.dataset import DatasetManifest, hash_file
from mesokit_schema.manifest import AcquisitionManifest

MAX_LINES = 40

__all__ = ["MAX_LINES", "describe", "describe_data"]


def describe(path: str | Path) -> str:
    """A summary of *path* in at most :data:`MAX_LINES` lines."""
    data = describe_data(path)
    lines = _RENDER[data["kind"]](data)
    if len(lines) > MAX_LINES:
        lines = lines[: MAX_LINES - 1] + [f"... {len(lines) - MAX_LINES + 1} more lines (--json for all)"]
    return "\n".join(lines)


def describe_data(path: str | Path) -> dict[str, Any]:
    """The facts :func:`describe` prints, as plain data (JSON-serialisable)."""
    path = Path(path)
    if path.is_dir() and (path / "dataset.npz").is_file():
        return _dataset(path)
    if path.suffix == ".npz" and path.is_file():
        return _dataset(path.parent if path.name == "dataset.npz" else path)
    if path.suffix == ".nwb" and path.is_file():
        return _nwb(path)
    if path.is_file() and path.name.endswith("manifest.json"):
        return _session(path.parent, path)
    if path.is_dir() and (path / "manifest.json").is_file():
        return _session(path, path / "manifest.json")
    if path.is_dir() and (path / "data").is_dir():
        return _experiment(path)
    raise FileNotFoundError(
        f"nothing to describe at {path}: give an experiment folder (with data/), a session folder "
        "(with manifest.json), a .nwb file, or a dataset folder (with dataset.npz)"
    )


# --------------------------------------------------------------------------- #
# Facts
# --------------------------------------------------------------------------- #
def _size(path: Path) -> str:
    if not path.is_file():
        return "MISSING"
    n = path.stat().st_size
    for unit in ("B", "kB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000
    return ""


def _experiment(root: Path) -> dict[str, Any]:
    sessions = []
    for session_dir in sorted((root / "data").glob("sub-*/ses-*")):
        manifest = session_dir / "manifest.json"
        nwb = sorted(p.name for p in session_dir.glob("*.nwb") if not p.name.startswith("."))
        key = f"{session_dir.parent.name}_{session_dir.name}"
        if manifest.is_file():
            m = AcquisitionManifest.read(manifest)
            key = f"sub-{m.session.subject}_ses-{m.session.session}_task-{m.session.task}"
        sessions.append({"key": key, "folder": str(session_dir.relative_to(root)),
                         "manifest": manifest.is_file(), "nwb": nwb})
    datasets = sorted(str(p.parent.relative_to(root)) for p in root.rglob("dataset.npz"))
    return {"kind": "experiment", "path": str(root), "sessions": sessions, "datasets": datasets}


def _session(folder: Path, manifest_path: Path) -> dict[str, Any]:
    m = AcquisitionManifest.read(manifest_path)
    producers = []
    for p in m.producers:
        producers.append({
            "device_id": p.device_id, "type": f"{p.device_type}/{p.data_type}", "file": p.output_path,
            "size": _size(folder / p.output_path), "rate_hz": p.sampling_rate_hz,
            "clock": p.time_basis.clock_source,
        })
    nwb = sorted(p.name for p in folder.glob("*.nwb") if not p.name.startswith("."))
    return {
        "kind": "session", "path": str(folder),
        "key": f"sub-{m.session.subject}_ses-{m.session.session}_task-{m.session.task}",
        "schema_version": m.schema_version, "compatible": is_compatible(m.schema_version),
        "mesofield_version": m.mesofield_version, "started_at": m.started_at.isoformat(),
        "complete": m.acquisition_complete, "producers": producers, "nwb": nwb,
    }


def _source_summary(cells: dict[tuple[str, str], Any], units: dict[str, str]) -> dict[str, dict[str, Any]]:
    from mesokit_schema.nwbmap import TIME_FEATURE

    sources: dict[str, dict[str, Any]] = {}
    for (source, feature), value in sorted(cells.items()):
        entry = sources.setdefault(source, {"features": [], "samples": None, "span_s": None, "scalars": 0})
        if hasattr(value, "load") and hasattr(value, "member"):       # LazyCell: shape without loading
            shape = tuple(value.shape)
        else:
            shape = np.shape(value) if not isinstance(value, str) else ()
        if feature == TIME_FEATURE:
            t = np.asarray(value.load() if hasattr(value, "load") else value, dtype=float).ravel()
            entry["samples"] = int(t.size)
            entry["span_s"] = [round(float(t[0]), 3), round(float(t[-1]), 3)] if t.size else None
            continue
        entry["features"].append(feature)
        if shape == ():
            entry["scalars"] += 1
    for source, entry in sources.items():
        entry["units"] = {f: units[f"{source}/{f}"] for f in entry["features"] if f"{source}/{f}" in units}
    return sources


def _nwb(path: Path) -> dict[str, Any]:
    from mesokit_schema.datasets import session_key
    from mesokit_schema.nwbmap import read_nwb

    row = read_nwb(path)
    units = {f"{s}/{f}": u for (s, f), u in row.units.items()}
    return {
        "kind": "nwb", "path": str(path), "key": session_key(*row.key),
        "t0_tier": row.cells.get(("nwb", "t0_tier"), ""),
        "advisories": [a for a in str(row.cells.get(("nwb", "advisories"), "")).splitlines() if a],
        "sources": _source_summary({c: v for c, v in row.cells.items() if c[0] != "nwb"}, units),
    }


def _dataset(folder: Path) -> dict[str, Any]:
    from mesokit_schema.archive import read_archive
    from mesokit_schema.datasets import session_key

    archive = folder / "dataset.npz" if folder.is_dir() else folder
    folder = archive.parent
    manifest = DatasetManifest.read(folder / "manifest.json") if (folder / "manifest.json").is_file() else None
    frame = read_archive(archive)
    first = frame.iloc[0] if len(frame) else None
    cells = {c: first[c] for c in frame.columns if c[0] != "nwb"} if first is not None else {}
    units = (manifest.extra.get("units", {}) if manifest else {}) or frame.attrs.get("units", {})
    sha = hash_file(archive)
    return {
        "kind": "dataset", "path": str(folder),
        "schema_version": manifest.schema_version if manifest else None,
        "compatible": is_compatible(manifest.schema_version) if manifest else None,
        "producer": f"{manifest.extra.get('producer', 'datakit')} {manifest.datakit_version}" if manifest else None,
        "built_at": manifest.built_at.isoformat() if manifest else None,
        "sha256": sha, "sha256_ok": (manifest.data_content_hash == sha) if manifest else None,
        "frame_sha256": manifest.extra.get("frame_sha256") if manifest else None,
        "rows": [session_key(*k) for k in frame.index],
        "columns": int(frame.shape[1]),
        "sources": _source_summary(cells, units),
    }


# --------------------------------------------------------------------------- #
# Text
# --------------------------------------------------------------------------- #
def _features_line(source: str, entry: dict[str, Any], width: int) -> str:
    features = entry["features"]
    shown = ", ".join(features[:6]) + (f", ... (+{len(features) - 6})" if len(features) > 6 else "")
    if entry["samples"] is not None:
        span = entry["span_s"]
        timing = f"{entry['samples']} samples" + (f", {span[0]:.2f} to {span[1]:.2f} s" if span else "")
    else:
        timing = f"{entry['scalars']} scalars" if entry["scalars"] == len(features) else "no time column"
    return f"  {source:<{width}}  {shown}  [{timing}]"


def _sources_lines(sources: dict[str, dict[str, Any]]) -> list[str]:
    width = max((len(s) for s in sources), default=6)
    return [_features_line(s, e, width) for s, e in sources.items()]


def _render_experiment(d: dict[str, Any]) -> list[str]:
    lines = [f"experiment  {d['path']}  ({len(d['sessions'])} sessions)"]
    for s in d["sessions"]:
        nwb = s["nwb"][0] if s["nwb"] else "no NWB"
        lines.append(f"  {s['key']:<36} manifest {'ok' if s['manifest'] else 'MISSING':<7} {nwb}")
    if d["datasets"]:
        lines.append("datasets    " + ", ".join(d["datasets"]))
    lines.append("next        mesofield nwb build <session>  |  datakit build <experiment> --out <dataset>")
    return lines


def _render_session(d: dict[str, Any]) -> list[str]:
    major = "ok" if d["compatible"] else "INCOMPATIBLE major: run `mesofield-migrate`"
    lines = [
        f"session     {d['key']}",
        f"folder      {d['path']}",
        f"schema      {d['schema_version']} ({major}); mesofield {d['mesofield_version']}",
        f"started     {d['started_at']}   complete: {'yes' if d['complete'] else 'NO'}",
        f"producers   {len(d['producers'])}",
    ]
    width = max((len(p["device_id"]) for p in d["producers"]), default=6)
    for p in d["producers"]:
        rate = f"{p['rate_hz']:g} Hz" if p["rate_hz"] else "-"
        lines.append(f"  {p['device_id']:<{width}}  {p['type']:<22} {p['size']:>9}  {rate:>7}  {p['clock']:<17} {p['file']}")
    lines.append("nwb         " + (", ".join(d["nwb"]) if d["nwb"] else "not built"))
    lines.append("next        mesofield nwb check <session>  |  mesofield nwb build <session>")
    return lines


def _render_nwb(d: dict[str, Any]) -> list[str]:
    lines = [
        f"nwb         {d['path']}",
        f"row         {d['key']}   t0: {d['t0_tier']}   advisories: {len(d['advisories'])}",
        f"sources     {len(d['sources'])}   (as dataset columns; mapping: mesokit_schema.nwbmap.NWB_MAP)",
        *_sources_lines(d["sources"]),
    ]
    lines += [f"advisory    {a}" for a in d["advisories"][:3]]
    lines.append("next        datakit build <experiment> --out <dataset>  |  databench: Project(<this .nwb>)")
    return lines


def _render_dataset(d: dict[str, Any]) -> list[str]:
    major = "ok" if d["compatible"] else ("no manifest" if d["compatible"] is None else "INCOMPATIBLE major")
    sha = "matches manifest" if d["sha256_ok"] else ("no manifest" if d["sha256_ok"] is None else "DIFFERS from manifest")
    rows = ", ".join(d["rows"][:3]) + (f", ... (+{len(d['rows']) - 3})" if len(d["rows"]) > 3 else "")
    return [
        f"dataset     {d['path']}",
        f"schema      {d['schema_version']} ({major}); {d['producer']}; built {d['built_at']}",
        f"sha256      dataset.npz {d['sha256'][:16]}... ({sha})",
        f"rows        {len(d['rows'])}: {rows}",
        f"columns     {d['columns']} in {len(d['sources'])} sources (+ nwb facts); full table: DATASET.md",
        *_sources_lines(d["sources"]),
        'next        databench: Project("<this folder>").first_session().describe()',
    ]


_RENDER = {
    "experiment": _render_experiment,
    "session": _render_session,
    "nwb": _render_nwb,
    "dataset": _render_dataset,
}
