"""Discovery over a synthetic BIDS tree. No hardware, no real data."""

from datetime import datetime, timezone
from pathlib import Path

import pytest

from mesokit_schema import (
    AcquisitionManifest,
    MissingManifestError,
    ProducerEntry,
    SessionIdentity,
    SidecarEntry,
    TimeBasis,
    find_files,
    glob_files,
    iter_sessions,
    parse_entities,
)


def _write_session(
    root: Path,
    *,
    subject: str,
    session: str,
    task: str,
    suffix: str,
    datatype: str = "func",
    complete: bool = True,
    windows_separators: bool = False,
    write_manifest: bool = True,
) -> Path:
    """Create one session on disk: a tiff, a csv, and (optionally) a manifest.

    `suffix` and `datatype` vary per call because they vary in the wild -- both
    come from per-experiment hardware config, which is the whole reason
    discovery cannot key on filenames.
    """
    session_dir = root / "data" / f"sub-{subject}" / f"ses-{session}"
    stem = f"sub-{subject}_ses-{session}_task-{task}"

    tiff_rel = f"{datatype}/{stem}_{suffix}.ome.tiff"
    csv_rel = f"beh/{stem}_treadmill.csv"
    for rel in (tiff_rel, csv_rel):
        target = session_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch()

    if not write_manifest:
        return session_dir

    def _sep(rel: str) -> str:
        return rel.replace("/", "\\") if windows_separators else rel

    manifest = AcquisitionManifest(
        mesofield_version="0.3.0",
        acquisition_complete=complete,
        started_at=datetime(2026, 5, 18, 12, 20, tzinfo=timezone.utc),
        session=SessionIdentity(subject=subject, session=session, task=task),
        producers=[
            ProducerEntry(
                device_id="Dhyana",
                device_type="camera",
                data_type="frames",
                bids_type=datatype,
                file_type="ome.tiff",
                output_path=_sep(tiff_rel),
                sampling_rate_hz=30.0,
                time_basis=TimeBasis(clock_source="micromanager_core"),
                calibration={"pixel_size_um": 4.25},
                sidecars=[
                    SidecarEntry(path=_sep(f"{datatype}/{stem}.mask.npy"), role="mask")
                ],
            ),
            ProducerEntry(
                device_id="treadmill",
                device_type="serial",
                data_type="samples",
                bids_type="beh",
                file_type="csv",
                output_path=_sep(csv_rel),
                time_basis=TimeBasis(clock_source="wall_unix_s"),
            ),
        ],
    )
    manifest.write(session_dir / "manifest.json")
    return session_dir


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """Two subjects x two sessions, deliberately inconsistent on disk."""
    # Same data, two different suffixes -- the exact drift that breaks globbing.
    _write_session(tmp_path, subject="A1", session="01", task="hfsa", suffix="meso")
    _write_session(tmp_path, subject="A1", session="02", task="hfsa", suffix="mesoscope")
    # A non-`func` datatype directory, and Windows separators in the manifest.
    _write_session(
        tmp_path,
        subject="B2",
        session="01",
        task="spont",
        suffix="mesoscope",
        datatype="funcim",
        windows_separators=True,
    )
    _write_session(tmp_path, subject="B2", session="02", task="spont", suffix="meso")
    return tmp_path


def test_finds_tiffs_regardless_of_suffix(tree: Path) -> None:
    """The central claim: one query, both spellings, no filename knowledge."""
    refs = find_files(tree, file_type="ome.tiff")

    assert len(refs) == 4
    assert {ref.path.name.split("_")[-1] for ref in refs} == {
        "meso.ome.tiff",
        "mesoscope.ome.tiff",
    }
    assert all(ref.path.is_file() for ref in refs)


def test_datatype_filter_excludes_nonstandard_directory(tree: Path) -> None:
    refs = find_files(tree, file_type="ome.tiff", datatype="func")

    assert len(refs) == 3
    assert all(ref.bids_type == "func" for ref in refs)
    assert ("B2", "01") not in {(ref.subject, ref.session) for ref in refs}


def test_windows_separators_in_manifest_resolve(tree: Path) -> None:
    """Manifests written before mesofield used as_posix() must stay readable."""
    (ref,) = find_files(tree, subject="B2", session="01", file_type="ome.tiff")

    assert ref.path.is_file()
    assert ref.path.parent.name == "funcim"
    assert ref.sidecars["mask"].parent.name == "funcim"


def test_entity_filters_combine(tree: Path) -> None:
    refs = find_files(tree, subject=["A1", "B2"], session="02", file_type="ome.tiff")

    assert {(ref.subject, ref.session) for ref in refs} == {("A1", "02"), ("B2", "02")}


def test_manifest_fields_are_carried_through(tree: Path) -> None:
    (ref,) = find_files(tree, subject="A1", session="01", file_type="ome.tiff")

    assert ref.from_manifest
    assert ref.device_id == "Dhyana"
    assert ref.task == "hfsa"
    assert ref.calibration == {"pixel_size_um": 4.25}
    assert ref.time_basis is not None
    assert ref.manifest_hash


def test_incomplete_acquisitions_skipped_by_default(tmp_path: Path) -> None:
    _write_session(
        tmp_path, subject="A1", session="01", task="hfsa", suffix="meso", complete=False
    )

    assert find_files(tmp_path, file_type="ome.tiff") == []
    assert len(find_files(tmp_path, file_type="ome.tiff", require_complete=False)) == 1


def test_missing_manifest_raises_naming_every_session(tree: Path) -> None:
    for session in ("01", "02"):
        _write_session(
            tree,
            subject="C3",
            session=session,
            task="hfsa",
            suffix="meso",
            write_manifest=False,
        )

    with pytest.raises(MissingManifestError) as excinfo:
        find_files(tree, file_type="ome.tiff")

    assert len(excinfo.value.session_dirs) == 2
    assert "glob_files" in str(excinfo.value)


def test_glob_files_matches_find_files_without_manifests(tree: Path) -> None:
    expected = {ref.path for ref in find_files(tree, file_type="ome.tiff")}
    for manifest in tree.rglob("manifest.json"):
        manifest.unlink()

    refs = glob_files(tree, ".ome.tiff")

    assert {ref.path for ref in refs} == expected
    # Manifest-only fields stay empty rather than being guessed.
    assert all(not ref.from_manifest for ref in refs)
    assert all(ref.time_basis is None and not ref.sidecars for ref in refs)


def test_glob_files_applies_entity_and_datatype_filters(tree: Path) -> None:
    for manifest in tree.rglob("manifest.json"):
        manifest.unlink()

    assert len(glob_files(tree, ".ome.tiff", subject="A1")) == 2
    assert len(glob_files(tree, ".ome.tiff", datatype="funcim")) == 1
    assert glob_files(tree, ".ome.tiff", subject="A1", session="99") == []


def test_iter_sessions_yields_manifest_paths(tree: Path) -> None:
    found = list(iter_sessions(tree))

    assert len(found) == 4
    assert all(path.name == "manifest.json" for path, _ in found)
    assert all(path.parent.name.startswith("ses-") for path, _ in found)


@pytest.mark.parametrize(
    "path, expected",
    [
        ("data/sub-JG03/ses-03/func/x_sub-JG03_ses-03_task-hfsa_meso.ome.tiff",
         ("JG03", "03", "hfsa")),
        ("data/sub-A1/ses-01/beh/wheel.csv", ("A1", "01", None)),
        ("processed/sub-A1/ses-01/x_task-spont.csv", ("A1", "01", "spont")),
    ],
)
def test_parse_entities(path: str, expected: tuple) -> None:
    entities = parse_entities(path)

    assert (entities.subject, entities.session, entities.task) == expected


def test_parse_entities_requires_subject_and_session() -> None:
    with pytest.raises(ValueError, match="session"):
        parse_entities("data/sub-A1/func/x.ome.tiff")
