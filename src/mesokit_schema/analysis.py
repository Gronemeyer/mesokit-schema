from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class ColumnSpec(BaseModel):
    """A reference to a (source, signal) column on a dataset.

    Used by analyses to declare their inputs so a dataset can be validated
    against an analysis before it runs.
    """

    model_config = ConfigDict(extra="forbid")

    source: str
    signal: str
    role: Optional[str] = None
    unit: Optional[str] = None
    required: bool = True


class ParamSpec(BaseModel):
    """Declares a tunable parameter on an analysis."""

    model_config = ConfigDict(extra="forbid")

    name: str
    type: str = Field(description="Python type name as a string, e.g. 'float', 'int', 'str'.")
    default: Any = None
    description: Optional[str] = None


class AnalysisDeclaration(BaseModel):
    """Sibling to AcquisitionManifest/DatasetManifest for the analysis layer.

    A databench Analysis subclass should expose one of these so the harness can
    check that a dataset satisfies the analysis's required signals before running.
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    version: str
    description: Optional[str] = None
    required_signals: list[ColumnSpec] = Field(default_factory=list)
    optional_signals: list[ColumnSpec] = Field(default_factory=list)
    params: list[ParamSpec] = Field(default_factory=list)
    outputs: list[str] = Field(
        default_factory=list,
        description="Names of artifacts produced (e.g. 'plots/bout_histogram.svg').",
    )
