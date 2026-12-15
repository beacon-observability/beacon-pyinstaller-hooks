# Beacon PyInstaller Hooks

[English](README.md) · [贡献指南](CONTRIBUTING.md) · [变更记录](CHANGELOG.md) · [Apache 2.0](LICENSE)

`beacon-pyinstaller-hooks` 为使用 PyInstaller 打包的 Python 应用提供 [Beacon](https://github.com/beacon-observability/beacon-python) 自动插桩支持，无需修改应用代码。

Beacon 在运行时加载插桩插件，PyInstaller 的静态分析可能遗漏这些依赖。扩展在打包时收集插件及其注册信息，并在入口脚本执行前初始化 Beacon。

## 安装

请在运行 PyInstaller 的构建环境中安装扩展，要求 Python 3.10 及以上。从本地源码安装时，在仓库的上级目录执行以下命令。

```sh
python -m pip install ./beacon-pyinstaller-hooks
```

如果已有 0.1.0 的 wheel 文件，也可以直接在文件所在目录安装。

```sh
python -m pip install ./beacon_pyinstaller_hooks-0.1.0-py3-none-any.whl
```

扩展不会安装或替换 PyInstaller。打包前，请在同一环境中安装 [Beacon 及应用所需的插桩插件](https://beacon-observability.github.io/docs/zh-Hans/zero-code/python)。如需 [Profiling](https://beacon-observability.github.io/docs/zh-Hans/profiling/python)，同时安装 `beacon-profiling`。

## 打包

仅安装扩展不会启用自动插桩。请选择与现有构建方式对应的配置，重新打包应用。

### 从 Python 脚本打包

在原命令中追加 `--hidden-import beacon_pyinstaller_bootstrap`，保留其他选项和已有的隐藏导入。

```sh
pyinstaller --onefile --hidden-import beacon_pyinstaller_bootstrap main.py
```

### 从 `.spec` 文件打包

在 [`.spec` 文件](https://pyinstaller.org/en/stable/spec-files.html)中，将 `'beacon_pyinstaller_bootstrap'` 追加到 `Analysis` 的 `hiddenimports` 列表。打包命令保持不变，例如 `pyinstaller main.spec`。

## 部署

使用 `--onefile` 时，部署生成的可执行文件。使用 `--onedir` 时，部署整个输出目录。目标机器无需另装 Beacon 或本扩展。

打包后的程序可直接运行，无需使用 `beacon` 启动器。以下两个环境变量用于指定 Beacon 发行版和配置器，请在应用进程启动前设置。

```text
OTEL_PYTHON_DISTRO=beacon
OTEL_PYTHON_CONFIGURATOR=beacon
```

服务名、上报协议和地址可沿用已有的 `OTEL_*` 环境变量。如果原来通过 `beacon` 命令行参数配置采集，请改用对应的环境变量。例如，`--service_name device-collector` 对应 `OTEL_SERVICE_NAME=device-collector`。

## OpenTelemetry 兼容性

已使用原生 OpenTelemetry 自动插桩的应用也可以通过上述隐藏导入启用扩展。保留原有的插件、导出器和环境变量，无需安装 Beacon 或设置上述两个 Beacon 变量。
