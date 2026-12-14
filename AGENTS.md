# Working on Beacon PyInstaller Hooks

Read the [maintenance notes](docs/maintenance.md) before changing how the
hooks load. Keep the application entry point and business code unchanged.

- Preserve the existing PyInstaller command, hidden imports, data files and user
  hook order. Installing the package alone must leave ordinary builds unchanged.
- Keep discovery free of instrumentation side effects. Collect metadata without
  importing application modules. Leave exporters and profiling to the selected SDK.
- Distinguish a missing build prerequisite from a runtime initialization failure.
  Give an actionable build error and keep the application running on startup errors.
- Use isolated test environments. Follow the [contribution guide](CONTRIBUTING.md)
  and report what ran, what failed and what remains unverified.
- Keep user instructions in English and Simplified Chinese aligned. Exclude local
  paths, credentials, customer data and raw telemetry from public changes.

Leave approval, merging and release decisions to maintainers.
