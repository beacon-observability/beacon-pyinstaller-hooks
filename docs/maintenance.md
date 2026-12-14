# Maintenance

Beacon PyInstaller Hooks is an independently versioned extension. The initial
implementation uses PyInstaller's public hook APIs. It carries no downstream
copy of PyInstaller, the community hooks or the Python instrumentation SDKs.
This keeps the application's build tool and telemetry dependencies under the
application owner's control.

## Responsibilities

| Component | Scope |
| --- | --- |
| [PyInstaller](https://github.com/pyinstaller/pyinstaller) | Analyzes the application, discovers hook directories and runs hooks in the frozen process. |
| [Community hooks](https://github.com/pyinstaller/pyinstaller-hooks-contrib) | Provide package-specific collection, including OpenTelemetry SDK components. |
| This package | On opt-in, [collects](../src/beacon_pyinstaller_hooks/collect.py) installed OpenTelemetry entry points and metadata, then [initializes](../src/beacon_pyinstaller_hooks/runtime.py) instrumentation before the application entry point. |
| [Beacon Python](https://github.com/beacon-observability/beacon-python) and [OpenTelemetry Python Contrib](https://github.com/open-telemetry/opentelemetry-python-contrib) | Supply the selected distribution and instrumentors. Beacon Python owns its profiling exporter and wire format. |

## Reviewing upstream changes

Keep the installed package requirements in [pyproject.toml](../pyproject.toml).
The [Beacon](../tests/requirements-beacon.txt), [OpenTelemetry](../tests/requirements-otel.txt)
and [test toolchain](../tests/requirements-build.txt) files pin the primary
test dependencies. They do not constrain the application's PyInstaller version.
The isolated package build uses setuptools 77.0.3 or later for SPDX metadata.
The older setuptools in the test environments supplies `pkg_resources` to PyInstaller 5.

When a dependency changes, record its release or full source commit. Check
entry point groups, metadata, hook ordering and initialization behavior against
the previous baseline. Run the [regression suites](../CONTRIBUTING.md#reproduce-and-test)
before updating the [validation record](validation.md). If upstream covers the
same behavior, verify equivalence across the supported builds before removing
local code. Preserve source attribution and license notices for any imported code.

This approach follows Beacon's [maintenance principles](https://github.com/beacon-observability/beacon-spec/blob/bed177330af64af71d044e78f0533bd57c7ae4a8/docs/maintenance.md)
and [onboarding guide](https://github.com/beacon-observability/beacon-spec/blob/bed177330af64af71d044e78f0533bd57c7ae4a8/docs/language-onboarding.md).
See the [release checklist](releasing.md) for publication and rollback.
