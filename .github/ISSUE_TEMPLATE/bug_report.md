---
name: Bug report
about: Report a build, startup, or telemetry problem with a minimal reproduction
---

## Environment

- OS and architecture
- Python, PyInstaller, pyinstaller-hooks-contrib and beacon-pyinstaller-hooks versions
- Beacon or OpenTelemetry distribution, instrumentor and exporter versions

## Reproduction

Include a minimal example, the original build command or relevant spec settings,
and the command or settings that enable the hooks. State whether the build uses
onefile or onedir, custom runtime hooks or multiprocessing.

## Expected and observed behavior

Compare the original application, the instrumented build and, where useful,
the same build restarted with `OTEL_SDK_DISABLED=true`. Describe any change
to application behavior separately from missing telemetry.

Remove secrets, machine paths and customer data. Omit raw traces and profiles.
