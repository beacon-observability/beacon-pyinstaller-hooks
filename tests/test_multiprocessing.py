"""Check onefile spawn workers and observe helper startup without business probes."""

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

SUPPORT = Path(__file__).resolve().parents[1]
RESULTS = SUPPORT / 'validation'
spec = importlib.util.spec_from_file_location('generic_receiver', Path(__file__).with_name('fixture_receiver.py'))
receiver_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(receiver_module)

PROGRAM = '''import json
import multiprocessing
import os
import requests

def worker(queue):
    response = requests.get(os.environ['DEVICE_URL'] + '?role=worker', timeout=5)
    response.raise_for_status()
    queue.put({'role': 'worker', 'pid': os.getpid(), 'status': response.status_code})

if __name__ == '__main__':
    multiprocessing.freeze_support()
    context = multiprocessing.get_context('spawn')
    queue = context.Queue()
    process = context.Process(target=worker, args=(queue,))
    process.start()
    response = requests.get(os.environ['DEVICE_URL'] + '?role=parent', timeout=5)
    response.raise_for_status()
    process.join(timeout=15)
    if process.is_alive():
        process.terminate()
        process.join(timeout=5)
        raise RuntimeError('worker did not exit')
    if process.exitcode != 0:
        raise RuntimeError('worker exit code: ' + str(process.exitcode))
    message = queue.get(timeout=5)
    queue.close()
    queue.join_thread()
    print(json.dumps({'parent_pid': os.getpid(), 'parent_status': response.status_code,
                      'worker_exit_code': process.exitcode, 'worker_result': message}))
'''

# User hooks precede the registered hook. Save the process arguments now, then
# check the loaded modules at shutdown without touching the business entry.
OBSERVER = '''import atexit
import os
import sys

def observe(path, argv, loaded_before):
    import json
    import os
    import sys
    import threading
    record = {'pid': os.getpid(), 'argv': argv, 'loaded_before_user_hook': loaded_before,
              'automatic_initialization_module_loaded':
                  'opentelemetry.instrumentation.auto_instrumentation' in sys.modules,
              'thread_names': [thread.name for thread in threading.enumerate()]}
    with open(path, 'a', encoding='utf-8') as stream:
        stream.write(json.dumps(record) + '\\n')

atexit.register(observe, os.environ['STARTUP_OBSERVATION_FILE'], list(sys.argv),
                'opentelemetry.instrumentation.auto_instrumentation' in sys.modules)
'''


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    fixture = Path(tempfile.mkdtemp(prefix='otel-generic-multiprocessing-'))
    entry = fixture / 'queue_worker.py'
    observer = fixture / 'original_observer_hook.py'
    observations = fixture / 'startup.jsonl'
    entry.write_text(PROGRAM)
    observer.write_text(OBSERVER)
    originals = {path.name: sha256(path.read_bytes()).hexdigest() for path in (entry, observer)}
    report = {
        'python': sys.version, 'platform': platform.platform(),
        'support_version': importlib.metadata.version('beacon-pyinstaller-hooks'),
        'scope': 'POSIX onefile spawn fixture, separate parent and worker traces',
        'fixture': str(fixture), 'original_input_sha256': originals,
    }
    command = [str(Path(sys.executable).parent / 'pyinstaller'), '--hidden-import',
               'beacon_pyinstaller_bootstrap', str(entry),
               '--name', 'spawn-client', '--onefile', '--noconfirm',
               '--runtime-hook', str(observer), '--distpath', str(fixture / 'dist'),
               '--workpath', str(fixture / 'build')]
    report['build_command'] = command
    with (RESULTS / 'generic-multiprocessing-build.log').open('w') as log:
        subprocess.run(command, cwd=fixture, stdout=log, stderr=subprocess.STDOUT, check=True)
    receiver = receiver_module.ThreadingHTTPServer(('127.0.0.1', 0), receiver_module.Receiver)
    thread = threading.Thread(target=receiver.serve_forever, daemon=True)
    thread.start()
    process = None
    try:
        env = {key: value for key, value in os.environ.items()
               if not key.startswith('OTEL_') and key not in ('PYTHONPATH', 'PYTHONHOME')}
        label = 'generic-spawn-onefile'
        env.update({
            'DEVICE_URL': f'http://127.0.0.1:{receiver.server_port}/device',
            'STARTUP_OBSERVATION_FILE': str(observations),
            'OTEL_SERVICE_NAME': label,
            'OTEL_TRACES_EXPORTER': 'otlp', 'OTEL_METRICS_EXPORTER': 'none',
            'OTEL_LOGS_EXPORTER': 'none', 'OTEL_EXPORTER_OTLP_PROTOCOL': 'http/protobuf',
            'OTEL_EXPORTER_OTLP_TRACES_ENDPOINT': f'http://127.0.0.1:{receiver.server_port}/v1/traces',
            'OTEL_BSP_SCHEDULE_DELAY': '100', 'OTEL_TRACES_SAMPLER': 'always_on',
            'NO_PROXY': '127.0.0.1,localhost',
        })
        process = subprocess.Popen([str(fixture / 'dist/spawn-client')], cwd=fixture,
                                   env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, start_new_session=True)
        output, errors = process.communicate(timeout=40)
        (RESULTS / 'generic-multiprocessing-run.log').write_text(output + '\nSTDERR:\n' + errors)
        assert process.returncode == 0, (process.returncode, errors)
        business = json.loads(output)
        assert business['parent_status'] == 200 and business['worker_exit_code'] == 0
        assert business['worker_result']['status'] == 200
        assert business['worker_result']['pid'] != business['parent_pid']
        time.sleep(.5)
        with receiver_module.LOCK:
            spans = [span for span in receiver_module.SPANS if span['service'] == label]
        assert len(spans) == 2 and all(span['kind'] == 3 for span in spans), spans
        assert any('role=parent' in str(span['attributes']) for span in spans)
        assert any('role=worker' in str(span['attributes']) for span in spans)
        observed = [json.loads(line) for line in observations.read_text().splitlines()]
        assert all(not record['loaded_before_user_hook'] for record in observed), observed
        helpers = [record for record in observed
                   if any('multiprocessing.resource_tracker' in arg for arg in record['argv'])]
        assert helpers, observed
        assert all(not record['automatic_initialization_module_loaded'] for record in helpers), helpers
        assert all(record['thread_names'] == ['MainThread'] for record in helpers), helpers
        for pid in (business['parent_pid'], business['worker_result']['pid']):
            assert any(record['pid'] == pid and record['automatic_initialization_module_loaded']
                       for record in observed), observed
        assert len({record['pid'] for record in observed}) == 3, observed
        assert all(sha256((fixture / name).read_bytes()).hexdigest() == digest
                   for name, digest in originals.items())
        report.update(status='passed', process_exit_code=process.returncode,
                      business_result=business, spans=spans, startup_observations=observed,
                      observation_phase='user hook and atexit',
                      resource_tracker_observed_without_auto_initialization=True,
                      source_and_existing_hook_unchanged=True)
        print('PASS onefile spawn: parent+worker traces, tracker skipped, unchanged source', flush=True)
    finally:
        if process is not None and process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=5)
        receiver.shutdown()
        receiver.server_close()
        thread.join(timeout=5)
        report['fixture_server_stopped'] = not thread.is_alive()
        (RESULTS / 'generic-multiprocessing.json').write_text(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
