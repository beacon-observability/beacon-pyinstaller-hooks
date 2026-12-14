"""Plain application entry for the device-collection test fixture."""

import multiprocessing


def main():
    import logging
    import os

    logging.basicConfig(level=os.environ.get('APP_LOG_LEVEL', 'INFO'))

    from business import app
    from waitress import serve

    serve(app, host='127.0.0.1', port=int(os.environ['APP_PORT']))


if __name__ == '__main__':
    multiprocessing.freeze_support()
    main()
