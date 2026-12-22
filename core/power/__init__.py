"""Generic programmable-power subsystem.

The public API intentionally mirrors the small surface used by the GUI:
profiles are selected by id/label, controllers are created from a profile,
and :class:`PowerSession` owns the shared connection state.
"""
from __future__ import annotations

from .base import (MAX_COMPLIANCE, MAX_DURATION, MAX_FREQUENCY,
                   MIN_COMPLIANCE, MIN_FREQUENCY, WAVEFORM_KEYS,
                   WAVEFORM_NAMES, PowerCapabilities, PowerConfig,
                   PowerController, PowerError, PowerLinkError, PowerState,
                   validate_wave)
from .controllers import (ModbusPowerController, ScpiPowerController,
                          SimulatedPowerController)
from .profiles import (PowerBackendSpec, backend_capabilities,
                       backend_id_from_label, backend_label, backend_labels,
                       backend_spec, backend_specs, ensure_profile_directory,
                       profile_directory, profile_errors, reload_profiles)
from .session import PowerSession


def create_power_controller(backend_id, config=None):
    """Create a controller from the selected profile without connecting it."""
    spec = backend_spec(backend_id)
    if spec.simulated or spec.protocol == "simulated":
        return SimulatedPowerController(spec)
    if spec.protocol == "scpi":
        return ScpiPowerController(spec)
    if spec.protocol == "modbus_rtu":
        return ModbusPowerController(spec)
    raise PowerError(f"未知电源控制器类型：{spec.protocol}")


__all__ = [
    "WAVEFORM_NAMES", "WAVEFORM_KEYS", "MIN_COMPLIANCE", "MAX_COMPLIANCE",
    "MIN_FREQUENCY", "MAX_FREQUENCY", "MAX_DURATION",
    "PowerError", "PowerLinkError", "PowerCapabilities", "PowerConfig",
    "PowerState", "PowerController", "PowerSession", "PowerBackendSpec",
    "SimulatedPowerController", "ScpiPowerController", "ModbusPowerController",
    "backend_specs", "backend_spec", "backend_labels", "backend_label",
    "backend_id_from_label", "backend_capabilities", "create_power_controller",
    "reload_profiles", "profile_errors", "profile_directory",
    "ensure_profile_directory", "validate_wave",
]
