from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

ClockSource = Literal[
    "wall_unix_s",
    "micromanager_core",
    "monotonic_s",
    "hardware_ttl",
    "derived",
]


class TimeBasis(BaseModel):
    """Declares how a stream's timestamps relate to a real-world clock.

    A `TimeBasis` is attached per-producer in `AcquisitionManifest` and once
    more as the master timeline in `DatasetManifest`. The downstream consumer
    uses it to align streams deterministically instead of guessing from
    column names.
    """

    model_config = ConfigDict(extra="forbid")

    clock_source: ClockSource
    units: Literal["seconds"] = "seconds"
    epoch_unix_s: Optional[float] = Field(
        default=None,
        description="If timestamps are relative, the absolute unix time of t=0.",
    )
    known_offset_s: float = Field(
        default=0.0,
        description="Static offset to add to recorded timestamps to align with master.",
    )
    description: Optional[str] = None
