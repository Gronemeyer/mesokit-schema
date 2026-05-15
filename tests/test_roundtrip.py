from datetime import datetime, timezone
from pathlib import Path

from mesokit_schema import (
    SCHEMA_VERSION,
    AcquisitionManifest,
    AnalysisDeclaration,
    ColumnSpec,
    DatasetManifest,
    ProducerEntry,
    SessionIdentity,
    SourceVersion,
    TimeBasis,
    bids_session_dir,
    bids_stream_filename,
)


def _sample_acquisition() -> AcquisitionManifest:
    return AcquisitionManifest(
        mesofield_version="0.0.1",
        acquisition_complete=True,
        started_at=datetime(2026, 5, 14, 10, 0, tzinfo=timezone.utc),
        session=SessionIdentity(subject="001", session="1", task="runA"),
        producers=[
            ProducerEntry(
                device_id="meso",
                device_type="MMCamera",
                data_type="meso_metadata",
                bids_type="func",
                file_type="ome.tiff",
                output_path="data/sub-001/ses-1/func/meso.ome.tiff",
                metadata_path="data/sub-001/ses-1/func/meso.ome.tiff_frame_metadata.json",
                sampling_rate_hz=30.0,
                time_basis=TimeBasis(clock_source="micromanager_core"),
            ),
            ProducerEntry(
                device_id="wheel",
                device_type="SerialWorker",
                data_type="wheel",
                file_type="csv",
                output_path="data/sub-001/ses-1/beh/wheel.csv",
                time_basis=TimeBasis(clock_source="wall_unix_s"),
                calibration={"cpr": 360, "diameter_mm": 152.4},
            ),
        ],
    )


def test_acquisition_manifest_roundtrip(tmp_path: Path) -> None:
    manifest = _sample_acquisition()
    out = tmp_path / "manifest.json"
    manifest.write(out)
    loaded = AcquisitionManifest.read(out)
    assert loaded == manifest
    assert loaded.schema_version == SCHEMA_VERSION
    assert loaded.content_hash() == manifest.content_hash()


def test_dataset_manifest_roundtrip(tmp_path: Path) -> None:
    upstream = _sample_acquisition()
    ds = DatasetManifest(
        datakit_version="2025.11.22",
        built_at=datetime(2026, 5, 14, 11, 0, tzinfo=timezone.utc),
        upstream_acquisition_hash=upstream.content_hash(),
        data_file="data.parquet",
        data_content_hash="0" * 64,
        time_basis=TimeBasis(clock_source="derived", description="datakit master timeline"),
        source_versions=[
            SourceVersion(
                tag="mesomap",
                version="0.3.0",
                parser_class="datakit.sources.analysis.mesomap.MesoMapSource",
            ),
        ],
        columns=[("mesomap", "L_VISp"), ("wheel", "speed_mm")],
    )
    out = tmp_path / "dataset_manifest.json"
    ds.write(out)
    loaded = DatasetManifest.read(out)
    assert loaded == ds
    assert loaded.upstream_acquisition_hash == upstream.content_hash()


def test_analysis_declaration() -> None:
    decl = AnalysisDeclaration(
        name="locomotion_bouts",
        version="0.1.0",
        required_signals=[ColumnSpec(source="wheel", signal="speed_mm", unit="mm/s")],
    )
    assert decl.required_signals[0].required is True


def test_paths() -> None:
    assert bids_session_dir("/x", "001", "1") == Path("/x/data/sub-001/ses-1")
    assert (
        bids_stream_filename(
            subject="001",
            session="1",
            task="runA",
            suffix="meso",
            extension="ome.tiff",
            timestamp="251114_103045",
        )
        == "251114_103045_sub-001_ses-1_task-runA_meso.ome.tiff"
    )
