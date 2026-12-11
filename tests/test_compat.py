"""The same-major rule: accept every 1.x manifest, refuse other majors with the fix."""

import json
import warnings
from datetime import datetime, timezone

import pytest

from mesokit_schema import (
    SCHEMA_VERSION,
    AcquisitionManifest,
    IncompatibleVersionError,
    ProducerEntry,
    SessionIdentity,
    TimeBasis,
    is_compatible,
    require_compatible,
)
from mesokit_schema.compat import MAJOR, installed_versions, major_of, prune_unknown


def _manifest(**extra) -> AcquisitionManifest:
    return AcquisitionManifest(
        mesofield_version="1.0.0",
        acquisition_complete=True,
        started_at=datetime(2026, 1, 1, 12, tzinfo=timezone.utc),
        session=SessionIdentity(subject="S1", session="01", task="t"),
        producers=[ProducerEntry(device_id="cam", device_type="camera", data_type="frames", file_type="ome.tiff",
                                 output_path="func/cam.ome.tiff", time_basis=TimeBasis(clock_source="wall_unix_s"))],
        **extra,
    )


def test_schema_is_major_one():
    assert SCHEMA_VERSION == "1.2.0"
    assert MAJOR == 1 and major_of(SCHEMA_VERSION) == 1


@pytest.mark.parametrize("version, ok", [("1.0.0", True), ("1.1.0", True), ("1.9.3", True),
                                         ("0.4.0", False), ("2.0.0", False), ("junk", False)])
def test_same_major_is_compatible(version, ok):
    assert is_compatible(version) is ok


def test_refusal_names_the_fix():
    with pytest.raises(IncompatibleVersionError, match="Fix: mesofield-migrate x"):
        require_compatible("0.4.0", what="session/manifest.json", fix="mesofield-migrate x")


def test_newer_minor_manifest_reads_with_unknown_fields_dropped(tmp_path):
    raw = json.loads(_manifest().to_json())
    raw["schema_version"] = "1.9.0"
    raw["future_top_level"] = 1
    raw["producers"][0]["future_field"] = {"x": 1}
    raw["producers"][0]["time_basis"]["future_clock_field"] = 2
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(raw))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        manifest = AcquisitionManifest.read(path)
    assert manifest.schema_version == "1.9.0"
    (warning,) = caught
    message = str(warning.message)
    assert "future_top_level" in message and "producers[0].future_field" in message
    assert "producers[0].time_basis.future_clock_field" in message


def test_same_minor_keeps_typos_strict(tmp_path):
    raw = json.loads(_manifest().to_json())
    raw["producers"][0]["typo_field"] = 1
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="typo_field"):
        AcquisitionManifest.read(path)


def test_prune_leaves_known_data_alone():
    raw = json.loads(_manifest().to_json())
    assert prune_unknown(AcquisitionManifest, raw) == raw


def test_write_is_atomic_and_round_trips(tmp_path):
    path = _manifest().write(tmp_path / "manifest.json")
    assert AcquisitionManifest.read(path) == _manifest()
    assert [p.name for p in tmp_path.iterdir()] == ["manifest.json"]


def test_installed_versions_lists_the_suite():
    names = [row.name for row in installed_versions()]
    assert names[:4] == ["mesokit-schema", "mesomap", "datakit", "mesofield"]
    schema = installed_versions()[0]
    assert schema.ok and schema.version == SCHEMA_VERSION
