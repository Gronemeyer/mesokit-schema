"""Shared data contract for the mesofield -> datakit -> databench pipeline."""

from mesokit_schema.analysis import AnalysisDeclaration, ColumnSpec, ParamSpec
from mesokit_schema.dataset import DatasetManifest, SourceVersion
from mesokit_schema.manifest import (
    AcquisitionManifest,
    DataqueuePayloadSchema,
    ProducerEntry,
    SessionIdentity,
    SidecarEntry,
)
from mesokit_schema.paths import bids_session_dir, bids_stream_filename
from mesokit_schema.processing import InputRef, ProcessingManifest
from mesokit_schema.time import TimeBasis
from mesokit_schema.version import SCHEMA_VERSION

__version__ = SCHEMA_VERSION

__all__ = [
    "SCHEMA_VERSION",
    "AcquisitionManifest",
    "AnalysisDeclaration",
    "ColumnSpec",
    "DataqueuePayloadSchema",
    "DatasetManifest",
    "InputRef",
    "ParamSpec",
    "ProcessingManifest",
    "ProducerEntry",
    "SessionIdentity",
    "SidecarEntry",
    "SourceVersion",
    "TimeBasis",
    "bids_session_dir",
    "bids_stream_filename",
]
