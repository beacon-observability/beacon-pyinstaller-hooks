# Beacon PyInstaller Hooks

[简体中文](https://github.com/beacon-observability/beacon-pyinstaller-hooks/blob/main/README.zh-CN.md) · [Contributing](https://github.com/beacon-observability/beacon-pyinstaller-hooks/blob/main/CONTRIBUTING.md) · [Changelog](https://github.com/beacon-observability/beacon-pyinstaller-hooks/blob/main/CHANGELOG.md) · [Apache 2.0](https://github.com/beacon-observability/beacon-pyinstaller-hooks/blob/main/LICENSE)

`beacon-pyinstaller-hooks` enables [Beacon](https://github.com/beacon-observability/beacon-python) auto-instrumentation in Python applications packaged with PyInstaller, without changes to application code.

Beacon loads instrumentors at runtime, so PyInstaller can miss them during static analysis. The hooks bundle these instrumentors and their registration metadata, then initialize Beacon before the entry script runs.

## Installation

Install the hooks in the Python environment that runs PyInstaller (Python 3.10 or later). To install from a local checkout, run this command from its parent directory.

```sh
python -m pip install ./beacon-pyinstaller-hooks
```

If you have the 0.1.0 wheel, install it from the directory containing the file instead.

```sh
python -m pip install ./beacon_pyinstaller_hooks-0.1.0-py3-none-any.whl
```

The package does not install or replace PyInstaller. Before building, install [Beacon and the instrumentors your application needs](https://beacon-observability.github.io/docs/zero-code/python) in the same environment. For [profiling](https://beacon-observability.github.io/docs/profiling/python), also install `beacon-profiling`.

## Build

Installing the hooks alone does not enable auto-instrumentation. Rebuild your application using the option that matches your build.

### Building from a Python script

Add `--hidden-import beacon_pyinstaller_bootstrap` to your command. Keep existing `--hidden-import` arguments and other options.

```sh
pyinstaller --onefile --hidden-import beacon_pyinstaller_bootstrap main.py
```

### Building from a spec file

In your [spec file](https://pyinstaller.org/en/stable/spec-files.html), append `'beacon_pyinstaller_bootstrap'` to the `hiddenimports` list in `Analysis`. Run your usual command, such as `pyinstaller main.spec`.

## Deployment

Deploy the executable for `--onefile` or the entire output directory for `--onedir`. The target machine needs no separate installation of Beacon or the hooks.

Run the executable directly without the `beacon` launcher. Set these environment variables before startup to select the Beacon distribution and configurator.

```text
OTEL_PYTHON_DISTRO=beacon
OTEL_PYTHON_CONFIGURATOR=beacon
```

Keep your existing `OTEL_*` environment variables for the service name, export protocol and endpoint. If you previously passed options to the `beacon` launcher, use the corresponding environment variables instead. For example, `--service_name device-collector` becomes `OTEL_SERVICE_NAME=device-collector`.

## OpenTelemetry compatibility

For standard OpenTelemetry auto-instrumentation, rebuild with the same hidden import. Keep your existing instrumentors, exporters and environment variables. Skip the Beacon installation and the two Beacon settings above.
