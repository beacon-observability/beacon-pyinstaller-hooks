# Changelog

## Unreleased

## 0.1.1

- Updated English and Chinese installation instructions to use the published
  PyPI package.
- Explained Beacon distribution and configurator selection when starting a
  packaged executable, and the separate profiling setting.
- Clarified that environment approval is optional for manual PyPI releases.

## 0.1.0

- Added opt-in PyInstaller hooks for Beacon and OpenTelemetry Python
  auto-instrumentation. Existing applications can use their own PyInstaller
  command or spec file without changing business code.
- Added startup handling for disabled instrumentation, multiprocessing helpers
  and initialization failures.
- Added comparisons against ordinary PyInstaller builds and local checks for
  traces, Beacon profiling and service identity.
- Added build diagnostics for missing distribution and configurator registrations
  with setup options for Beacon and OpenTelemetry.

See the [validation record](docs/validation.md) for tested configurations and limits.
