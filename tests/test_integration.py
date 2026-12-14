"""Real frozen-app compatibility checks for the generic PyInstaller support.

Run with the lab's Python environment after installing the local support wheel.
This fixture runner requires POSIX process control.
"""

from hashlib import sha256
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import tempfile
import threading
import time
from uuid import uuid4

import requests

SUPPORT = Path(__file__).resolve().parents[1]
RESULTS = SUPPORT / 'validation' / 'generic-results'
spec = importlib.util.spec_from_file_location('generic_lab_receiver', Path(__file__).with_name('fixture_receiver.py'))
receiver_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(receiver_module)


SERVICE = '''import os
from pathlib import Path
import requests
from flask import Flask

def create_app():
    app = Flask(__name__)
    @app.get('/health')
    def health():
        return {'resource': Path(__file__).with_name('device-config.txt').read_text(),
                'existing_hook': os.environ.get('EXISTING_HOOK_RAN'),
                'tag': os.environ.get('APPLICATION_TAG')}
    @app.post('/collect')
    def collect():
        source = requests.get(os.environ['DEVICE_URL'], timeout=5)
        source.raise_for_status()
        destination = requests.post(os.environ['UPLOAD_URL'], json=source.json(), timeout=5)
        destination.raise_for_status()
        return {'uploaded': True}
    return app

app = create_app()
'''

STATIC_ENTRY = '''import argparse
import os
from app_pkg.service import app
from waitress import serve

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--tag', required=True)
    args = parser.parse_args()
    os.environ['APPLICATION_TAG'] = args.tag
    serve(app, host='127.0.0.1', port=int(os.environ['APP_PORT']))
'''

FACTORY_ENTRY = STATIC_ENTRY.replace('from app_pkg.service import app',
                                    'from app_pkg.service import create_app')
FACTORY_ENTRY = FACTORY_ENTRY.replace('serve(app,', 'serve(create_app(),')

PLAIN_ENTRY = '''import json
import os
import requests

if __name__ == '__main__':
    response = requests.get(os.environ['DEVICE_URL'], timeout=5)
    response.raise_for_status()
    print(json.dumps({'http_status': response.status_code, 'device': response.json()}))
'''


def write_fixture():
    fixture = Path(tempfile.mkdtemp(prefix='otel-generic-integration-'))
    (fixture / 'app_pkg').mkdir()
    (fixture / 'bin').mkdir()
    files = {
        'app_pkg/__init__.py': '',
        'app_pkg/service.py': SERVICE,
        'app_pkg/device-config.txt': 'customer-resource-preserved',
        'customer_entry.py': STATIC_ENTRY,
        'bin/factory_entry.py': FACTORY_ENTRY,
        'plain_client.py': PLAIN_ENTRY,
        'prepare.py': ("import os, sys\n"
                       "if 'requests' in sys.modules or 'flask' in sys.modules:\n"
                       "    raise RuntimeError('application libraries loaded before setup')\n"
                       "os.environ['PREPARED'] = 'yes'\n"),
        'original_runtime_hook.py': ("import os\n"
                                     "if os.environ.get('FIXTURE_PRELOAD_APP') == 'yes':\n"
                                     "    from app_pkg.service import app\n"
                                     "os.environ['EXISTING_HOOK_RAN'] = os.environ['PREPARED']\n"),
    }
    for name, contents in files.items():
        (fixture / name).write_text(contents)
    # The spec fixture explicitly integrates the support package. Once configured,
    # builds must not rewrite it, its resource settings, or its original hook.
    spec_text = '''a = Analysis(
    [ENTRY], pathex=[ROOT], binaries=[],
    datas=[(RESOURCE, 'app_pkg')],
    hiddenimports=['beacon_pyinstaller_bootstrap'],
    hookspath=[], hooksconfig={}, runtime_hooks=[PREP_HOOK, USER_HOOK], excludes=[], noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='existing-spec', console=True)
coll = COLLECT(exe, a.binaries, a.datas, name='existing-spec')
'''
    for key, value in {
        'ENTRY': str(fixture / 'customer_entry.py'),
        'ROOT': str(fixture),
        'RESOURCE': str(fixture / 'app_pkg/device-config.txt'),
        'PREP_HOOK': str(fixture / 'prepare.py'),
        'USER_HOOK': str(fixture / 'original_runtime_hook.py'),
    }.items():
        spec_text = spec_text.replace(key, repr(value))
    (fixture / 'customer-existing.spec').write_text(spec_text)
    originals = {str(path.relative_to(fixture)): sha256(path.read_bytes()).hexdigest()
                 for path in fixture.rglob('*') if path.is_file()}
    return fixture, originals


def build(fixture, label, entry, onefile=False, existing_spec=False):
    command = [str(Path(sys.executable).parent / 'pyinstaller'), '--noconfirm']
    if existing_spec:
        command.append(entry)
    else:
        command += ['--hidden-import', 'beacon_pyinstaller_bootstrap', entry, '--name', label]
        if onefile:
            command.append('--onefile')
        if entry != 'plain_client.py':
            command += ['--paths', str(fixture), '--runtime-hook', 'prepare.py',
                        '--runtime-hook', 'original_runtime_hook.py',
                        '--add-data', 'app_pkg/device-config.txt:app_pkg']
    command += ['--distpath', str(fixture / 'dist'), '--workpath', str(fixture / ('build-' + label))]
    (RESULTS / (label + '-build-command.json')).write_text(json.dumps(command, indent=2))
    with (RESULTS / (label + '-build.log')).open('w') as log:
        subprocess.run(command, cwd=fixture, stdout=log, stderr=subprocess.STDOUT, check=True)
    executable = fixture / 'dist' / label
    return executable if onefile else executable / label


def environment(label, receiver_port, port=None, disabled=False):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith('OTEL_') and key not in ('PYTHONPATH', 'PYTHONHOME')}
    env.update({
        'APP_PORT': str(port or 0),
        'DEVICE_URL': f'http://127.0.0.1:{receiver_port}/device',
        'UPLOAD_URL': f'http://127.0.0.1:{receiver_port}/upload',
        'OTEL_SERVICE_NAME': label,
        'OTEL_TRACES_EXPORTER': 'otlp',
        'OTEL_METRICS_EXPORTER': 'none',
        'OTEL_LOGS_EXPORTER': 'none',
        'OTEL_EXPORTER_OTLP_PROTOCOL': 'http/protobuf',
        'OTEL_EXPORTER_OTLP_TRACES_ENDPOINT': f'http://127.0.0.1:{receiver_port}/v1/traces',
        'OTEL_BSP_SCHEDULE_DELAY': '100',
        'OTEL_TRACES_SAMPLER': 'always_on',
        'OTEL_PROPAGATORS': 'tracecontext,baggage',
        'OTEL_PYTHON_FLASK_EXCLUDED_URLS': '/health',
        'OTEL_SDK_DISABLED': 'true' if disabled else 'false',
        'NO_PROXY': '127.0.0.1,localhost',
    })
    return env


def get_spans(label, trace_id=None):
    with receiver_module.LOCK:
        return [span for span in receiver_module.SPANS
                if span['service'] == label and (trace_id is None or span['trace_id'] == trace_id)]


def stop(process):
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)


def verify_web(fixture, label, executable, receiver_port, *, preload=False):
    port = receiver_module.free_port()
    env = environment(label, receiver_port, port)
    env['FIXTURE_PRELOAD_APP'] = 'yes' if preload else 'no'
    session = requests.Session()
    session.trust_env = False
    checks = []
    with (RESULTS / (label + '-run.log')).open('w') as log:
        process = subprocess.Popen([str(executable), '--tag', 'customer-argument'], cwd=fixture,
                                   env=env, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f'{label} exited before readiness: {process.returncode}')
                try:
                    response = session.get(f'http://127.0.0.1:{port}/health', timeout=.3)
                    if response.status_code == 200:
                        assert response.json() == {
                            'resource': 'customer-resource-preserved',
                            'existing_hook': 'yes', 'tag': 'customer-argument'}, response.text
                        break
                except requests.RequestException:
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError(f'{label} readiness timeout')
            scenarios = [
                ('normal', 0, 200, 200), ('slow-device', .3, 200, 200),
                ('upload-error', 0, 503, 500),
            ]
            for scenario, delay, upload_status, expected in (scenarios[:1] if preload else scenarios):
                with receiver_module.LOCK:
                    receiver_module.SCENARIO.update(delay=delay, upload_status=upload_status)
                trace_id, parent = uuid4().hex, uuid4().hex[:16]
                response = session.post(f'http://127.0.0.1:{port}/collect',
                    headers={'traceparent': f'00-{trace_id}-{parent}-01'}, timeout=10)
                assert response.status_code == expected
                if expected == 200:
                    assert response.json() == {'uploaded': True}, response.text
                if preload:
                    # A Flask object constructed before automatic instrumentation
                    # can miss the inbound span. Inspect all exports after shutdown.
                    break
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    spans = get_spans(label, trace_id)
                    if len(spans) >= 3:
                        break
                    time.sleep(.1)
                server = [span for span in spans if span['kind'] == 2]
                clients = [span for span in spans if span['kind'] == 3]
                assert len(spans) == 3 and len(server) == 1 and len(clients) == 2, spans
                assert server[0]['parent_span_id'] == parent
                assert all(span['parent_span_id'] == server[0]['span_id'] for span in clients)
                device = next(span for span in clients if '/device' in str(span['attributes']))
                upload = next(span for span in clients if '/upload' in str(span['attributes']))
                if scenario == 'slow-device':
                    assert device['duration_ms'] >= 250
                if scenario == 'upload-error':
                    assert upload['status'] == 2 and server[0]['status'] == 2
                    assert 'exception' in server[0]['events']
                checks.append({'scenario': scenario, 'status': 'passed', 'spans': spans})
        finally:
            stop(process)
            session.close()
    assert process.returncode == 0, (label, process.returncode)
    if preload:
        spans = get_spans(label)
        clients = [span for span in spans if span['kind'] == 3]
        assert len(clients) == 2, spans
        for endpoint in ('/device', '/upload'):
            assert any(endpoint in str(span['attributes']) for span in clients), spans
        return {'case': label, 'process_exit_code': process.returncode, 'business': response.json(),
                'http_status': response.status_code, 'spans': spans,
                'incoming_server_span_observed': any(
                    span['kind'] == 2 and span['trace_id'] == trace_id for span in spans),
                'scope': 'Business compatibility only. Early Flask instances may lack inbound instrumentation.'}
    return {'case': label, 'checks': checks, 'resource_and_original_hook_preserved': True,
            'custom_application_arguments_preserved': True, 'process_exit_code': process.returncode}


def verify_plain(fixture, label, executable, receiver_port, *, disabled=False, bad_exporter=False):
    with receiver_module.LOCK:
        receiver_module.SCENARIO.update(delay=0, upload_status=200)
    env = environment(label, receiver_port, disabled=disabled)
    if bad_exporter:
        env['OTEL_TRACES_EXPORTER'] = 'missing-test-exporter'
    result = subprocess.run([str(executable)], cwd=fixture, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30)
    (RESULTS / (label + '-run.log')).write_text(result.stdout + '\nSTDERR:\n' + result.stderr)
    assert result.returncode == 0, (label, result.stderr)
    assert json.loads(result.stdout)['http_status'] == 200
    time.sleep(.3)
    spans = get_spans(label)
    if bad_exporter:
        assert 'continuing application startup' in result.stderr, result.stderr
        assert 'missing-test-exporter' in result.stderr, result.stderr
    if disabled or bad_exporter:
        assert not spans, spans
    else:
        assert len(spans) == 1 and spans[0]['kind'] == 3, spans
    return {'case': label, 'status': 'passed', 'sdk_disabled': disabled,
            'process_exit_code': result.returncode, 'spans': spans}


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    fixture, originals = write_fixture()
    receiver = receiver_module.ThreadingHTTPServer(('127.0.0.1', 0), receiver_module.Receiver)
    thread = threading.Thread(target=receiver.serve_forever, daemon=True)
    thread.start()
    report = {'python': sys.version, 'platform': platform.platform(), 'fixture': str(fixture),
              'scope': 'POSIX frozen-app fixtures with a local OTLP receiver',
              'versions': {name: importlib.metadata.version(name) for name in (
                  'beacon-pyinstaller-hooks', 'pyinstaller', 'pyinstaller-hooks-contrib', 'opentelemetry-sdk')},
              'original_input_sha256': originals, 'results': []}
    try:
        for label, entry, onefile, existing_spec in [
            ('static-resource', 'customer_entry.py', False, False),
            ('factory-onefile', 'bin/factory_entry.py', True, False),
            ('existing-spec', 'customer-existing.spec', False, True),
        ]:
            print('START', label, flush=True)
            executable = build(fixture, label, entry, onefile, existing_spec)
            report['results'].append(verify_web(fixture, label, executable, receiver.server_port))
            if label == 'static-resource':
                report['preloaded_flask'] = verify_web(
                    fixture, 'preloaded-flask', executable, receiver.server_port, preload=True)
                print('PASS preloaded Flask business request; inbound span observed:',
                      report['preloaded_flask']['incoming_server_span_observed'], flush=True)
            assert all(sha256((fixture / name).read_bytes()).hexdigest() == digest
                       for name, digest in originals.items())
            (RESULTS / 'verification.json').write_text(json.dumps(report, indent=2))
            print('PASS', label, flush=True)
        print('START plain-client', flush=True)
        executable = build(fixture, 'plain-client', 'plain_client.py')
        for case, options in (
            ('plain-client', {}),
            ('plain-disabled', {'disabled': True}),
            ('plain-invalid-exporter', {'bad_exporter': True}),
        ):
            report['results'].append(verify_plain(
                fixture, case, executable, receiver.server_port, **options
            ))
            print('PASS', case, flush=True)
        assert all(sha256((fixture / name).read_bytes()).hexdigest() == digest
                   for name, digest in originals.items())
        report['source_and_spec_inputs_unchanged'] = True
    finally:
        receiver.shutdown()
        receiver.server_close()
        thread.join(timeout=5)
        report['fixture_servers_stopped'] = True
        (RESULTS / 'verification.json').write_text(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
