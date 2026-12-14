"""Device collection example without telemetry dependencies or API calls."""

import os

import requests
from flask import Flask

app = Flask(__name__)


@app.get('/health')
def health():
    return {'status': 'ok'}


@app.post('/collect')
def collect():
    response = requests.get(
        os.environ['DEVICE_URL'],
        timeout=5,
    )
    response.raise_for_status()
    payload = response.json()
    uploaded = requests.post(
        os.environ['UPLOAD_URL'],
        json=payload,
        timeout=5,
    )
    uploaded.raise_for_status()
    return {'device': payload, 'uploaded': True}
