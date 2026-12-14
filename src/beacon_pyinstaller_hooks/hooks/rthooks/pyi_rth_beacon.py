"""Run after custom user hooks and before the entry script."""

from beacon_pyinstaller_hooks.runtime import initialize_once

initialize_once()
