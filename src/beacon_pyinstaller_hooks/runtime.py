"""Process-local automatic startup with no framework or service assumptions."""

import inspect
import logging
import os
import sys

_attempted_pid = None


def is_multiprocessing_helper(arguments):
    return (
        len(arguments) >= 3
        and arguments[-2] == '-c'
        and arguments[-1].startswith((
            'from multiprocessing.resource_tracker import main',
            'from multiprocessing.forkserver import main',
        ))
    )


def initialize_once():
    global _attempted_pid
    pid = os.getpid()
    if _attempted_pid == pid:
        return
    _attempted_pid = pid
    if os.environ.get('OTEL_SDK_DISABLED', '').strip().lower() in ('true', '1'):
        return
    if is_multiprocessing_helper(sys.argv):
        return
    try:
        from opentelemetry.instrumentation.auto_instrumentation import initialize

        if 'swallow_exceptions' in inspect.signature(initialize).parameters:
            initialize(swallow_exceptions=False)
        else:
            initialize()
    except Exception:
        # Respect existing logging, including windowed apps. Never create files
        # or force a global handler when a probe fails.
        try:
            logging.getLogger(__name__).warning(
                'OTel initialization failed; continuing application startup',
                exc_info=True,
            )
        except Exception:
            # User-provided logging handlers must not turn a probe failure into
            # an application failure either.
            pass
