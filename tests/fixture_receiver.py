"""Self-contained HTTP fixtures and OTLP Protobuf receiver for integration checks."""

import gzip
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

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
                    identity = {
                        attr.key: attr.value.string_value
                        for attr in resource.resource.attributes
                        if attr.key in ('service.name', 'deployment.environment.name', 'service.version')
                    }
                    for scope in resource.scope_spans:
                        for span in scope.spans:
                            attrs = {}
                            for attr in span.attributes:
                                field = attr.value.WhichOneof('value')
                                attrs[attr.key] = getattr(attr.value, field) if field else None
                            SPANS.append({
                                'service': identity.get('service.name'),
                                'service_identity': identity,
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
