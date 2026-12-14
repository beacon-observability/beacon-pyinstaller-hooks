# Validation record

2026-12-14 · Local development build `0.1.0.dev0` · macOS ARM64 · Python 3.11.8 · Flask 2.3.2

## Test environments

Each test starts with the application's build tools in a separate virtual
environment. The install check compares the PyInstaller version and SHA-256
of its command before and after installing the hooks.

| Instrumentation | PyInstaller | packaging | Installed artifact |
| --- | --- | --- | --- |
| OpenTelemetry SDK 1.45.1, distro 0.66b1 | 5.13.2 | 22.0 | Wheel |
| OpenTelemetry SDK 1.45.1, distro 0.66b1 | 6.17.0 | 26.4 | Source distribution |
| Beacon OTel and Profiling 1.5.0, SDK 1.45.2 | 5.13.2 | 26.4 | Source distribution |
| Beacon OTel and Profiling 1.5.0, SDK 1.45.2 | 6.17.0 | 26.4 | Wheel |

The test environments use pyinstaller-hooks-contrib 2026.11 and setuptools
75.8.2. See the [test commands](../CONTRIBUTING.md#reproduce-and-test)
and [maintenance notes](maintenance.md) for the scope of these versions.
All four environments passed the installation check, dependency check and
18 unit tests. The results below come from local runs.

## Application behavior

The [native comparison](../tests/test_native_compatibility.py) runs the same
application in three configurations. The ordinary build omits the marker.
The instrumented build runs once with collection enabled and again with
`OTEL_SDK_DISABLED=true`. Each configuration exercises trusted and untrusted
device certificates in onedir, onefile and spec builds.

The comparison checks response status and body, certificate validation, the
existing dynamic import, a data file, custom runtime hook order and unchanged
source and spec files. It also checks which runs export spans. All 18 cases
passed in each of the four environments (72 total).

With PyInstaller 6.17.0 and no instrumentation SDK, the ordinary executable
started successfully. Opting in stopped the build with guidance for both
Beacon and OpenTelemetry.

Both OpenTelemetry environments also passed the [additional application
fixtures](../tests/test_integration.py) and [multiprocessing test](../tests/test_multiprocessing.py).
An invalid exporter produced a startup warning and the device request still
returned HTTP 200. The spawn worker and parent exported spans while the
resource tracker skipped automatic initialization.

## Tracing and profiling

The device fixture sends real loopback requests for normal operation, a slow
device and a failed upload. The receiver decodes OTLP/HTTP and checks one
Flask server span and two child HTTP client spans for each request. All three
cases passed in source, onedir and onefile mode for each environment.

The [Beacon profile test](../tests/beacon/verify_profiles.py) reuses the
executables from the trace test. It matches pprof wall-time samples to the
exported trace and span IDs and checks the local root span and endpoint.
Heap samples describe the process. Lock profiling is disabled by default.

| PyInstaller | Build | Traces with a matching wall-time sample | Matching samples | Buffer drops logged |
| --- | --- | --- | --- | --- |
| 5.13.2 | onedir | 4/4 | 76 | 1 |
| 5.13.2 | onefile | 4/4 | 46 | 3 |
| 6.17.0 | onedir | 4/4 | 63 | 2 |
| 6.17.0 | onefile | 4/4 | 58 | 1 |

These counts describe one run of each fixture. Sample counts vary between runs.

Beacon Profiling 1.5.0 sends `service`, `env` and `version` in
`event.json.tags_profiler`. The test compares their values to the OTLP
resource attributes `service.name`, `deployment.environment.name` and
`service.version`. The top-level event version identifies the protocol.
The [shared identity specification](https://github.com/beacon-observability/beacon-spec/blob/bed177330af64af71d044e78f0533bd57c7ae4a8/spec/profiling-service-identity.md)
uses resource keys for direct uploads. Unit tests cover that format.
The hooks leave the exporter payload unchanged.

## Limits

- A user runtime hook that constructs Flask before initialization can leave
  the inbound span missing. The application still responded in the fixture.
- PyInstaller 5.13.2 warned about hidden imports under `pkg_resources._vendor.jaraco`
  with the selected test toolchain. The warnings did not prevent the tested
  frozen applications from starting.
- The profiler reported dropped samples when its buffer filled. Trace
  correlation depends on sampling and workload.
- The local receivers do not verify DataKit ingestion, storage or UI display.
  Windows executables and Windows services require separate Windows runs.
