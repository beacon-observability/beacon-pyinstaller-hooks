"""Expose the hook directory without importing PyInstaller or starting Beacon or OpenTelemetry."""

from pathlib import Path


def get_hook_dirs():
    return [str(Path(__file__).resolve().parent / 'hooks')]
