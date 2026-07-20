"""Shared data contract for the mesofield -> datakit -> databench pipeline."""

from mesokit_schema.analysis import AnalysisDeclaration, ColumnSpec, ParamSpec
from mesokit_schema.bids import BidsEntities, parse_entities
from mesokit_schema.dataset import DatasetManifest, SourceVersion
from mesokit_schema.discovery import (
    FileRef,
    MissingManifestError,
    find_files,
    glob_files,
    iter_sessions,
)
from mesokit_schema.manifest import (
    AcquisitionManifest,
    DataqueuePayloadSchema,
    ProducerEntry,
    SessionIdentity,
    SidecarEntry,
)
from mesokit_schema.paths import (
    bids_datatype_dir,
    bids_session_dir,
    bids_stream_filename,
)
from mesokit_schema.processing import InputRef, ProcessingManifest
from mesokit_schema.time import TimeBasis
from mesokit_schema.version import SCHEMA_VERSION

__version__ = SCHEMA_VERSION

__all__ = [
    "SCHEMA_VERSION",
    "AcquisitionManifest",
    "AnalysisDeclaration",
    "BidsEntities",
    "ColumnSpec",
    "DataqueuePayloadSchema",
    "DatasetManifest",
    "FileRef",
    "InputRef",
    "MissingManifestError",
    "ParamSpec",
    "ProcessingManifest",
    "ProducerEntry",
    "SessionIdentity",
    "SidecarEntry",
    "SourceVersion",
    "TimeBasis",
    "bids_datatype_dir",
    "bids_session_dir",
    "bids_stream_filename",
    "find_files",
    "glob_files",
    "iter_sessions",
    "parse_entities",
]
