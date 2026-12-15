# Release checklist

Maintainers control releases through the manual [Publish to PyPI workflow](../.github/workflows/release.yml).
The default run builds and tests distributions without publishing. Pushing a
commit or creating a tag does not start a release.

## One-time setup

In [GitHub Environments](https://github.com/beacon-observability/beacon-pyinstaller-hooks/settings/environments),
create `pypi` before enabling releases. Under **Selected branches and tags**,
allow only **Tag** `v*`. **Required reviewers** are optional. Without them,
anyone with repository write access can manually trigger a release that meets
the workflow conditions. If reviewers are configured, the publishing job also
waits for their approval. Leave **Prevent self-review** unchecked if the same
maintainer should start and approve a release. Save the environment settings.

To restrict who can create, update or delete release tags, configure a
separate repository ruleset. The environment rule controls which tags can
deploy to PyPI.

In [Actions variables](https://github.com/beacon-observability/beacon-pyinstaller-hooks/settings/variables/actions),
set the **repository variable** `BEACON_PYPI_RELEASE_ENABLED` to `false` until
the publisher and environment settings are ready. Only `true` enables publication.
An environment variable is unavailable to the build job.

For the first release, a designated Beacon maintainer registers a
[pending GitHub publisher](https://pypi.org/manage/account/publishing/) on PyPI.
Use the following values exactly.

| PyPI field | Value |
| --- | --- |
| PyPI Project Name | `beacon-pyinstaller-hooks` |
| Owner | `beacon-observability` |
| Repository name | `beacon-pyinstaller-hooks` |
| Workflow name | `release.yml` |
| Environment name | `pypi` |

Use the workflow filename only. The first successful upload creates the project.
A [pending publisher](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
does not reserve its name. Confirm the project ownership with the team.
Only the publishing job requests an OIDC token. No PyPI password or API token
is needed.

## Prepare the candidate

1. Set the version and verify the repository and issue links in
   [pyproject.toml](../pyproject.toml). Update the [changelog](../CHANGELOG.md)
   and both READMEs. Include the release workflow on the default branch and in
   the commit to be tagged.
2. In **Actions → Publish to PyPI → Run workflow**, choose the candidate
   branch and leave `publish` unchecked. To rehearse from the current branch
   with GitHub CLI, push the branch first and run the following command.

   ```sh
   gh workflow run release.yml --ref "$(git branch --show-current)" -f publish=false
   ```

   In the **Check distributions** run, verify that `build` and all four
   compatibility jobs pass and that `publish` is skipped. Inspect the wheel
   and source archive for the license, marker module, hooks and `pyinstaller40`
   entry point. The rehearsal does not request a PyPI token or test the
   publisher configuration.
3. Record the [tested scope](validation.md), dependency sources and tool versions.
   The [integration scripts](../CONTRIBUTING.md#common-checks) rely on POSIX.
   Build and run the EXE on Windows before claiming Windows support. Verify
   the receiver, protocol and stored data before making ingestion claims.

## Publish a reviewed tag

1. A maintainer tags the reviewed commit with `v` followed by the exact package
   version. Development and local versions are rejected. Enable the repository
   variable above. For example, to publish version `0.1.1` from tag `v0.1.1`,
   run the following from this repository with GitHub CLI.

   ```sh
   gh workflow run release.yml --ref v0.1.1 -f publish=true
   ```

2. The workflow builds the wheel and source archive once, checks them with
   Twine and passes their artifact ID to the [compatibility matrix](../.github/workflows/ci.yml).
   All four jobs must pass. If required reviewers are configured, the reviewer
   checks the tag, commit and SHA-256 digests in that run's summary before
   approving the `pypi` deployment.
   The publishing job downloads the same files and verifies both digests.
3. Reinstall the exact published version from PyPI in a fresh build environment
   and repeat a frozen application test. Include the checksums, compatibility
   limits and rollback steps in release notes. Keep tags and files immutable.
   Link the verified release from [Beacon Docs](https://github.com/beacon-observability/docs).

## Roll back

For an affected application, restore the previous executable or complete
distribution directory. To skip initialization on the next start, set
`OTEL_SDK_DISABLED=true` in the process environment. For a permanent removal,
drop the marker from the command or spec file and rebuild. Uninstalling the
build extension leaves existing binaries unchanged.

If publication is incomplete or a defect is confirmed, document the affected
version and recovery steps. Publish corrected artifacts under a new version.
