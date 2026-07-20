"""Read side of `AcquisitionManifest`: find files across a BIDS experiment tree.

`find_files` answers "give me every ome.tiff under datatype `func` for these
subjects" by reading the manifests mesofield writes, so consumers never encode
filename suffixes or datatype directory names. Both vary per experiment: the
mesoscope's suffix comes from a hardware YAML `name:` field and appears in the
wild as both `_meso` and `_mesoscope`.

`glob_files` is the explicit opt-in for trees whose manifests have not been
written yet. `find_files` never falls back to it -- the choice is always the
caller's, made by picking a function.
"""

from __future__ import annotations

from pathlib import Path, PureWindowsPath
from typing import Any, Iterable, Iterator, Optional, Sequence

from pydantic import BaseModel, ConfigDict, Field

from mesokit_schema.bids import parse_entities
from mesokit_schema.manifest import AcquisitionManifest, ProducerEntry
from mesokit_schema.time import TimeBasis

#: Manifest filenames mesofield emits. The plain form is the norm; the other
#: two come from write-collision avoidance and from retrofitting legacy
#: sessions per-task.
MANIFEST_PATTERNS: tuple[str, ...] = (
    "manifest.json",
    "*_manifest.json",
    "manifest_task-*.json",
)

Filter = Optional[str | Sequence[str]]


class FileRef(BaseModel):
    """One file declared by a producer, resolved to an absolute path."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    path: Path
    subject: str
    session: str
    task: Optional[str] = None

    device_id: str
    device_type: str
    data_type: str
    bids_type: Optional[str] = None
    file_type: str

    metadata_path: Optional[Path] = None
    sidecars: dict[str, Path] = Field(
        default_factory=dict,
        description="Sidecar role -> absolute path, from ProducerEntry.sidecars.",
    )
    time_basis: Optional[TimeBasis] = None
    calibration: dict[str, Any] = Field(default_factory=dict)

    session_dir: Path
    manifest_path: Optional[Path] = None
    manifest_hash: Optional[str] = Field(
        default=None,
        description="AcquisitionManifest.content_hash(), for downstream provenance.",
    )

    @property
    def from_manifest(self) -> bool:
        """False for `glob_files` results, where the manifest fields are empty."""
        return self.manifest_path is not None


class MissingManifestError(FileNotFoundError):
    """Raised by `find_files` when session directories have no manifest."""

    def __init__(self, session_dirs: Sequence[Path]) -> None:
        self.session_dirs = list(session_dirs)
        listed = "\n  ".join(str(p) for p in self.session_dirs)
        super().__init__(
            f"No manifest found in {len(self.session_dirs)} session director"
            f"{'y' if len(self.session_dirs) == 1 else 'ies'}:\n  {listed}\n"
            "Write manifests with `mesofield process`, or call glob_files() to "
            "match on a filename suffix instead."
        )


def iter_sessions(root: str | Path) -> Iterator[tuple[Path, AcquisitionManifest]]:
    """Yield `(manifest_path, manifest)` for every session under `<root>/data`.

    Sessions are located by directory structure alone; the session directory is
    `manifest_path.parent`. A session may declare several manifests (one per
    task, after a retrofit) and each is yielded separately.

    Raises `MissingManifestError` naming every session directory without one,
    rather than failing on the first.
    """
    data_dir = Path(root).resolve() / "data"
    if not data_dir.is_dir():
        raise FileNotFoundError(f"No data directory at {data_dir}")

    missing: list[Path] = []
    for session_dir in sorted(data_dir.glob("sub-*/ses-*")):
        if not session_dir.is_dir():
            continue
        manifests = _manifest_paths(session_dir)
        if not manifests:
            missing.append(session_dir)
            continue
        for manifest_path in manifests:
            yield manifest_path, AcquisitionManifest.read(manifest_path)

    if missing:
        raise MissingManifestError(missing)


def find_files(
    root: str | Path,
    *,
    subject: Filter = None,
    session: Filter = None,
    task: Filter = None,
    file_type: Filter = None,
    datatype: Filter = None,
    device_id: Filter = None,
    data_type: Filter = None,
    require_complete: bool = True,
) -> list[FileRef]:
    """Return every declared file under `root` matching all given filters.

    Each filter takes a string or a sequence of strings; `None` means "no
    constraint". Filters are AND-combined.

    `datatype` matches the BIDS datatype (`func`, `beh`) and `file_type` the
    declared extension (`ome.tiff`, `csv`). `data_type` is the producer's
    semantic tag -- available, but not yet meaningful for cameras, which all
    declare `"frames"`.
    """
    refs: list[FileRef] = []
    for manifest_path, manifest in iter_sessions(root):
        if require_complete and not manifest.acquisition_complete:
            continue

        identity = manifest.session
        if not _matches(identity.subject, subject):
            continue
        if not _matches(identity.session, session):
            continue
        if not _matches(identity.task, task):
            continue

        session_dir = manifest_path.parent
        manifest_hash = manifest.content_hash()
        for producer in manifest.producers:
            if not _matches(producer.file_type, file_type):
                continue
            # `datatype` is the BIDS term; the wire field predates it.
            if not _matches(producer.bids_type, datatype):
                continue
            if not _matches(producer.device_id, device_id):
                continue
            if not _matches(producer.data_type, data_type):
                continue
            refs.append(
                _build_ref(
                    producer,
                    manifest=manifest,
                    session_dir=session_dir,
                    manifest_path=manifest_path,
                    manifest_hash=manifest_hash,
                )
            )

    refs.sort(key=lambda ref: (ref.subject, ref.session, ref.task or "", ref.path))
    return refs


def glob_files(
    root: str | Path,
    suffix: str,
    *,
    subject: Filter = None,
    session: Filter = None,
    task: Filter = None,
    datatype: Filter = None,
) -> list[FileRef]:
    """Match files by filename suffix, ignoring manifests entirely.

    For trees where manifests have not been written. Identity comes from
    parsing the path, so the returned `FileRef`s carry no `time_basis`,
    `calibration`, `sidecars`, or `manifest_hash` -- prefer `find_files`
    whenever manifests exist.
    """
    data_dir = Path(root).resolve() / "data"
    if not data_dir.is_dir():
        raise FileNotFoundError(f"No data directory at {data_dir}")

    refs: list[FileRef] = []
    for path in sorted(data_dir.glob(f"**/*{suffix}")):
        if not path.is_file():
            continue
        entities = parse_entities(path.relative_to(data_dir.parent))
        if not _matches(entities.subject, subject):
            continue
        if not _matches(entities.session, session):
            continue
        if not _matches(entities.task, task):
            continue

        session_dir = _session_dir_of(path, data_dir)
        bids_type = _datatype_of(path, session_dir)
        if not _matches(bids_type, datatype):
            continue

        refs.append(
            FileRef(
                path=path,
                subject=entities.subject,
                session=entities.session,
                task=entities.task,
                device_id="",
                device_type="",
                data_type="",
                bids_type=bids_type,
                file_type=suffix.lstrip("."),
                session_dir=session_dir,
            )
        )
    return refs


def _build_ref(
    producer: ProducerEntry,
    *,
    manifest: AcquisitionManifest,
    session_dir: Path,
    manifest_path: Path,
    manifest_hash: str,
) -> FileRef:
    identity = manifest.session
    return FileRef(
        path=_resolve(session_dir, producer.output_path),
        subject=identity.subject,
        session=identity.session,
        task=identity.task,
        device_id=producer.device_id,
        device_type=producer.device_type,
        data_type=producer.data_type,
        bids_type=producer.bids_type,
        file_type=producer.file_type,
        metadata_path=(
            _resolve(session_dir, producer.metadata_path)
            if producer.metadata_path
            else None
        ),
        sidecars={
            sidecar.role: _resolve(session_dir, sidecar.path)
            for sidecar in producer.sidecars
        },
        time_basis=producer.time_basis,
        calibration=producer.calibration,
        session_dir=session_dir,
        manifest_path=manifest_path,
        manifest_hash=manifest_hash,
    )


def _resolve(session_dir: Path, relative: str) -> Path:
    """Join a manifest-declared relative path onto its session root.

    Manifests written before mesofield used `as_posix()` contain Windows
    separators (`func\\...ome.tiff`); accept those so existing data stays
    readable on any platform.
    """
    return session_dir / Path(*PureWindowsPath(relative).parts)


def _manifest_paths(session_dir: Path) -> list[Path]:
    found: list[Path] = []
    for pattern in MANIFEST_PATTERNS:
        found.extend(p for p in sorted(session_dir.glob(pattern)) if p.is_file())
    # `*_manifest.json` also matches `manifest.json` on some globs; de-duplicate
    # while keeping the plain form first.
    return list(dict.fromkeys(found))


def _session_dir_of(path: Path, data_dir: Path) -> Path:
    """Walk up from a file to its `data/sub-*/ses-*` directory."""
    relative = path.relative_to(data_dir)
    if len(relative.parts) < 2:
        raise ValueError(f"{path} is not inside a sub-*/ses-* session directory")
    return data_dir / relative.parts[0] / relative.parts[1]


def _datatype_of(path: Path, session_dir: Path) -> Optional[str]:
    """The BIDS datatype directory a file sits in, or None if directly in the session."""
    relative = path.relative_to(session_dir)
    return relative.parts[0] if len(relative.parts) > 1 else None


def _matches(value: Optional[str], wanted: Filter) -> bool:
    if wanted is None:
        return True
    allowed: Iterable[str] = (wanted,) if isinstance(wanted, str) else wanted
    return value in set(allowed)


__all__ = [
    "MANIFEST_PATTERNS",
    "FileRef",
    "MissingManifestError",
    "find_files",
    "glob_files",
    "iter_sessions",
]
