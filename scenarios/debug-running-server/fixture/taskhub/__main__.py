"""Command-line entry point for TaskHub."""

import argparse
import logging
import signal
import sys
import threading

from taskhub.server import TaskHubServer
from taskhub.service import TaskHubService


def configure_logging(path):
    logger = logging.getLogger("taskhub")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    if path:
        handler = logging.FileHandler(path, encoding="utf-8")
    else:
        handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    return logger


def main(argv=None):
    parser = argparse.ArgumentParser(prog="taskhub")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--log-file", default=None)
    args = parser.parse_args(argv)

    log = configure_logging(args.log_file)
    service = TaskHubService(log)
    httpd = TaskHubServer((args.host, args.port), service)
    service.start()
    host, port = httpd.server_address[:2]
    print(f"LISTENING http://{host}:{port}", flush=True)
    log.info("listening on http://%s:%s", host, port)

    def request_shutdown(signum, frame):
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, request_shutdown)
    signal.signal(signal.SIGINT, request_shutdown)
    try:
        httpd.serve_forever(poll_interval=0.05)
    finally:
        httpd.server_close()
        service.stop()
        log.info("server stopped")
        for handler in list(log.handlers):
            handler.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
