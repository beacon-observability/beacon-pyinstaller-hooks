"""Compatibility checks for automatic startup and metadata selection."""

import builtins
import logging
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from beacon_pyinstaller_hooks import collect, runtime


class RuntimeCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.original_pid = runtime._attempted_pid
        runtime._attempted_pid = None
        self.environment = patch.dict(os.environ, {'OTEL_SDK_DISABLED': 'false'})
        self.environment.start()
        self.arguments = patch.object(sys, 'argv', ['customer-program', '--user-option'])
        self.arguments.start()

    def tearDown(self):
        runtime._attempted_pid = self.original_pid
        self.arguments.stop()
        self.environment.stop()

    def test_failed_probe_does_not_prevent_application_startup(self):
        reached_business = []
        with patch(
            'opentelemetry.instrumentation.auto_instrumentation.initialize',
            side_effect=RuntimeError('invalid exporter configuration'),
        ), self.assertLogs(runtime.__name__, level='WARNING') as captured:
            runtime.initialize_once()
            reached_business.append('application continued')
        self.assertEqual(reached_business, ['application continued'])
        self.assertIn('continuing application startup', captured.output[0])

    def test_failed_probe_in_windowed_program_without_stderr(self):
        logger = logging.getLogger(runtime.__name__)
        root = logging.getLogger()
        with patch(
            'opentelemetry.instrumentation.auto_instrumentation.initialize',
            side_effect=ImportError('probe component unavailable'),
        ), patch.object(sys, 'stderr', None), patch.object(logger, 'handlers', []), \
                patch.object(root, 'handlers', []), patch.object(logger, 'propagate', True):
            runtime.initialize_once()
        self.assertEqual(runtime._attempted_pid, os.getpid())

    def test_customer_log_handler_failure_cannot_turn_probe_failure_into_startup_failure(self):
        class BrokenCustomerHandler(logging.Handler):
            def emit(self, record):
                raise OSError('customer log destination is unavailable')

        logger = logging.getLogger(runtime.__name__)
        with patch(
            'opentelemetry.instrumentation.auto_instrumentation.initialize',
            side_effect=RuntimeError('probe configuration error'),
        ), patch.object(logger, 'handlers', [BrokenCustomerHandler()]), \
                patch.object(logger, 'level', logging.WARNING), \
                patch.object(logger, 'propagate', False):
            runtime.initialize_once()

    def test_duplicate_hooks_initialize_only_once_per_process(self):
        attempts = []

        def initialize(*, swallow_exceptions=True):
            attempts.append(swallow_exceptions)

        with patch('opentelemetry.instrumentation.auto_instrumentation.initialize', initialize):
            runtime.initialize_once()
            runtime.initialize_once()
        self.assertEqual(attempts, [False])

    def test_older_initializer_without_keyword_argument_still_works(self):
        attempts = []

        def initialize():
            attempts.append('initialized')

        with patch('opentelemetry.instrumentation.auto_instrumentation.initialize', initialize):
            runtime.initialize_once()
        self.assertEqual(attempts, ['initialized'])

    def test_sdk_disabled_does_not_initialize_probe(self):
        for value in ('true', ' TRUE ', '1'):
            with self.subTest(value=value):
                runtime._attempted_pid = None
                with patch.dict(os.environ, {'OTEL_SDK_DISABLED': value}), patch(
                    'opentelemetry.instrumentation.auto_instrumentation.initialize'
                ) as initialize:
                    runtime.initialize_once()
                initialize.assert_not_called()

    def test_multiprocessing_service_processes_do_not_initialize_probe(self):
        for command in (
            'from multiprocessing.resource_tracker import main;main(7)',
            'from multiprocessing.forkserver import main;main(7, 8, [], **{})',
        ):
            with self.subTest(command=command):
                runtime._attempted_pid = None
                with patch.object(sys, 'argv', ['customer-program', '-B', '-c', command]), patch(
                    'opentelemetry.instrumentation.auto_instrumentation.initialize'
                ) as initialize:
                    runtime.initialize_once()
                initialize.assert_not_called()

    def test_regular_program_arguments_do_not_look_like_service_process(self):
        self.assertFalse(runtime.is_multiprocessing_helper([
            'customer-program', '-c', 'print("normal user command")',
        ]))
        self.assertFalse(runtime.is_multiprocessing_helper([
            'customer-program', '--help',
        ]))


def distribution(name, *, groups=(), requires=()):
    return SimpleNamespace(
        metadata={'Name': name},
        entry_points=[SimpleNamespace(group=group) for group in groups],
        requires=list(requires),
    )


class MetadataCompatibilityTests(unittest.TestCase):
    def test_collects_only_probe_dependencies_and_instrumented_library_metadata(self):
        installed = [
            distribution('opentelemetry-distro', groups=(
                'opentelemetry_distro', 'opentelemetry_configurator',
            ), requires=('opentelemetry-sdk>=1',)),
            distribution('opentelemetry-sdk', requires=('normal-dependency>=1',)),
            distribution('normal-dependency', requires=('transitive-dependency',)),
            distribution('transitive-dependency'),
            distribution('custom-probe', groups=('opentelemetry_instrumentor',), requires=(
                'customer-sdk>=1; extra == "instruments"',
                'customer-choice>=2; extra == "instruments-any"',
                'customer-alias>=1; extra == "instruments_any"',
                'not-installed-sdk; extra == "instruments-any"',
                'unrelated-test-dependency; extra == "test"',
                'other-platform-package; sys_platform == "never-a-real-platform"',
            )),
            distribution('Customer_SDK', requires=('customer-runtime-dependency',)),
            distribution('customer-choice'),
            distribution('customer-alias'),
            distribution('customer-runtime-dependency'),
            distribution('unrelated-test-dependency'),
            distribution('other-platform-package'),
            distribution('unrelated-installed-package', groups=('different_plugin_group',)),
        ]
        copied = []

        def copy_metadata(name):
            copied.append(name)
            return [(f'/fake/{name}.dist-info', f'{name}.dist-info')]

        def collect_entry_point(group):
            module = 'customer_sdk' if group == 'opentelemetry_instrumentor' else 'fake.otel'
            return [], [module]

        original_import = builtins.__import__

        def prohibit_business_import(name, *args, **kwargs):
            if name in ('customer_sdk', 'customer_choice', 'customer_runtime_dependency'):
                self.fail(f'build-time collection imported a business library: {name}')
            return original_import(name, *args, **kwargs)

        with patch.object(collect, 'distributions', return_value=installed), \
                patch.object(collect, 'copy_metadata', side_effect=copy_metadata), \
                patch.object(collect, 'collect_entry_point', side_effect=collect_entry_point), \
                patch.object(builtins, '__import__', side_effect=prohibit_business_import):
            datas, modules, selected = collect.collect_support()

        self.assertEqual(set(selected), {
            'opentelemetry-distro', 'opentelemetry-sdk', 'normal-dependency',
            'transitive-dependency', 'custom-probe', 'customer-sdk',
            'customer-choice', 'customer-alias', 'customer-runtime-dependency',
        })
        self.assertIn('Customer_SDK', copied)
        self.assertNotIn('unrelated-test-dependency', copied)
        self.assertNotIn('other-platform-package', copied)
        self.assertNotIn('unrelated-installed-package', copied)
        self.assertIn('customer_sdk', modules)
        self.assertIn('opentelemetry.instrumentation.auto_instrumentation', modules)
        self.assertEqual(len(datas), len(selected))

    def test_missing_automatic_distribution_has_actionable_build_error(self):
        required = {'opentelemetry_distro', 'opentelemetry_configurator'}
        for present in (set(), {'opentelemetry_distro'}, {'opentelemetry_configurator'}):
            installed = [distribution('custom-probe', groups=present)]
            with self.subTest(present=present), patch.object(
                collect, 'distributions', return_value=installed
            ), self.assertRaises(RuntimeError) as error:
                collect.collect_support()
            message = str(error.exception)
            self.assertIn('beacon-otel', message)
            self.assertIn('opentelemetry-distro', message)
            for group in required:
                self.assertEqual(group in message, group not in present)


if __name__ == '__main__':
    unittest.main()
