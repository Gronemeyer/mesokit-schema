"""BIDS entity parsing, shared across producer and consumer.

Terminology follows the BIDS spec: the ``sub-``/``ses-``/``task-`` key-value
pairs in a path are *entities*, the ``func``/``beh`` directories are
*datatypes*, and the trailing token before the extension (``_meso``,
``_treadmill``) is the *suffix*.

Manifest-driven consumers should take identity from
`AcquisitionManifest.session` instead; this module is for the cases where a
path is all you have.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional, Sequence

from pydantic import BaseModel, ConfigDict

ENTITY_PATTERN = re.compile(r"(sub|ses|task)-([A-Za-z0-9]+)", re.IGNORECASE)

#: Top-level directories stripped before falling back to positional parsing.
DEFAULT_ROOT_DIRS: tuple[str, ...] = ("data", "processed")


class BidsEntities(BaseModel):
    """The ``sub``/``ses``/``task`` entities recovered from a path.

    Values are bare -- ``subject="JG03"``, not ``"sub-JG03"``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    subject: str
    session: str
    task: Optional[str] = None


def parse_entities(
    relative_path: str | Path,
    *,
    root_dirs: Sequence[str] = DEFAULT_ROOT_DIRS,
    allow_positional: bool = True,
) -> BidsEntities:
    """Recover BIDS entities from a dataset-relative path.

    Entities are read from anywhere in the path, so both the directory form
    (``sub-JG03/ses-03/``) and the filename form (``..._sub-JG03_ses-03_...``)
    are accepted. Raises `ValueError` if subject or session cannot be found;
    `task` is optional and returns ``None`` when absent.

    `allow_positional` accepts an unprefixed leading directory as the subject,
    which suits a dataset-relative path but not an absolute one -- there the
    leading component is a drive or root. Pass ``False`` to require explicit
    ``sub-``/``ses-`` tokens.
    """
    path = Path(relative_path)
    posix = path.as_posix()

    captured: dict[str, str] = {}
    for label, value in ENTITY_PATTERN.findall(posix):
        captured.setdefault(label.lower(), value)

    parts = list(path.parts)
    if parts and parts[0] in root_dirs:
        parts = parts[1:]

    # A subject directory need not carry the `sub-` prefix; if no entity was
    # found, the leading path component is the subject by position.
    subject = captured.get("sub")
    if subject is None and allow_positional and parts:
        head = parts[0]
        subject = head[len("sub-"):] if head.startswith("sub-") else head

    # ENTITY_PATTERN only accepts alphanumeric values, so a session directory
    # like `ses-01_retry` is recovered positionally instead.
    session = captured.get("ses")
    if session is None and allow_positional:
        for part in parts:
            if part.startswith("ses-"):
                session = part[len("ses-"):]
                break

    missing = [
        name
        for name, value in (("subject", subject), ("session", session))
        if not value
    ]
    if missing:
        raise ValueError(
            f"Cannot parse BIDS {' and '.join(missing)} from path {posix!r}"
        )

    assert subject is not None and session is not None  # narrowed by `missing`
    return BidsEntities(subject=subject, session=session, task=captured.get("task"))


__all__ = ["ENTITY_PATTERN", "DEFAULT_ROOT_DIRS", "BidsEntities", "parse_entities"]
