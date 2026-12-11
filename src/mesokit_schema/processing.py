"""Manifest contract for intermediate processing stages (DLC, mesomap, etc.).

Mesofield writes raw acquisitions and emits `AcquisitionManifest`. Datakit
consumes those. But many real pipelines have a *middle stage* — DeepLabCut
runs on a pupil video, mesomap registers a widefield tiff to an atlas, a
spike sorter chews on a recording — that produces derived files which
datakit then ingests as if they were primary outputs.

Those middle stages have historically lived outside the contract: outputs
landed in `processed/`, datakit globbed for them, and there was no record
of which model / atlas / parameters produced the file. A re-run with
different parameters silently overwrote the previous output.

`ProcessingManifest` closes that gap. Each processor emits a sidecar
(`<tool_name>.process.json`) next to its outputs describing:

- the tool that ran (name, version, invocation)
- the inputs it consumed (path + sha256 content hash)
- the parameters it ran with
- the outputs it wrote (as `ProducerEntry` instances, same shape as raw
  acquisition entries)
- the upstream `AcquisitionManifest` hash, so the provenance chain extends
  across the entire pipeline.

`mesofield.processing.ProcessorRunner` is the helper that wraps any
processing function and emits the sidecar automatically.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

from mesokit_schema.manifest import ProducerEntry
from mesokit_schema.version import SCHEMA_VERSION


class InputRef(BaseModel):
    """A processing input recorded by content hash, not just path."""

    model_config = ConfigDict(extra="forbid")

    path: str = Field(description="Absolute or session-relative path at processing time.")
    content_hash: str = Field(description="sha256 of the input file's bytes.")
    description: Optional[str] = None


class ProcessingManifest(BaseModel):
    """Manifest emitted by each intermediate processing stage.

    Lives in the session's `processed/` directory as
    `<tool_name>.process.json` (or a tool-specific subdirectory + filename
    if the processor prefers).
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: str = Field(default=SCHEMA_VERSION)
    tool_name: str = Field(description="Stable identifier, e.g. 'mesomap', 'deeplabcut'.")
    tool_version: str
    tool_invocation: str = Field(
        description="Human-readable invocation: command line or function call."
    )
    built_at: datetime
    upstream_acquisition_hash: Optional[str] = Field(
        default=None,
        description="sha256 of the AcquisitionManifest this processing run was rooted at.",
    )
    inputs: list[InputRef] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(
        default_factory=dict,
        description="Free-form: model snapshot, atlas version, thresholds, ...",
    )
    outputs: list[ProducerEntry] = Field(
        default_factory=list,
        description="Each derived file declared as a producer entry, same shape "
                    "as the AcquisitionManifest's `producers`.",
    )
    extra: dict[str, Any] = Field(default_factory=dict)

    def to_json(self, *, indent: int = 2) -> str:
        return self.model_dump_json(indent=indent)

    def write(self, path: str | Path) -> Path:
        """Write the manifest to *path* atomically (temporary sibling, then rename)."""
        from mesokit_schema.compat import write_text_atomic

        return write_text_atomic(path, self.to_json())

    @classmethod
    def read(cls, path: str | Path) -> "ProcessingManifest":
        """Read a manifest; fields from a newer minor release are dropped with a warning."""
        from mesokit_schema.compat import read_model

        return read_model(cls, path)

    def content_hash(self) -> str:
        canonical = json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
