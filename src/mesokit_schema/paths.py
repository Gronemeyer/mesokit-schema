"""BIDS path construction helpers, shared across producer and consumer.

Mesofield's `ExperimentConfig.make_path()` and datakit's path parsing both
encode the same convention. Putting the helpers here removes that duplication.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional


def bids_session_dir(root: str | Path, subject: str, session: str) -> Path:
    """Return `<root>/data/sub-<subject>/ses-<session>/`."""
    return Path(root) / "data" / f"sub-{subject}" / f"ses-{session}"


def bids_datatype_dir(
    root: str | Path, subject: str, session: str, datatype: str
) -> Path:
    """Return `<root>/data/sub-<subject>/ses-<session>/<datatype>/`.

    `datatype` is the BIDS datatype directory (`func`, `beh`) that producers
    declare as `ProducerEntry.bids_type`. Data files live here, not directly
    in the session directory.
    """
    return bids_session_dir(root, subject, session) / datatype


def bids_stream_filename(
    *,
    subject: str,
    session: str,
    task: Optional[str],
    suffix: str,
    extension: str,
    timestamp: Optional[str] = None,
) -> str:
    """Construct the canonical BIDS-style filename used across the pipeline.

    Example: `251114_103045_sub-001_ses-1_task-runA_meso.ome.tiff`.
    """
    parts: list[str] = []
    if timestamp:
        parts.append(timestamp)
    parts.append(f"sub-{subject}")
    parts.append(f"ses-{session}")
    if task:
        parts.append(f"task-{task}")
    parts.append(suffix)
    stem = "_".join(parts)
    ext = extension.lstrip(".")
    return f"{stem}.{ext}"
