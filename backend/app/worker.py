"""Run as python -m app.worker from the backend directory."""
import logging
import signal
from threading import Event

from app.services.ingestion import run_one


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for logger in ("httpx", "httpcore", "LiteLLM", "urllib3", "botocore", "pinecone", "nemoguardrails"):
        logging.getLogger(logger).setLevel(logging.WARNING)
    stopping = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopping.set())
    logging.info("Polaris worker ready")
    while not stopping.is_set():
        try:
            if not run_one():
                stopping.wait(1)
        except Exception as exc:
            logging.error("Queue unavailable (%s)", type(exc).__name__)
            stopping.wait(5)


if __name__ == "__main__":
    main()
