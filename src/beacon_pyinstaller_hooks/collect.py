"""Collect installed OTel registrations without importing business libraries."""

from collections import deque
from importlib.metadata import distributions

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from PyInstaller.utils.hooks import collect_entry_point, copy_metadata


def collect_support():
    installed = {
        canonicalize_name(dist.metadata['Name']): dist
        for dist in distributions() if dist.metadata['Name']
    }
    groups = set()
    roots = set()
    for name, dist in installed.items():
        for entry in dist.entry_points:
            if entry.group.startswith('opentelemetry_'):
                groups.add(entry.group)
                roots.add(name)
    missing = {'opentelemetry_distro', 'opentelemetry_configurator'} - groups
    if missing:
        raise RuntimeError(
            f'Missing auto-instrumentation entry point groups: {", ".join(sorted(missing))}. '
            'In the PyInstaller build environment, install either Beacon (beacon-otel) '
            'or OpenTelemetry (opentelemetry-distro). Include the exporter and '
            'instrumentors for your application, then rebuild.'
        )
    datas = set()
    modules = {'opentelemetry.instrumentation.auto_instrumentation'}
    # Reuse the public collector; the community OTel hook also runs normally.
    for group in sorted(groups):
        entry_datas, entry_modules = collect_entry_point(group)
        datas.update(entry_datas)
        modules.update(entry_modules)
    pending = deque(sorted(roots))
    selected = set()
    while pending:
        name = pending.popleft()
        if name in selected or name not in installed:
            continue
        selected.add(name)
        dist = installed[name]
        datas.update(copy_metadata(dist.metadata['Name']))
        for value in dist.requires or ():
            requirement = Requirement(value)
            # Instrumented-library metadata is needed for runtime version checks.
            if requirement.marker and not any(
                requirement.marker.evaluate({'extra': extra})
                for extra in ('', 'instruments', 'instruments-any')
            ):
                continue
            dependency = canonicalize_name(requirement.name)
            if dependency in installed:
                pending.append(dependency)
    return sorted(datas), sorted(modules), sorted(selected)
