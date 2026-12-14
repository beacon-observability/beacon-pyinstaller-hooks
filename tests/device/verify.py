"""Exercise real HTTP calls and decode exported OTLP for each build mode."""

import gzip
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import signal
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from uuid import uuid4

import requests
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / 'results'
SPANS = []
LOCK = threading.Lock()
SCENARIO = {'delay': 0, 'upload_status': 200}


class Receiver(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, status, payload):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path != '/device':
            return self.respond(404, {})
        with LOCK:
            delay = SCENARIO['delay']
        time.sleep(delay)
        self.respond(200, {'device_id': 'press-01', 'count': 42})

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
        parsed = urlsplit(self.path)
        if parsed.path == '/v1/traces':
            if self.headers.get('Content-Encoding') == 'gzip':
                body = gzip.decompress(body)
            batch = ExportTraceServiceRequest.FromString(body)
            with LOCK:
                for resource in batch.resource_spans:
                    service = next(
                        (a.value.string_value for a in resource.resource.attributes
                         if a.key == 'service.name'), None,
                    )
                    for scope in resource.scope_spans:
                        for span in scope.spans:
                            attrs = {}
                            for attr in span.attributes:
                                field = attr.value.WhichOneof('value')
                                attrs[attr.key] = getattr(attr.value, field) if field else None
                            SPANS.append({
                                'service': service,
                                'scope': scope.scope.name,
                                'trace_id': span.trace_id.hex(),
                                'span_id': span.span_id.hex(),
                                'parent_span_id': span.parent_span_id.hex(),
                                'name': span.name,
                                'kind': span.kind,
                                'status': span.status.code,
                                'duration_ms': (span.end_time_unix_nano - span.start_time_unix_nano) / 1e6,
                                'attributes': attrs,
                                'events': [e.name for e in span.events],
                            })
            self.send_response(200)
            self.send_header('Content-Type', 'application/x-protobuf')
            self.end_headers()
            return
        if parsed.path == '/upload':
            with LOCK:
                status = SCENARIO['upload_status']
            return self.respond(status, {'accepted': status == 200})
        self.respond(404, {})


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def build(mode):
    command = [str(Path(sys.executable).parent / 'pyinstaller'), '--clean', '--noconfirm',
               '--' + mode, '--name', 'device-' + mode,
               '--hidden-import', 'beacon_pyinstaller_bootstrap', 'launcher.py']
    (RESULTS / ('build-' + mode + '-command.json')).write_text(json.dumps(command, indent=2))
    with (RESULTS / ('build-' + mode + '.log')).open('w') as log:
        subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=True)
    executable = ROOT / 'dist' / ('device-' + mode)
    if mode == 'onedir':
        executable /= 'device-' + mode
    return [str(executable)]


def verify_mode(mode, command, receiver_port):
    port = free_port()
    env = {k: v for k, v in os.environ.items()
           if not k.startswith('OTEL_') and k not in ('PYTHONPATH', 'PYTHONHOME')}
    env.update({
        'APP_PORT': str(port),
        'APP_LOG_LEVEL': 'DEBUG',
        'DEVICE_URL': f'http://127.0.0.1:{receiver_port}/device',
        'UPLOAD_URL': f'http://127.0.0.1:{receiver_port}/upload',
        'OTEL_SERVICE_NAME': 'device-' + mode,
        'OTEL_TRACES_EXPORTER': 'otlp',
        'OTEL_METRICS_EXPORTER': 'none',
        'OTEL_LOGS_EXPORTER': 'none',
        'OTEL_EXPORTER_OTLP_PROTOCOL': 'http/protobuf',
        'OTEL_EXPORTER_OTLP_TRACES_ENDPOINT': f'http://127.0.0.1:{receiver_port}/v1/traces',
        'OTEL_BSP_SCHEDULE_DELAY': '100',
        'OTEL_TRACES_SAMPLER': 'always_on',
        'OTEL_PROPAGATORS': 'tracecontext,baggage',
        'OTEL_PYTHON_FLASK_EXCLUDED_URLS': '/health',
        'NO_PROXY': '127.0.0.1,localhost',
    })
    session = requests.Session()
    session.trust_env = False
    checks = []
    with (RESULTS / (mode + '.log')).open('w') as log:
        process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f'{mode} exited early; see its log')
                try:
                    if session.get(f'http://127.0.0.1:{port}/health', timeout=.3).status_code == 200:
                        break
                except requests.RequestException:
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError(f'{mode} readiness timeout')
            for scenario, delay, upload_status, expected in [
                ('normal', 0, 200, 200),
                ('slow-device', 0.3, 200, 200),
                ('upload-error', 0, 503, 500),
            ]:
                with LOCK:
                    SCENARIO.update(delay=delay, upload_status=upload_status)
                trace_id, parent = uuid4().hex, uuid4().hex[:16]
                response = session.post(f'http://127.0.0.1:{port}/collect',
                    headers={'traceparent': f'00-{trace_id}-{parent}-01'}, timeout=10)
                assert response.status_code == expected, (mode, scenario, response.status_code)
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    with LOCK:
                        spans = [s for s in SPANS if s['trace_id'] == trace_id]
                    if len(spans) >= 3:
                        break
                    time.sleep(.1)
                server = [s for s in spans if s['kind'] == 2]
                clients = [s for s in spans if s['kind'] == 3]
                assert len(server) == 1 and len(clients) == 2, (mode, scenario, spans)
                assert len(spans) == 3, ('duplicate spans', spans)
                assert server[0]['parent_span_id'] == parent
                assert all(s['parent_span_id'] == server[0]['span_id'] for s in clients)
                assert all(s['service'] == 'device-' + mode for s in spans)
                device = next(s for s in clients if '/device' in str(s['attributes']))
                upload = next(s for s in clients if '/upload' in str(s['attributes']))
                if scenario == 'slow-device':
                    assert device['duration_ms'] >= 250, device
                if scenario == 'upload-error':
                    assert upload['status'] == 2 and server[0]['status'] == 2
                    assert 'exception' in server[0]['events']
                checks.append({'scenario': scenario, 'status': 'passed',
                               'http_status': response.status_code, 'spans': spans})
        finally:
            if process.poll() is None:
                # The onefile bootloader forwards signals to its child. Signalling
                # the entire group would interrupt the child twice during shutdown.
                process.send_signal(signal.SIGINT)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=5)
            session.close()
    assert process.returncode == 0, (mode, 'shutdown failed', process.returncode)
    return {'mode': mode, 'checks': checks, 'process_exit_code': process.returncode}


def main():
    RESULTS.mkdir(exist_ok=True)
    initial_hash = hashlib.sha256((ROOT / 'business.py').read_bytes()).hexdigest()
    modes = sys.argv[1:] or ['source', 'onedir', 'onefile']
    receiver = ThreadingHTTPServer(('127.0.0.1', 0), Receiver)
    thread = threading.Thread(target=receiver.serve_forever, daemon=True)
    thread.start()
    report = {'python': sys.version, 'platform': platform.platform(),
              'versions': {name: version(name) for name in ('pyinstaller', 'beacon-pyinstaller-hooks')},
              'business_sha256': initial_hash,
              'receiver': 'local OTLP/HTTP protobuf receiver; not DataKit', 'results': []}
    try:
        for mode in modes:
            print('START', mode, flush=True)
            command = ([str(Path(sys.executable).parent / 'opentelemetry-instrument'),
                        sys.executable, str(ROOT / 'launcher.py')] if mode == 'source' else build(mode))
            result = verify_mode(mode, command, receiver.server_port)
            report['results'].append(result)
            assert hashlib.sha256((ROOT / 'business.py').read_bytes()).hexdigest() == initial_hash
            (RESULTS / 'verification.json').write_text(json.dumps(report, indent=2))
            print('PASS', mode, flush=True)
    finally:
        receiver.shutdown()
        receiver.server_close()
        thread.join(timeout=5)
        report['fixture_servers_stopped'] = not thread.is_alive()
        (RESULTS / 'verification.json').write_text(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
