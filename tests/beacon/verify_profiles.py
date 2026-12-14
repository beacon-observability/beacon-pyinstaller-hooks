"""Receive real pprof uploads and match samples to exported request spans."""

import argparse
from collections import Counter
from email import policy
from email.parser import BytesParser
import gzip
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import threading
import time
from uuid import uuid4

import requests
from opentelemetry.sdk.extension.profiling.export import pprof_pb2

from profile_identity import verify_identity

ROOT = Path(__file__).resolve().parents[2]
VERSION_DIR = ROOT / 'validation' / 'beacon' / ('pyinstaller-' + importlib.metadata.version('pyinstaller'))
RESULTS = VERSION_DIR / 'profiles'
RECEIVER_PATH = ROOT / 'tests' / 'fixture_receiver.py'
spec = importlib.util.spec_from_file_location('profile_trace_receiver', RECEIVER_PATH)
fixture_receiver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture_receiver)
UPLOADS = []
RECEIVE_ERRORS = []
CURRENT_MODE = 'source'
LOCK_PROFILE_ENABLED = False


class Receiver(fixture_receiver.Receiver):
    def do_POST(self):
        if self.path != '/profiling/v1/input':
            return super().do_POST()
        body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
        try:
            message = BytesParser(policy=policy.default).parsebytes(
                ('Content-Type: ' + self.headers['Content-Type'] + '\r\nMIME-Version: 1.0\r\n\r\n').encode() + body
            )
            parts = {part.get_param('name', header='Content-Disposition'): part.get_payload(decode=True)
                     for part in message.iter_parts()}
            event = json.loads(parts['event'])
            payload = parts['auto']
            profile = pprof_pb2.Profile.FromString(gzip.decompress(payload))
            strings = profile.string_table
            types = [(strings[item.type], strings[item.unit]) for item in profile.sample_type]
            samples = []
            for sample in profile.sample:
                labels = {strings[label.key]: strings[label.str] if label.str else str(label.num)
                          for label in sample.label}
                values = {types[index][0]: value for index, value in enumerate(sample.value) if value}
                samples.append({'labels': labels, 'values': values, 'location_count': len(sample.location_id)})
            with fixture_receiver.LOCK:
                number = len(UPLOADS)
                filename = f'{CURRENT_MODE}-{number:03d}.pprof'
                (RESULTS / filename).write_bytes(payload)
                UPLOADS.append({'mode': CURRENT_MODE, 'event': event, 'types': types,
                                'samples': samples, 'payload': filename,
                                'function_count': len(profile.function)})
            self.respond(200, {})
        except Exception as exc:
            with fixture_receiver.LOCK:
                RECEIVE_ERRORS.append(repr(exc))
            self.respond(500, {'error': repr(exc)})


def base_environment(identity, app_port, receiver_port):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(('OTEL_', 'BEACON_')) and key not in ('PYTHONPATH', 'PYTHONHOME')}
    env.update({
        'APP_PORT': str(app_port),
        'DEVICE_URL': f'http://127.0.0.1:{receiver_port}/device',
        'UPLOAD_URL': f'http://127.0.0.1:{receiver_port}/upload',
        'OTEL_SERVICE_NAME': identity['service.name'],
        'OTEL_RESOURCE_ATTRIBUTES': ','.join(
            f'{key}={value}' for key, value in identity.items() if key != 'service.name'
        ),
        'OTEL_PYTHON_DISTRO': 'beacon',
        'OTEL_PYTHON_CONFIGURATOR': 'beacon',
        'BEACON_SECURITY_ENABLED': 'false',
        'OTEL_TRACES_EXPORTER': 'otlp',
        'OTEL_METRICS_EXPORTER': 'none',
        'OTEL_LOGS_EXPORTER': 'none',
        'OTEL_EXPORTER_OTLP_PROTOCOL': 'http/protobuf',
        'OTEL_EXPORTER_OTLP_TRACES_ENDPOINT': f'http://127.0.0.1:{receiver_port}/v1/traces',
        'OTEL_TRACES_SAMPLER': 'always_on',
        'OTEL_PROPAGATORS': 'tracecontext,baggage',
        'OTEL_BSP_SCHEDULE_DELAY': '100',
        'OTEL_PYTHON_FLASK_EXCLUDED_URLS': '/health',
        'OTEL_PROFILING_ENABLED': 'true',
        'OTEL_PROFILING_EXPORTER': 'http',
        'OTEL_PROFILING_PPROF_UPLOAD_URL': f'http://127.0.0.1:{receiver_port}/profiling/v1/input',
        'OTEL_PROFILING_SAMPLE_INTERVAL': '0.02',
        'OTEL_PROFILING_EXPORT_INTERVAL': '1',
        'OTEL_PROFILING_INCLUDE_TRACE_CONTEXT': 'true',
        'OTEL_PROFILING_MAX_FRAMES': '32',
        'OTEL_PROFILING_MEMORY_ENABLED': 'true',
        'OTEL_PROFILING_MEMORY_INTERVAL': '1',
        'OTEL_PROFILING_MEMORY_TOP_STATS': '30',
        'OTEL_PROFILING_LOCK_ENABLED': str(LOCK_PROFILE_ENABLED).lower(),
        'OTEL_PROFILING_LOCK_SAMPLING_INTERVAL': '1',
        'OTEL_PROFILING_EXCEPTION_ENABLED': 'false',
        'NO_PROXY': '127.0.0.1,localhost',
    })
    return env


def run_mode(mode, command, fixture, receiver_port):
    global CURRENT_MODE
    CURRENT_MODE = mode
    app_port = fixture_receiver.free_port()
    service_identity = {
        'service.name': 'beacon-profile-' + mode,
        'deployment.environment.name': 'test',
        'service.version': '2.3.4',
    }
    env = base_environment(service_identity, app_port, receiver_port)
    expected = {}
    session = requests.Session()
    session.trust_env = False
    with fixture_receiver.LOCK:
        fixture_receiver.SCENARIO.update(delay=0.4, upload_status=200)
    with (RESULTS / (mode + '.log')).open('w') as log:
        process = subprocess.Popen(command, cwd=fixture, env=env, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f'{mode} exited during startup; see {mode}.log')
                try:
                    if session.get(f'http://127.0.0.1:{app_port}/health', timeout=.5).status_code == 200:
                        break
                except requests.RequestException:
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError(f'{mode} did not become ready')
            for _ in range(4):
                identity, parent = uuid4().hex, uuid4().hex[:16]
                response = session.post(f'http://127.0.0.1:{app_port}/collect',
                    headers={'traceparent': f'00-{identity}-{parent}-01'}, timeout=15)
                assert response.status_code == 200, (mode, response.status_code)
                expected[identity] = parent
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                with fixture_receiver.LOCK:
                    uploads = [u for u in UPLOADS if u['mode'] == mode]
                values = Counter()
                for upload in uploads:
                    for sample in upload['samples']:
                        values.update(sample['values'])
                if values['wall-time'] > 0 and values['heap-space'] > 0:
                    break
                time.sleep(.2)
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=5)
            session.close()
    assert process.returncode == 0, (mode, 'shutdown failed', process.returncode)
    with fixture_receiver.LOCK:
        spans = [s for s in fixture_receiver.SPANS if s['trace_id'] in expected]
        uploads = [u for u in UPLOADS if u['mode'] == mode]
    for trace_id, parent in expected.items():
        current = [span for span in spans if span['trace_id'] == trace_id]
        assert sorted(span['kind'] for span in current) == [2, 3, 3], (mode, trace_id, current)
        server = next(span for span in current if span['kind'] == 2)
        assert server['parent_span_id'] == parent
        assert all(span['parent_span_id'] == server['span_id'] for span in current if span['kind'] == 3)
    assert uploads and not RECEIVE_ERRORS, (mode, RECEIVE_ERRORS)
    profile_tag_format = verify_identity(service_identity, spans, uploads)
    values = Counter()
    correlated = []
    heap_samples = []
    observed_pairs = {(span['trace_id'], span['span_id']) for span in spans}
    servers = {span['trace_id']: span for span in spans if span['kind'] == 2}
    for upload in uploads:
        for sample in upload['samples']:
            values.update(sample['values'])
            labels = sample['labels']
            if sample['values'].get('heap-space', 0) > 0:
                heap_samples.append(sample)
            pair = labels.get('trace id'), labels.get('span id')
            if pair in observed_pairs:
                server = servers[pair[0]]
                assert int(labels['local root span id']) == int(server['span_id'], 16)
                assert labels['trace endpoint'] == server['name']
                correlated.append(sample)
    assert values['wall-time'] > 0 and values['heap-space'] > 0, (mode, values)
    if LOCK_PROFILE_ENABLED:
        assert values['lock-acquire'] > 0 or values['lock-release'] > 0, (mode, values)
    wall_samples = [sample for sample in correlated if sample['values'].get('wall-time', 0) > 0]
    assert wall_samples and all(sample['location_count'] > 0 for sample in wall_samples), mode
    matched_traces = {sample['labels']['trace id'] for sample in wall_samples}
    assert all('trace id' not in sample['labels'] for sample in heap_samples)
    return {
        'mode': mode, 'status': 'passed', 'process_exit_code': process.returncode,
        'service_identity': service_identity, 'profile_tag_format': profile_tag_format,
        'trace_count': len(expected), 'span_count': len(spans), 'profile_upload_count': len(uploads),
        'positive_profile_values': dict(values),
        'correlated_sample_count': len(correlated),
        'correlated_wall_samples': len(wall_samples), 'correlated_trace_count': len(matched_traces),
        'heap_sample_count': len(heap_samples), 'heap_trace_association': False,
        'correlated_examples': correlated[:5], 'traces': spans,
        'profile_events': [{'event': u['event'], 'payload': u['payload'],
                            'sample_count': len(u['samples']), 'function_count': u['function_count']}
                           for u in uploads],
    }


def main():
    global LOCK_PROFILE_ENABLED
    parser = argparse.ArgumentParser()
    parser.add_argument('--trace-report', type=Path, default=VERSION_DIR / 'trace/verification.json')
    parser.add_argument('--modes', nargs='+', default=['source', 'onedir', 'onefile'])
    parser.add_argument('--locks', action='store_true', help='Also enable optional lock profiling')
    args = parser.parse_args()
    LOCK_PROFILE_ENABLED = args.locks
    trace_report = json.loads(args.trace_report.read_text())
    for name in ('pyinstaller', 'beacon-pyinstaller-hooks', 'beacon-otel', 'beacon-profiling'):
        if trace_report['versions'][name] != importlib.metadata.version(name):
            raise SystemExit(f'{name} differs from trace build. Run verify_trace.py in this environment first.')
    fixture = Path(trace_report['fixture'])
    originals = {name: hashlib.sha256((fixture / name).read_bytes()).hexdigest()
                 for name in ('business.py', 'main.py')}
    assert originals == trace_report['source_sha256']
    RESULTS.mkdir(parents=True, exist_ok=True)
    receiver = fixture_receiver.ThreadingHTTPServer(('127.0.0.1', 0), Receiver)
    thread = threading.Thread(target=receiver.serve_forever, daemon=True)
    thread.start()
    report = {
        'python': sys.version, 'platform': platform.platform(), 'fixture': str(fixture),
        'versions': {name: importlib.metadata.version(name) for name in
                     ['beacon-otel', 'beacon-profiling', 'beacon-pyinstaller-hooks', 'Flask', 'pyinstaller']},
        'commands': trace_report['commands'],
        'original_sha256': originals,
        'scope': 'POSIX local multipart pprof and OTLP receiver',
        'features': {'stack': True, 'heap': True, 'locks': LOCK_PROFILE_ENABLED},
        'results': [],
    }
    try:
        for mode in args.modes:
            print('START profile', mode, flush=True)
            result = run_mode(mode, trace_report['commands'][mode], fixture, receiver.server_port)
            report['results'].append(result)
            assert all(hashlib.sha256((fixture / name).read_bytes()).hexdigest() == digest
                       for name, digest in originals.items())
            (RESULTS / 'verification.json').write_text(json.dumps(report, indent=2))
            print('PASS profile', mode, flush=True)
    finally:
        receiver.shutdown()
        receiver.server_close()
        thread.join(5)
        report['fixture_receiver_stopped'] = not thread.is_alive()
        report['receiver_errors'] = RECEIVE_ERRORS
        (RESULTS / 'verification.json').write_text(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
