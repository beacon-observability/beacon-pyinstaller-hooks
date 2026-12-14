"""Verify Beacon tracing in source and frozen apps without business-code changes.

Run in the isolated Beacon environment. This runner uses POSIX process signals
and a local OTLP receiver.
"""

from datetime import datetime
from hashlib import sha256
from importlib import metadata
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from uuid import uuid4

import requests

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / 'validation' / 'beacon' / ('pyinstaller-' + metadata.version('pyinstaller')) / 'trace'
RUN = RESULTS / ('run-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + str(os.getpid()))
receiver_spec = importlib.util.spec_from_file_location(
    'beacon_trace_receiver', ROOT / 'tests' / 'fixture_receiver.py',
)
receiver = importlib.util.module_from_spec(receiver_spec)
receiver_spec.loader.exec_module(receiver)

ENTRY = '''import os
from business import app
from waitress import serve

if __name__ == '__main__':
    serve(app, host='127.0.0.1', port=int(os.environ['APP_PORT']))
'''


def write_fixture():
    fixture = Path(tempfile.mkdtemp(prefix='beacon-trace-fixture-'))
    shutil.copy2(ROOT / 'tests' / 'device' / 'business.py', fixture / 'business.py')
    (fixture / 'main.py').write_text(ENTRY)
    hashes = {name: sha256((fixture / name).read_bytes()).hexdigest()
              for name in ['main.py', 'business.py']}
    assert 'opentelemetry' not in ENTRY and 'beacon' not in ENTRY
    return fixture, hashes


def base_environment(label, receiver_port, app_port):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(('OTEL_', 'BEACON_'))
           and key not in ('PYTHONPATH', 'PYTHONHOME')}
    env.update({
        'APP_PORT': str(app_port),
        'DEVICE_URL': f'http://127.0.0.1:{receiver_port}/device',
        'UPLOAD_URL': f'http://127.0.0.1:{receiver_port}/upload',
        'OTEL_SERVICE_NAME': label,
        'OTEL_PYTHON_DISTRO': 'beacon',
        'OTEL_PYTHON_CONFIGURATOR': 'beacon',
        'OTEL_TRACES_EXPORTER': 'otlp',
        'OTEL_METRICS_EXPORTER': 'none',
        'OTEL_LOGS_EXPORTER': 'none',
        'OTEL_PYTHON_LOG_AUTO_INSTRUMENTATION': 'false',
        'OTEL_EXPORTER_OTLP_PROTOCOL': 'http/protobuf',
        'OTEL_EXPORTER_OTLP_TRACES_ENDPOINT': f'http://127.0.0.1:{receiver_port}/v1/traces',
        'OTEL_BSP_SCHEDULE_DELAY': '100',
        'OTEL_TRACES_SAMPLER': 'always_on',
        'OTEL_PROPAGATORS': 'tracecontext,baggage',
        'OTEL_PYTHON_FLASK_EXCLUDED_URLS': '/health',
        'OTEL_PROFILING_ENABLED': 'false',
        'BEACON_SECURITY_ENABLED': 'false',
        'NO_PROXY': '127.0.0.1,localhost',
    })
    return env


def stop(process):
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)


def build(fixture, mode):
    label = 'beacon-trace-' + mode
    command = [str(Path(sys.executable).parent / 'pyinstaller'),
               '--hidden-import', 'beacon_pyinstaller_bootstrap', 'main.py',
               '--name', label, '--noconfirm', '--clean',
               '--distpath', str(fixture / 'dist'),
               '--workpath', str(fixture / ('build-' + mode)),
               '--' + mode]
    (RUN / (mode + '-build-command.json')).write_text(json.dumps(command, indent=2))
    with (RUN / (mode + '-build.log')).open('w') as log:
        result = subprocess.run(command, cwd=fixture, stdout=log,
                                stderr=subprocess.STDOUT)
    if result.returncode:
        raise RuntimeError(f'{mode} build failed ({result.returncode}); see build log')
    executable = fixture / 'dist' / label
    if mode == 'onedir':
        executable /= label
    return [str(executable)]


def trace_spans(trace_id):
    with receiver.LOCK:
        return [s for s in receiver.SPANS if s['trace_id'] == trace_id]


def verify_mode(fixture, mode, command, receiver_port):
    port = receiver.free_port()
    label = 'beacon-trace-' + mode
    env = base_environment(label, receiver_port, port)
    (RUN / (mode + '-run-command.json')).write_text(json.dumps(command, indent=2))
    session = requests.Session()
    session.trust_env = False
    checks = []
    with (RUN / (mode + '-run.log')).open('w') as log:
        process = subprocess.Popen(command, cwd=fixture, env=env, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f'{mode} exited before readiness: {process.returncode}')
                try:
                    response = session.get(f'http://127.0.0.1:{port}/health', timeout=.3)
                    if response.status_code == 200:
                        break
                except requests.RequestException:
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError(f'{mode} readiness timeout')
            for scenario, delay, upload_status, expected in [
                ('normal', 0, 200, 200), ('slow-device', .3, 200, 200),
                ('upload-error', 0, 503, 500),
            ]:
                with receiver.LOCK:
                    receiver.SCENARIO.update(delay=delay, upload_status=upload_status)
                trace_id, parent = uuid4().hex, uuid4().hex[:16]
                response = session.post(f'http://127.0.0.1:{port}/collect',
                    headers={'traceparent': f'00-{trace_id}-{parent}-01'}, timeout=10)
                assert response.status_code == expected, (scenario, response.status_code)
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    spans = trace_spans(trace_id)
                    if len(spans) >= 3:
                        break
                    time.sleep(.1)
                servers = [s for s in spans if s['kind'] == 2]
                clients = [s for s in spans if s['kind'] == 3]
                assert len(spans) == 3 and len(servers) == 1 and len(clients) == 2, spans
                assert all(s['service'] == label for s in spans), spans
                assert servers[0]['parent_span_id'] == parent
                assert all(s['parent_span_id'] == servers[0]['span_id'] for s in clients)
                device = next(s for s in clients if '/device' in str(s['attributes']))
                upload = next(s for s in clients if '/upload' in str(s['attributes']))
                if scenario == 'slow-device':
                    assert device['duration_ms'] >= 250, device
                if scenario == 'upload-error':
                    assert upload['status'] == 2 and servers[0]['status'] == 2
                    assert 'exception' in servers[0]['events']
                checks.append({'scenario': scenario, 'status': 'passed',
                               'http_status': response.status_code, 'spans': spans})
        finally:
            stop(process)
            session.close()
    assert process.returncode == 0, (mode, process.returncode)
    return {'mode': mode, 'status': 'passed', 'command': command, 'checks': checks,
            'process_exit_code': process.returncode}


def save_report(report):
    data = json.dumps(report, indent=2)
    (RUN / 'verification.json').write_text(data)
    (RESULTS / 'verification.json').write_text(data)


def main():
    RUN.mkdir(parents=True, exist_ok=True)
    fixture, hashes = write_fixture()
    server = receiver.ThreadingHTTPServer(('127.0.0.1', 0), receiver.Receiver)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    report = {
        'python': sys.version, 'platform': platform.platform(),
        'fixture': str(fixture), 'run_directory': str(RUN),
        'scope': 'POSIX Beacon tracing with a local OTLP receiver',
        'versions': {name: metadata.version(name) for name in [
            'beacon-otel', 'beacon-profiling', 'beacon-pyinstaller-hooks',
            'opentelemetry-sdk', 'opentelemetry-instrumentation', 'Flask', 'pyinstaller',
            'pyinstaller-hooks-contrib', 'setuptools',
        ]},
        'source_sha256': hashes,
        'required_environment': {
            'OTEL_PYTHON_DISTRO': 'beacon', 'OTEL_PYTHON_CONFIGURATOR': 'beacon',
            'OTEL_PROFILING_ENABLED': 'false', 'BEACON_SECURITY_ENABLED': 'false',
        },
        'commands': {},
        'results': [],
    }
    try:
        for mode in ['source', 'onedir', 'onefile']:
            print('START', mode, flush=True)
            if mode == 'source':
                command = [str(Path(sys.executable).parent / 'beacon'),
                           sys.executable, str(fixture / 'main.py')]
            else:
                command = build(fixture, mode)
            report['commands'][mode] = command
            report['results'].append(verify_mode(fixture, mode, command, server.server_port))
            assert all(sha256((fixture / n).read_bytes()).hexdigest() == digest
                       for n, digest in hashes.items())
            save_report(report)
            print('PASS', mode, flush=True)
        report['source_unchanged'] = True
    except BaseException as error:
        report['error'] = {'type': type(error).__name__, 'message': str(error)}
        raise
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        report['fixture_servers_stopped'] = not thread.is_alive()
        save_report(report)


if __name__ == '__main__':
    main()
