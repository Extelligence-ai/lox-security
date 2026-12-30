"""Finds the model a Bagel application worker has mounted into its active container.

Reads the worker's runtime.json; changes nothing.
"""

import json
from pathlib import Path

from .content import ContainerPath

MODEL_DIRECTORY = "/opt/fleet-model"


def active_model(runtime_json) -> ContainerPath | None:
    """Return where to read the active model, or None when the application has no external model."""
    active = json.loads(Path(runtime_json).read_text()).get("active")
    if not active:
        raise ValueError(f"{runtime_json} has no active application")
    return ContainerPath(active["container"], MODEL_DIRECTORY) if active.get("volume") else None
