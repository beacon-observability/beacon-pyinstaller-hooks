# Contributing

For a bug, describe the expected behavior and provide a minimal reproduction.
Include the OS, architecture, Python, PyInstaller and instrumentation versions,
build mode and relevant options. Use synthetic data and remove secrets and
machine-specific paths. Discuss changes to the public build interface with
maintainers before implementing them.

## How the hooks load

PyInstaller discovers the hook directory through the `pyinstaller40.hook-dirs`
entry point. Discovery alone must leave ordinary builds unchanged. When the
build includes `beacon_pyinstaller_bootstrap`, the build hook collects installed
OpenTelemetry entry points and distribution metadata. The `rthooks.dat` mapping
registers the runtime hook, which initializes instrumentation after user hooks
and before the application entry point. Keep initialization failures from
blocking startup and skip multiprocessing helper processes.

See the [maintenance notes](docs/maintenance.md) for the responsibilities of
the extension, PyInstaller and the instrumentation distribution.

## Reproduce and test

The current development build, `0.1.0.dev0`, has not been published to PyPI.
See the [validation record](docs/validation.md) for the macOS results and
the outstanding Windows and backend checks.

Start from a working PyInstaller build without the extra hidden import. Keep
its command, input files and expected application responses as a baseline.
Add a regression test for the change. For changes to loading or collection,
run both suites and compare application behavior as well as exported data.

Run the commands below from the repository root. The integration scripts use
POSIX process control, local loopback servers and OpenSSL on the path. Use
a fresh virtual environment for each suite and PyInstaller version. The
requirements files pin test tools and libraries. Keep them out of application
build environments.

### Prepare one environment

The examples use `uv`, Python 3.11.8 and PyInstaller 6.17.0. Choose one block.
To repeat with PyInstaller 5.13.2, use a new environment name, change the
PyInstaller pin and set `packaging==22.0` for OpenTelemetry. Keep
`packaging==26.4` for Beacon.

**Beacon**

```sh
uv venv --python 3.11.8 .venv-beacon
source .venv-beacon/bin/activate
uv pip install pyinstaller==6.17.0 packaging==26.4 -r tests/requirements-beacon.txt
```

**OpenTelemetry**

```sh
uv venv --python 3.11.8 .venv-otel
source .venv-otel/bin/activate
uv pip install pyinstaller==6.17.0 packaging==26.4 -r tests/requirements-otel.txt
```

### Common checks

Install the extension in the selected environment. For a release candidate,
replace `.` in the install command with the exact wheel or source archive
path. Check that PyInstaller retains its version after installation.

```sh
pyinstaller --version
uv pip install .
uv pip check
pyinstaller --version
python -m unittest discover -s tests -p "test_*.py" -v
python tests/test_native_compatibility.py --report validation/native-compatibility.json
```

The native comparison exercises ordinary builds and instrumented builds with
collection enabled and disabled. It covers onedir, onefile and spec builds,
custom hooks, dynamic imports, bundled data and trusted and untrusted TLS
certificates. Run the matching integration suite next. Unit test discovery
alone does not exercise the frozen applications.

### Beacon integration

```sh
python tests/beacon/verify_trace.py
python tests/beacon/verify_profiles.py
```

Run both scripts in order in the same environment. The second script reuses
the executables built by the first. It matches pprof wall-time samples to
exported trace and span IDs and checks service name, environment and version
across both signals. Heap samples describe the process. Lock profiling is
disabled by default. Results are grouped by PyInstaller version under
`validation/beacon/`.

### OpenTelemetry integration

```sh
python tests/device/verify.py
python tests/test_integration.py
python tests/test_multiprocessing.py
```

These scripts check the device service, existing hooks, resources, application
startup with an invalid exporter, and spawned processes. Keep reports under
`validation/` and `tests/device/results/` private. Save any results you need
before switching environments because later runs can overwrite them.

## Submit a change

Keep the change focused. Describe the affected builds, test commands, results
and remaining gaps in the pull request. Include a sanitized summary. For
user-visible changes, update both READMEs and the
[unreleased changelog](CHANGELOG.md#unreleased). Maintainers review and merge.

See the [release checklist](docs/releasing.md) for candidate builds and
publication steps.
