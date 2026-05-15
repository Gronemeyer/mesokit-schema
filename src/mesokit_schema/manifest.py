from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

from mesokit_schema.time import TimeBasis
from mesokit_schema.version import SCHEMA_VERSION


class SessionIdentity(BaseModel):
    """The (subject, session, task) tuple that downstream uses as a primary key."""

    model_config = ConfigDict(extra="forbid")

    subject: str
    session: str
    task: Optional[str] = None
    experimenter: Optional[str] = None
    protocol: Optional[str] = None


class SidecarEntry(BaseModel):
    """An auxiliary file declared by a producer next to its primary output.

    Producers expose sidecars so consumers can dispatch on `role` instead of
    file-name globbing. Examples: a camera's per-frame metadata JSON, a
    mesomap mask, a regions table.
    """

    model_config = ConfigDict(extra="forbid")

    path: str = Field(description="Sidecar path relative to the session root.")
    role: str = Field(
        description="What this sidecar is for, e.g. 'frame_metadata', 'mask', 'regions'."
    )
    schema_version: Optional[str] = Field(
        default=None,
        description="Producer-declared version of the sidecar's own format.",
    )
    description: Optional[str] = None


class ProducerEntry(BaseModel):
    """One entry per `DataProducer` that ran during the acquisition.

    Replaces datakit's glob-based discovery: each entry declares exactly
    which file was written, what type it is, and how to interpret its
    timestamps.
    """

    model_config = ConfigDict(extra="forbid")

    device_id: str
    device_type: str
    data_type: str = Field(description="Free-form tag matching datakit SOURCE_REGISTRY key.")
    bids_type: Optional[str] = None
    file_type: str = Field(description="e.g. 'ome.tiff', 'csv', 'json', 'mp4'.")
    output_path: str = Field(description="Path relative to the session root.")
    metadata_path: Optional[str] = Field(
        default=None,
        description="Primary metadata sidecar (e.g. camera frame metadata), relative to the session root.",
    )
    sampling_rate_hz: Optional[float] = None
    time_basis: TimeBasis
    calibration: dict[str, Any] = Field(
        default_factory=dict,
        description="Device-specific constants (wheel CPR/diameter, pixel size, etc.).",
    )
    sidecars: list[SidecarEntry] = Field(
        default_factory=list,
        description="Additional declared sidecars beyond `metadata_path`.",
    )


class AcquisitionManifest(BaseModel):
    """Top-level manifest written by mesofield at session shutdown.

    A complete acquisition produces exactly one of these on disk
    (`manifest.json`, alongside the data files). Datakit ingests by reading
    this manifest instead of globbing.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    mesofield_version: str
    acquisition_complete: bool
    started_at: datetime
    ended_at: Optional[datetime] = None
    session: SessionIdentity
    producers: list[ProducerEntry]
    notes: Optional[str] = None
    extra: dict[str, Any] = Field(default_factory=dict)

    def to_json(self, *, indent: int = 2) -> str:
        return self.model_dump_json(indent=indent)

    def write(self, path: str | Path) -> Path:
        path = Path(path)
        path.write_text(self.to_json(), encoding="utf-8")
        return path

    @classmethod
    def read(cls, path: str | Path) -> "AcquisitionManifest":
        raw = Path(path).read_text(encoding="utf-8")
        return cls.model_validate_json(raw)

    def content_hash(self) -> str:
        """Stable sha256 of the canonical JSON form. Used to seed provenance downstream."""
        canonical = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
