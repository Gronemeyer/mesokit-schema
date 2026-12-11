"""The dataset contract: NWB and npz open to the same frame; describe summarizes every artifact."""

import json
import subprocess
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from mesokit_schema import (
    AcquisitionManifest,
    ProducerEntry,
    SessionIdentity,
    TimeBasis,
    describe,
    describe_data,
    frame_hash,
    open_dataset,
    parse_session_key,
    session_key,
    write_dataset,
)
from mesokit_schema.archive import LazyCell, read_archive, write_archive
from mesokit_schema.datasets import DATASET_FILE, MANIFEST_FILE, columns_table
from mesokit_schema.nwbmap import match_rule, read_nwb
from mesokit_schema.summary import MAX_LINES
from mesokit_schema.testing import write_example_dataset, write_nwb_like


@pytest.fixture
def nwb(tmp_path):
    return write_nwb_like(tmp_path / "exp" / "data" / "sub-T1" / "ses-01")


def test_session_key_round_trip():
    assert session_key("SYN01", "ses-01", "task-align") == "sub-SYN01_ses-01_task-align"
    assert session_key("SYN01", "01", "align") == "sub-SYN01_ses-01_task-align"
    assert parse_session_key("sub-SYN01_ses-01_task-align") == ("SYN01", "ses-01", "task-align")
    with pytest.raises(ValueError, match="sub-<S>_ses-<N>_task-<T>"):
        parse_session_key("SYN01_01")


@pytest.mark.parametrize("path, expected", [
    ("acquisition/treadmill_speed", ("treadmill", "speed_mm")),
    ("acquisition/meso", ("meso", "data")),
    ("processing/ophys/mesomap_fluorescence/traces", ("mesomap", "{columns}")),
    ("processing/timing/meso_receipt_latency", ("meso_receipt_latency", "data")),
    ("intervals/trials", ("trials", "{columns}")),
    ("general/devices/x", None),
    ("processing/ophys/mesomap_segmentation/mesomap_regions", None),
])
def test_nwb_map_rules(path, expected):
    assert match_rule(path) == expected


def test_nwb_reads_as_one_row(nwb):
    row = read_nwb(nwb)
    assert row.key == ("T1", "ses-01", "task-demo")
    cells = row.cells
    assert cells[("meso", "external_file")] == "func/meso.ome.tiff"
    assert cells[("meso", "time_elapsed_s")].shape == (200,)
    assert set(c[1] for c in cells if c[0] == "mesomap") == {"L_VISp", "R_VISp", "time_elapsed_s"}
    assert cells[("treadmill", "speed_mm")].shape == cells[("treadmill", "time_elapsed_s")].shape
    assert row.units[("treadmill", "speed_mm")].startswith("m/s (x0.001")
    assert cells[("session_config", "sex")] == "F"
    assert list(cells[("trials", "time_elapsed_s")]) == [0.5, 2.0]
    assert cells[("nwb", "t0_tier")] == "first_frame_edge"
    assert not any(c[0] == "mesomap_regions" for c in cells)


def test_npz_and_nwb_open_to_the_same_frame(nwb, tmp_path):
    from_nwb = open_dataset(nwb)
    out = write_dataset(from_nwb, tmp_path / "dataset", producer="test", producer_version="1.0.0",
                        inputs=[{"key": "sub-T1_ses-01_task-demo", "nwb": nwb.name}])
    from_npz = open_dataset(out)
    assert frame_hash(from_npz) == frame_hash(from_nwb)
    assert from_npz.columns.tolist() == from_nwb.columns.tolist()
    np.testing.assert_array_equal(np.asarray(from_npz.iloc[0][("mesomap", "L_VISp")]),
                                  from_nwb.iloc[0][("mesomap", "L_VISp")])
    # the experiment folder and the archive path open too
    assert frame_hash(open_dataset(tmp_path / "exp")) == frame_hash(from_nwb)
    assert frame_hash(open_dataset(out / DATASET_FILE)) == frame_hash(from_nwb)


def test_dataset_folder_layout_and_manifest(nwb, tmp_path, monkeypatch):
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1767268800")
    frame = open_dataset(nwb)
    out = write_dataset(frame, tmp_path / "dataset", producer="datakit", producer_version="1.0.0")
    assert sorted(p.name for p in out.iterdir()) == ["DATASET.md", DATASET_FILE, MANIFEST_FILE]
    manifest = json.loads((out / MANIFEST_FILE).read_text())
    assert manifest["schema_version"] == "1.2.0"
    assert manifest["built_at"].startswith("2026-01-01T12:00:00")
    assert manifest["extra"]["rows"] == ["sub-T1_ses-01_task-demo"]
    assert manifest["extra"]["frame_sha256"] == frame_hash(frame)
    assert ["treadmill", "speed_mm"] in manifest["columns"]
    columns_md = (out / "DATASET.md").read_text()
    assert "| treadmill | speed_mm |" in columns_md


def test_written_dataset_is_byte_identical_twice(nwb, tmp_path):
    frame = open_dataset(nwb)
    a = write_dataset(frame, tmp_path / "a", producer="datakit", producer_version="1.0.0") / DATASET_FILE
    b = write_dataset(frame, tmp_path / "b", producer="datakit", producer_version="1.0.0") / DATASET_FILE
    assert a.read_bytes() == b.read_bytes()


def test_incompatible_dataset_is_refused_with_the_fix(nwb, tmp_path):
    out = write_dataset(open_dataset(nwb), tmp_path / "dataset", producer="t", producer_version="0")
    manifest = json.loads((out / MANIFEST_FILE).read_text())
    manifest["schema_version"] = "2.0.0"
    (out / MANIFEST_FILE).write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="datakit build"):
        open_dataset(out)


def test_missing_dataset_names_what_to_run(tmp_path):
    with pytest.raises(FileNotFoundError, match="datakit build"):
        open_dataset(tmp_path)


def test_columns_table_lists_every_column(nwb):
    table = columns_table(open_dataset(nwb))
    assert {"source", "feature", "rows", "dtype", "shape", "unit", "nwb"} <= set(table.columns)
    speed = table[(table.source == "treadmill") & (table.feature == "speed_mm")].iloc[0]
    assert speed["shape"] == "100" and speed["nwb"] == "acquisition/treadmill_speed/data"


def _session(tmp_path):
    folder = tmp_path / "exp" / "data" / "sub-T1" / "ses-01"
    (folder / "func").mkdir(parents=True, exist_ok=True)
    (folder / "func" / "meso.ome.tiff").write_bytes(b"x" * 10)
    AcquisitionManifest(
        mesofield_version="1.0.0", acquisition_complete=True,
        started_at=datetime(2026, 1, 1, 12, tzinfo=timezone.utc),
        session=SessionIdentity(subject="T1", session="01", task="demo"),
        producers=[ProducerEntry(device_id="meso", device_type="camera", data_type="frames", file_type="ome.tiff",
                                 output_path="func/meso.ome.tiff", sampling_rate_hz=40.0,
                                 time_basis=TimeBasis(clock_source="wall_unix_s"))],
    ).write(folder / "manifest.json")
    return folder


def test_describe_every_kind_in_few_lines(nwb, tmp_path):
    session = _session(tmp_path)
    dataset = write_dataset(open_dataset(nwb), tmp_path / "dataset", producer="datakit", producer_version="1.0.0")
    for path, kind, needle in [
        (tmp_path / "exp", "experiment", "sub-T1_ses-01_task-demo"),
        (session, "session", "camera/frames"),
        (nwb, "nwb", "mesomap"),
        (dataset, "dataset", "matches manifest"),
    ]:
        text = describe(path)
        assert needle in text, text
        assert len(text.splitlines()) <= MAX_LINES
        assert text.splitlines()[-1].startswith("next")
        assert describe_data(path)["kind"] == kind
        json.dumps(describe_data(path), default=str)


def test_describe_cli_json(nwb):
    done = subprocess.run([sys.executable, "-m", "mesokit_schema.cli", "describe", str(nwb), "--json"],
                          capture_output=True, text=True, check=True)
    assert json.loads(done.stdout)["key"] == "sub-T1_ses-01_task-demo"


def test_archive_keeps_large_cells_lazy(tmp_path):
    frame = pd.DataFrame({("a", "big"): [np.arange(100_000.0)], ("a", "small"): [np.arange(3.0)]},
                         index=pd.MultiIndex.from_tuples([("S", "ses-01", "task-x")], names=["Subject", "Session", "Task"]))
    frame.columns.names = ["Source", "Feature"]
    write_archive(frame, tmp_path / "d.npz")
    back = read_archive(tmp_path / "d.npz")
    assert isinstance(back.iloc[0][("a", "big")], LazyCell)
    np.testing.assert_array_equal(np.asarray(back.iloc[0][("a", "big")]), np.arange(100_000.0))
    assert np.load(tmp_path / "d.npz", allow_pickle=True)["S/ses-01/task-x/a/big.npy"].shape == (100_000,)


def test_example_dataset_opens(tmp_path):
    frame = open_dataset(write_example_dataset(tmp_path / "dataset", sessions=2))
    assert list(frame.index) == [("T1", "ses-01", "task-demo"), ("T1", "ses-02", "task-demo")]
