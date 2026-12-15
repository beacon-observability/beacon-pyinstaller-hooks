# Beacon PyInstaller Hooks

[English](README.md) · [贡献指南](CONTRIBUTING.md) · [变更记录](CHANGELOG.md) · [Apache 2.0](LICENSE)

`beacon-pyinstaller-hooks` 为使用 PyInstaller 打包的 Python 应用提供 [Beacon](https://github.com/beacon-observability/beacon-python) 自动插桩支持，无需修改应用代码。

Beacon 在运行时加载插桩插件，PyInstaller 的静态分析可能遗漏这些依赖。扩展在打包时收集插件及其注册信息，并在入口脚本执行前初始化 Beacon。

## 安装

请在运行 PyInstaller 的构建环境中安装扩展，要求 Python 3.10 及以上。

```sh
pip install beacon-pyinstaller-hooks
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

通过 `beacon` 命令启动应用时，启动器会自动设置以下两个变量。直接运行打包后的程序时，可在启动前显式设置它们，确保选择 Beacon。

```text
OTEL_PYTHON_DISTRO=beacon
OTEL_PYTHON_CONFIGURATOR=beacon
```

| 环境变量 | 作用 |
| --- | --- |
| `OTEL_PYTHON_DISTRO` | 选择 Beacon 发行版，提供默认的导出器和上报协议，保留已有的显式配置。 |
| `OTEL_PYTHON_CONFIGURATOR` | 选择 Beacon 配置器，根据 `OTEL_*` 环境变量初始化 SDK、采样器和导出器。 |

Profiling 是否启用由 `OTEL_PROFILING_ENABLED` 控制。

服务名、上报协议和地址可沿用已有的 `OTEL_*` 环境变量。如果原来通过 `beacon` 命令行参数配置采集，请改用对应的环境变量。例如，`--service_name device-collector` 对应 `OTEL_SERVICE_NAME=device-collector`。

## OpenTelemetry 兼容性

已使用原生 OpenTelemetry 自动插桩的应用也可以通过上述隐藏导入启用扩展。保留原有的插件、导出器和环境变量，无需安装 Beacon 或设置上述两个 Beacon 变量。
