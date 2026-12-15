# Validation record

## 0.1.0

On 2026-12-15, the wheel and source distribution passed `twine check --strict`
with Twine 7.0.0. The seven hook and bootstrap files in the wheel matched
the development build byte for byte. In each of the four macOS environments
listed below, the selected package installed without changing the PyInstaller
version or executable checksum. Dependency checks and all 18 unit tests passed
in each environment.

See [release rehearsals](https://github.com/beacon-observability/beacon-pyinstaller-hooks/actions/workflows/release.yml)
for the Ubuntu build and integration results by commit. The Windows results
below were collected with the development build.

## 0.1.0.dev0 on macOS ARM64

2026-12-14 · Python 3.11.8 · Flask 2.3.2

### Test environments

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

### Application behavior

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

### Tracing and profiling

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

## 0.1.0.dev0 on Windows Server 2022 Datacenter x64

2026-12-15 · Python 3.11.8 · Flask 2.3.2 · Waitress 3.0.2

All four SDK and PyInstaller combinations above preserved the PyInstaller
version and executable checksum. Each produced an ordinary onefile build and
three instrumented builds (onefile, onedir and an existing onedir spec).
All 16 builds succeeded. Each instrumented build exported seven traces and
21 application spans to a local receiver. Beacon wall-time samples matched
six of seven traces for PyInstaller 5.13.2 onefile and all seven for each
of the other five Beacon builds.

For each onefile comparison, normal requests, slow device reads and failed
uploads returned identical HTTP status codes and bodies across ordinary,
SDK-disabled and instrumented runs, including when the telemetry receiver
returned HTTP 503. This check did not simulate a stalled connection.

WinSW 2.12.0 ran two onefile builds as Windows services (OpenTelemetry with
PyInstaller 5.13.2 and Beacon with PyInstaller 6.17.0). After export through
DataKit 2.21.0, a backend query confirmed ten complete traces and 30
application spans. In the final run, 65 wall-time samples from a stored
pprof profile matched spans across all five Beacon traces. Excluding the
profile upload URL from Requests
instrumentation removed extra traces for those uploads.

On the shared two-vCPU, 4 GiB host, adding heap sampling raised median
request latency above one second in both short runs. Measure its overhead
on the intended host before enabling it.

## Limits

- A user runtime hook that constructs Flask before initialization can leave
  the inbound span missing. The application still responded in the fixture.
- PyInstaller 5.13.2 warned about hidden imports under `pkg_resources._vendor.jaraco`
  with the selected test toolchain. The warnings did not prevent the tested
  frozen applications from starting.
- The profiler reported dropped samples when its buffer filled. Trace
  correlation depends on sampling and workload.
- The Windows service checks verified backend ingestion and stored profiles.
  The tests did not cover UI navigation, CPU-time sampling, a
  separate clean deployment host or sustained load.
