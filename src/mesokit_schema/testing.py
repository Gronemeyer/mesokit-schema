"""Small fixtures for the tests of any package that reads the suite's data.

:func:`write_nwb_like` writes one session file in the NWB layout that
``mesofield nwb build`` produces, with h5py only (no pynwb, no NWB namespaces).
:func:`write_example_dataset` writes a dataset folder from such files. Both are
deterministic for a given ``seed``. For a real NWB file run ``mesofield synth``
and ``mesofield nwb build``.

    from mesokit_schema.testing import write_example_dataset
    dataset_dir = write_example_dataset(tmp_path / "dataset")
"""

from __future__ import annotations

import json
from pathlib import Path

import h5py
import numpy as np

STRING = h5py.string_dtype()


def _series(group, name, data, timestamps, *, unit="", conversion=1.0, neurodata_type="TimeSeries"):
    series = group.create_group(name)
    series.attrs["neurodata_type"] = neurodata_type
    dataset = series.create_dataset("data", data=data)
    dataset.attrs["unit"] = unit
    dataset.attrs["conversion"] = conversion
    series.create_dataset("timestamps", data=np.asarray(timestamps, dtype=np.float64))
    return series


def _table(group, name, columns: dict):
    table = group.create_group(name)
    table.attrs["neurodata_type"] = "DynamicTable"
    table.attrs["colnames"] = np.array(list(columns), dtype=object).astype(STRING)
    n = len(next(iter(columns.values())))
    table.create_dataset("id", data=np.arange(n))
    for column, values in columns.items():
        values = np.asarray(values)
        if values.dtype.kind in ("U", "O"):
            table.create_dataset(column, data=values.astype(object), dtype=STRING)
        else:
            table.create_dataset(column, data=values)
    return table


__all__ = ["write_example_dataset", "write_nwb_like"]


def write_nwb_like(folder: Path, *, subject="T1", session="01", task="demo", n=200, rate=40.0, seed=0) -> Path:
    """One session: a camera, a treadmill, mesomap region traces, configuration and provenance."""
    rng = np.random.default_rng(seed)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"sub-{subject}_ses-{session}_task-{task}_20260101T120000.nwb"
    t = np.arange(n) / rate
    with h5py.File(path, "w") as f:
        f.create_dataset("identifier", data=f"{subject}_{session}_abc", dtype=STRING)
        f.create_dataset("session_start_time", data="2026-01-01T12:00:00+00:00", dtype=STRING)
        acquisition = f.create_group("acquisition")
        camera = _series(acquisition, "meso", np.zeros((0, 0, 0), dtype=np.uint8), t, neurodata_type="ImageSeries")
        camera.create_dataset("external_file", data=np.array(["func/meso.ome.tiff"], dtype=object), dtype=STRING)
        tread_t = np.arange(n // 2) / (rate / 2) - 0.01
        _series(acquisition, "treadmill_speed", rng.normal(50, 5, tread_t.size), tread_t, unit="m/s", conversion=1e-3)
        _series(acquisition, "treadmill_distance", np.cumsum(np.ones(tread_t.size)), tread_t, unit="m", conversion=1e-3)

        ophys = f.create_group("processing/ophys")
        regions = _table(ophys.create_group("mesomap_segmentation"), "mesomap_regions",
                         {"acronym": np.array(["L_VISp", "R_VISp"], dtype=object)})
        traces = _series(ophys.create_group("mesomap_fluorescence"), "traces", rng.normal(0, 1, (n, 2)), t,
                         unit="a.u.", neurodata_type="RoiResponseSeries")
        rois = traces.create_dataset("rois", data=np.array([0, 1]))
        rois.attrs["table"] = regions.ref
        timing = f.create_group("processing/timing")
        _series(timing, "meso_receipt_latency", np.full(n, 0.022), t, unit="s")

        scratch = f.create_group("scratch")
        _table(scratch, "experiment_configuration", {
            "parameter": np.array(["subject", "session", "task", "sex"], dtype=object),
            "value": np.array([subject, session, task, "F"], dtype=object),
        })
        provenance = {"session_t0_tier": "first_frame_edge", "session_t0_unix_s": 1767268800.0, "advisories": []}
        scratch.create_dataset("provenance", data=json.dumps(provenance), dtype=STRING)
        intervals = f.create_group("intervals")
        trials = _table(intervals, "trials", {"start_time": np.array([0.5, 2.0]), "stop_time": np.array([1.5, 3.0]),
                                              "block": np.array([0, 0])})
        trials.attrs["neurodata_type"] = "TimeIntervals"
    return path


def write_example_dataset(out_dir: Path, *, sessions: int = 2, subject: str = "T1", task: str = "demo",
                          seed: int = 0) -> Path:
    """A dataset folder of *sessions* NWB-like sessions (session ``i`` uses ``seed + i``); returns *out_dir*."""
    from mesokit_schema.datasets import frame_from_nwb, write_dataset

    out_dir = Path(out_dir)
    source = out_dir.parent / f".{out_dir.name}-nwb"
    paths = [
        write_nwb_like(source / f"ses-{i + 1:02d}", subject=subject, session=f"{i + 1:02d}", task=task, seed=seed + i)
        for i in range(sessions)
    ]
    return write_dataset(frame_from_nwb(paths), out_dir, producer="mesokit_schema.testing", producer_version="0")
