"""Check direct profile uploads against the OTLP resource for the same run."""

LEGACY_TAGS = {
    'service.name': 'service',
    'deployment.environment.name': 'env',
    'service.version': 'version',
}
IDENTITY_KEYS = set(LEGACY_TAGS) | set(LEGACY_TAGS.values())


def verify_identity(expected, spans, uploads):
    """Require a consistent wire format and identity across every span and upload."""
    if not spans or not uploads:
        raise AssertionError('Both trace and profile evidence are required')
    if any(span['service_identity'] != expected for span in spans):
        raise AssertionError('OTLP resource differs from the configured application identity')

    # The multipart event's top-level version identifies the protocol only.
    formats = {
        'legacy': {LEGACY_TAGS[k]: v for k, v in expected.items()},
        'canonical': expected,
    }
    observed = set()
    for upload in uploads:
        identity = {}
        for item in upload['event']['tags_profiler'].split(','):
            key, _, value = item.partition(':')
            if key in IDENTITY_KEYS:
                if key in identity or not value:
                    raise AssertionError(f'Duplicate or empty profile identity tag {key}')
                identity[key] = value
        for name, fields in formats.items():
            if identity == fields:
                observed.add(name)
                break
        else:
            raise AssertionError('Profile tags differ from the OTLP service identity')
    if len(observed) != 1:
        raise AssertionError('Profile identity format changed between uploads')
    return observed.pop()
