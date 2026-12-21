"""Start the PDF worker with the same interpreter and an isolated import path."""
import sys
from pathlib import Path


def worker_command(method: str) -> list[str]:
    return [sys.executable, "-I", str(Path(__file__).resolve().with_name("worker.py")), method]
