"""Compare native and instrumented PyInstaller outputs against a local TLS device.

Run with the build environment's Python and OpenSSL on PATH:
    python tests/test_native_compatibility.py --report /tmp/compatibility.json
"""

import argparse
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import entry_points, version
import json
import os
from pathlib import Path
import platform
import ssl
import subprocess
import sys
import tempfile
import threading

from opentelemetry.trace import get_current_span
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator


ENTRY = '''import importlib
import json
import os
from pathlib import Path
import requests
from flask import Flask

app = Flask(__name__)

@app.get('/collect')
def collect():
    state = {
        'model': importlib.import_module(os.environ['MODEL_PLUGIN']).MODEL,
        'config': Path(__file__).with_name('device.spec').read_text(),
        'hooks': os.environ['HOOK_ORDER'],
    }
    try:
        result = requests.get(os.environ['DEVICE_URL'], timeout=5)
    except requests.exceptions.SSLError:
        return dict(state, error='TLS validation failed'), 502
    result.raise_for_status()
    return dict(state, reading=result.json()['reading']), 200

if __name__ == '__main__':
    response = app.test_client().get('/collect')
    print(json.dumps({'status': response.status_code, 'body': response.get_json()}))
'''

# Requests caches the default CA bundle on import. Running instrumentation before
# this customer hook used to silently replace the device CA with the public CA set.
STARTUP = '''import certifi
import os
import sys

os.environ['HOOK_ORDER'] = os.environ.get('HOOK_ORDER', '') + 'A'
if os.environ['TRUST_DEVICE'] == 'yes':
    certifi.where = lambda: os.path.join(sys._MEIPASS, 'device-ca.pem')
'''

INPUTS = {
    'main.py': ENTRY,
    'device/__init__.py': '',
    'device/spec.py': 'MODEL = "A17"\n',
    'device.spec': 'press-01',
    'startup.py': STARTUP,
    'second.py': "import os\nos.environ['HOOK_ORDER'] += 'B'\n",
}

TLS_CONFIG = '''[req]
distinguished_name = dn
x509_extensions = v3
prompt = no
[dn]
CN = localhost
[v3]
basicConstraints = critical,CA:TRUE
keyUsage = critical,digitalSignature,keyEncipherment,keyCertSign
subjectAltName = IP:127.0.0.1
'''


class Device(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.observed.append((self.path, self.headers.get_all('traceparent', [])))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"reading":73}')


@contextmanager
def serve(handler, context=None):
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
        if context:
            server.socket = context.wrap_socket(server.socket, server_side=True)
        server.observed = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def build(root, mode, env, *, instrumented):
    suffix = '.exe' if os.name == 'nt' else ''
    out = root / mode / ('instrumented' if instrumented else 'native')
    cmd = [str(Path(sys.executable).parent / ('pyinstaller' + suffix))]
    if mode == 'spec':
        # Both builds use native PyInstaller and identical relative input paths.
        source = root / 'onedir' / 'native' / 'collector.spec'
        original = source.read_bytes()
        contents = original
        if instrumented:
            marker = b'hiddenimports=['
            assert original.count(marker) == 1
            contents = original.replace(marker, marker + b"'beacon_pyinstaller_bootstrap', ")
        out.mkdir(parents=True)
        spec = out / 'collector.spec'
        spec.write_bytes(contents)
        cmd.append(str(spec))
    else:
        if instrumented:
            cmd += ['--hidden-import', 'beacon_pyinstaller_bootstrap']
        cmd += [
            '--' + mode, '--name', 'collector',
            '--hidden-import', 'device.spec', '--runtime-hook', str(root / 'startup.py'),
            '--runtime-hook', str(root / 'second.py'), '--add-data', f'{root / "device-ca.pem"}:.',
            '--add-data', f'{root / "device.spec"}:.', '--specpath', str(out), 'main.py',
        ]
    cmd += ['--log-level', 'WARN', '--workpath', str(out / 'build'), '--distpath', str(out / 'dist')]
    subprocess.run(cmd, check=True, cwd=root, env=env, timeout=240)
    if mode == 'spec':
        assert source.read_bytes() == original and spec.read_bytes() == contents
    path = out / 'dist' if mode == 'onefile' else out / 'dist' / 'collector'
    return path / ('collector' + suffix)


def run_case(binary, variant, trust, device, receiver, sink, base_env):
    env = dict(base_env, MODEL_PLUGIN='device.spec', TRUST_DEVICE='yes' if trust else 'no',
               DEVICE_URL=f'https://127.0.0.1:{device.server_port}/device',
               NO_PROXY='127.0.0.1', no_proxy='127.0.0.1', OTEL_SERVICE_NAME='collector',
               OTEL_TRACES_EXPORTER='otlp', OTEL_METRICS_EXPORTER='none', OTEL_LOGS_EXPORTER='none',
               OTEL_EXPORTER_OTLP_PROTOCOL='http/protobuf', OTEL_TRACES_SAMPLER='always_on',
               OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=f'http://127.0.0.1:{receiver.server_port}/v1/traces',
               OTEL_SDK_DISABLED='true' if variant == 'disabled' else 'false')
    device.observed.clear()
    with sink.LOCK:
        sink.SPANS.clear()
    proc = subprocess.run([str(binary)], cwd=binary.parent, env=env, text=True,
                          capture_output=True, timeout=45)
    assert proc.returncode == 0, (binary, proc.returncode, proc.stderr)
    result = json.loads(proc.stdout)
    with sink.LOCK:
        spans = list(sink.SPANS)
    state = {'model': 'A17', 'config': 'press-01', 'hooks': 'AB'}
    expected = {'status': 200, 'body': dict(state, reading=73)} if trust else {
        'status': 502, 'body': dict(state, error='TLS validation failed')}
    assert result == expected, (variant, result, expected, proc.stderr)
    if variant == 'enabled':
        assert len(spans) == 2, (spans, proc.stderr)
        server, client = sorted(spans, key=lambda s: s['kind'])
        assert (server['kind'], client['kind']) == (2, 3), spans
        assert server['trace_id'] == client['trace_id'], spans
        assert server['span_id'] == client['parent_span_id'], spans
        if trust:
            # Modern SDKs can also set the random-trace-id bit (e.g. flags 03).
            [(path, [header])] = device.observed
            assert path == '/device', device.observed
            context = TraceContextTextMapPropagator().extract({'traceparent': header})
            span = get_current_span(context).get_span_context()
            assert span.is_valid and span.trace_flags.sampled, header
            assert span.trace_id == int(client['trace_id'], 16), header
            assert span.span_id == int(client['span_id'], 16), header
        else:
            assert client['status'] == 2 and server['status'] == 2, spans
    else:
        assert not spans, spans
    if not trust or variant != 'enabled':
        assert device.observed == ([('/device', [])] if trust else []), device.observed
    return {'variant': variant, 'trusted': trust, 'business': result, 'exit_code': proc.returncode,
            'device_requests': list(device.observed), 'spans': [
                {key: s[key] for key in ('kind', 'name', 'trace_id', 'span_id', 'parent_span_id', 'status')}
                for s in spans]}


def compare(root, report):
    import fixture_receiver as sink

    for name, content in INPUTS.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(content, encoding='utf-8')
    (root / 'tls.conf').write_text(TLS_CONFIG, encoding='utf-8')
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                    '-config', 'tls.conf', '-keyout', 'key.pem', '-out', 'device-ca.pem'],
                   cwd=root, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=30)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(root / 'device-ca.pem', root / 'key.pem')
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('OTEL_', 'BEACON_'))
           and k.upper() not in {'PYTHONHOME', 'PYTHONPATH', 'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE',
                                 'SSL_CERT_FILE', 'SSL_CERT_DIR', 'HOOK_ORDER'}}
    env['PYINSTALLER_CONFIG_DIR'] = str(root / 'cache')
    if entry_points(group='opentelemetry_distro', name='beacon'):
        env.update(OTEL_PYTHON_DISTRO='beacon', OTEL_PYTHON_CONFIGURATOR='beacon',
                   BEACON_SECURITY_ENABLED='false', OTEL_PROFILING_ENABLED='false')
    report['distribution'] = env.get('OTEL_PYTHON_DISTRO', 'opentelemetry')
    for mode in ('onedir', 'onefile', 'spec'):
        print('Building native and instrumented', mode, flush=True)
        native = build(root, mode, env, instrumented=False)
        instrumented = build(root, mode, env, instrumented=True)
        with serve(Device, tls) as device, serve(sink.Receiver) as receiver:
            for trust in (True, False):
                baseline = None
                for variant, binary in [('native', native), ('enabled', instrumented), ('disabled', instrumented)]:
                    row = run_case(binary, variant, trust, device, receiver, sink, env)
                    if variant == 'native':
                        baseline = row['business']
                    assert row['business'] == baseline, row
                    report['results'].append(dict(mode=mode, **row))
                    print('PASS', mode, variant, 'trusted' if trust else 'untrusted', flush=True)
        for name, content in INPUTS.items():
            assert (root / name).read_text(encoding='utf-8') == content, name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit('Run without -O so compatibility assertions are enabled.')
    report = {
        'platform': platform.platform(), 'python': platform.python_version(),
        'versions': {name: version(name) for name in
                     ('pyinstaller', 'beacon-pyinstaller-hooks', 'Flask', 'requests', 'opentelemetry-sdk')},
        'fixture_sha256': {name: sha256(src.encode()).hexdigest() for name, src in INPUTS.items()},
        'results': [],
    }
    with tempfile.TemporaryDirectory(prefix='pyi-compat-') as path:
        compare(Path(path).resolve(), report)
    report['status'] = 'passed'
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(f"PASS {len(report['results'])} comparisons, unchanged inputs, local servers stopped")


if __name__ == '__main__':
    main()
