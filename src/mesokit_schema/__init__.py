"""Shared data contract for the mesofield -> datakit -> databench pipeline.

Start here:

    mesokit_schema.open_dataset(path)      the dataset frame from a dataset folder, .npz or .nwb
    mesokit_schema.write_dataset(frame, d) a dataset folder: dataset.npz + manifest.json + DATASET.md
    mesokit_schema.describe(path)          a <=40-line summary of any pipeline artifact
    mesokit_schema.compat                  the same-major version rule (`mesokit doctor`)

Command line: `mesokit doctor`, `mesokit describe PATH [--json]`, `mesokit api`.
"""

from mesokit_schema.analysis import AnalysisDeclaration, ColumnSpec, ParamSpec
from mesokit_schema.bids import BidsEntities, parse_entities
from mesokit_schema.compat import IncompatibleVersionError, is_compatible, require_compatible
from mesokit_schema.dataset import DatasetManifest, SourceVersion
from mesokit_schema.datasets import (
    frame_hash,
    open_dataset,
    parse_session_key,
    session_key,
    write_dataset,
)
from mesokit_schema.summary import describe, describe_data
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
    "IncompatibleVersionError",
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
    "describe",
    "describe_data",
    "find_files",
    "frame_hash",
    "glob_files",
    "is_compatible",
    "iter_sessions",
    "open_dataset",
    "parse_entities",
    "parse_session_key",
    "require_compatible",
    "session_key",
    "write_dataset",
]
