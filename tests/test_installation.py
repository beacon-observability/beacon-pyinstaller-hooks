"""Verify the installed extension and opt-in hook contract."""

from importlib import metadata
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest.mock import patch

import PyInstaller
from packaging.requirements import Requirement

from beacon_pyinstaller_hooks import get_hook_dirs


class InstallationTests(unittest.TestCase):
    def test_only_direct_dependency_is_packaging(self):
        requirements = metadata.requires('beacon-pyinstaller-hooks') or []
        self.assertEqual([Requirement(item) for item in requirements],
                         [Requirement('packaging>=22.0')])

    def test_distribution_only_registers_hook_directory(self):
        package = metadata.distribution('beacon-pyinstaller-hooks')
        self.assertEqual([(ep.group, ep.name) for ep in package.entry_points],
                         [('pyinstaller40', 'hook-dirs')])
        [entry] = package.entry_points
        [directory] = entry.load()()
        for path in ('hook-beacon_pyinstaller_bootstrap.py', 'rthooks.dat',
                     'rthooks/pyi_rth_beacon.py'):
            self.assertTrue((Path(directory) / path).is_file(), path)

    def test_discovery_and_marker_do_not_start_instrumentation(self):
        subprocess.run([sys.executable, '-I', '-c', """
import sys
import beacon_pyinstaller_bootstrap
from beacon_pyinstaller_hooks import get_hook_dirs
assert get_hook_dirs()
assert 'PyInstaller' not in sys.modules
assert 'opentelemetry.instrumentation.auto_instrumentation' not in sys.modules
"""], check=True)

    def test_opted_in_build_uses_collector_without_version_gate(self):
        [directory] = get_hook_dirs()
        hook = Path(directory) / 'hook-beacon_pyinstaller_bootstrap.py'
        expected = ([('metadata', '.')], ['example.plugin'], ['example'])
        # Alter the version label only. Exercise real bundlers in integration tests.
        for version in ('5.13.2', '6.17.0', 'local-build'):
            with self.subTest(version=version), patch(
                'beacon_pyinstaller_hooks.collect.collect_support', return_value=expected
            ) as collect, patch.object(PyInstaller, '__version__', version):
                namespace = runpy.run_path(str(hook))
                collect.assert_called_once_with()
                self.assertEqual((namespace['datas'], namespace['hiddenimports'],
                                  namespace['selected_distributions']), expected)


if __name__ == '__main__':
    unittest.main()
