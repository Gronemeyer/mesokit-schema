from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

from mesokit_schema.time import TimeBasis
from mesokit_schema.version import SCHEMA_VERSION


class SourceVersion(BaseModel):
    """Records which parser class (and its version) produced a column group."""

    model_config = ConfigDict(extra="forbid")

    tag: str
    version: str
    parser_class: str = Field(description="Fully qualified Python path, e.g. 'datakit.sources.analysis.mesomap.MesoMapSource'.")


class DatasetManifest(BaseModel):
    """Manifest written by datakit beside the dataset archive.

    A dataset is a folder: `dataset.npz` + `manifest.json` + `DATASET.md`
    (see `mesokit_schema.datasets`). Readers check the schema major, compare
    `data_content_hash` with the archive, and read the time basis, columns and
    inputs from here. `extra` holds `producer`, `rows`, `inputs`, `units` and
    `frame_sha256` (the format-independent content hash).
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    datakit_version: str
    built_at: datetime
    upstream_acquisition_hash: Optional[str] = Field(
        default=None,
        description="sha256 of the AcquisitionManifest this dataset was built from.",
    )
    data_file: str = Field(default="dataset.npz", description="Relative path to the data file: 'dataset.npz'.")
    data_content_hash: str = Field(description="sha256 of `data_file`.")
    time_basis: TimeBasis
    source_versions: list[SourceVersion] = Field(default_factory=list)
    index_levels: list[str] = Field(
        default_factory=lambda: ["Subject", "Session", "Task"],
        description="MultiIndex level names on the dataset table.",
    )
    columns: list[tuple[str, str]] = Field(
        default_factory=list,
        description="(source, signal) pairs present on the table.",
    )
    extra: dict[str, Any] = Field(default_factory=dict)

    def to_json(self, *, indent: int = 2) -> str:
        return self.model_dump_json(indent=indent)

    def write(self, path: str | Path) -> Path:
        """Write the manifest to *path* atomically (temporary sibling, then rename)."""
        from mesokit_schema.compat import write_text_atomic

        return write_text_atomic(path, self.to_json())

    @classmethod
    def read(cls, path: str | Path) -> "DatasetManifest":
        """Read a manifest; fields from a newer minor release are dropped with a warning."""
        from mesokit_schema.compat import read_model

        return read_model(cls, path)

    def content_hash(self) -> str:
        canonical = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def hash_file(path: str | Path, *, chunk_size: int = 1 << 20) -> str:
    """sha256 of a file's bytes. Use to populate `DatasetManifest.data_content_hash`."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()
