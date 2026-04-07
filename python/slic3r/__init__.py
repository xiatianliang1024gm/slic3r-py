"""Python entrypoint layer for Slic3r."""

from .api import (
    Slic3rClient,
    Slic3rConfig,
    Slic3rModel,
    Slic3rNativeConfigHandle,
    Slic3rNativeModelHandle,
    Slic3rTransforms,
    apply_transforms,
    load_config,
    load_model,
    save_config,
    slice_to_gcode,
    validate_config,
)
from .backend import Slic3rBackend, Slic3rCommandError, Slic3rRunResult
from .cli import main

__all__ = [
    "Slic3rBackend",
    "Slic3rClient",
    "Slic3rCommandError",
    "Slic3rConfig",
    "Slic3rModel",
    "Slic3rNativeConfigHandle",
    "Slic3rNativeModelHandle",
    "Slic3rRunResult",
    "Slic3rTransforms",
    "apply_transforms",
    "load_config",
    "load_model",
    "main",
    "save_config",
    "slice_to_gcode",
    "validate_config",
]
