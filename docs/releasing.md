# Release checklist

This package has its own release schedule. Maintainers approve the release and
control publishing access. A local development build does not establish a public
release.

## Prepare the candidate

1. Confirm the distribution name, publication channel, ownership and publishing
   permissions. Once the repository is public, add its verified repository
   and issue tracker URLs to `[project.urls]`. Keep publishing credentials
   separate from pull request jobs.
2. Set the intended version in [pyproject.toml](../pyproject.toml), update the
   [changelog](../CHANGELOG.md) and check both READMEs. Record the reviewed
   commit, dependency sources, resolved versions and build tool versions.
3. From a clean checkout of that commit with an empty `dist/` directory, run
   `uv build`. Record the filenames and SHA-256 digests of the source archive
   and wheel. Check their version, metadata, license, marker module, hook files
   and `pyinstaller40` entry point.

## Validate and publish

1. Install each candidate artifact in a fresh environment with the target
   PyInstaller already installed. In the [common checks](../CONTRIBUTING.md#common-checks),
   replace the local project argument `.` with the exact artifact path. Run
   `uv pip check` and verify that the PyInstaller version is unchanged.
2. Run the relevant suites and record the [tested scope](validation.md). Test
   Windows executables on Windows before claiming Windows support. For any
   ingestion claim, verify the actual receiver version, protocol and stored data.
3. After approval, tag the tested commit and publish the exact files whose
   digests passed verification. Include checksums, compatibility limits and
   rollback steps in the release notes. Keep published tags and files immutable.
4. Reinstall from the public channel in a clean environment, verify the
   downloaded files and repeat a frozen application test. Once confirmed,
   link the versioned instructions and release from [Beacon Docs](https://github.com/beacon-observability/docs).

## Roll back

For an affected application, restore the previous executable or complete
distribution directory. To skip initialization on the next start, set
`OTEL_SDK_DISABLED=true` in the process environment. For a permanent removal,
drop the marker from the command or spec file and rebuild. Uninstalling the
build extension leaves existing binaries unchanged.

If publication is incomplete or a defect is confirmed, document the affected
version and recovery steps. Publish corrected artifacts under a new version.
