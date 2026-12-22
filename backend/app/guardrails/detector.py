"""CPU-only input screening. Run this module once at setup to fetch the pinned weights."""
import hashlib
import threading
from concurrent.futures import Future
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

DIRECTORY = Path(__file__).resolve().parents[2] / ".model-cache" / "prompt-guard"
REVISION = "e06f9626dc214338093993e1ac7a6bc687b1a555"
FILES = {
    "tokenizer.json": "d7b0f29200689f4cfd05500ca27aefde6b640efed487b8d9f8f7005beeac61b1",
    "onnx/model_quantized.onnx": "5e4511b71f5010358ea714c3dd829187f3c11f3dbbf7f59bf5746b74ed804ef7",
}
# Bound memory on concurrent requests, including the first load in each process.
_lock = threading.Lock()
_pending_lock = threading.Lock()
_pending: dict[str, Future[bool]] = {}


def verify(path: Path, expected: str):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"Invalid prompt guard file {path.name}")


def prepare():
    import httpx
    from app.core.config import settings

    DIRECTORY.mkdir(parents=True, exist_ok=True)
    base = settings.prompt_guard_base_url.rstrip("/")
    for name, digest in FILES.items():
        target = DIRECTORY / Path(name).name
        if target.is_file():
            verify(target, digest)
            continue
        if not base.startswith("https://"):
            raise ValueError("Set PROMPT_GUARD_BASE_URL to an HTTPS model source.")
        with TemporaryDirectory(dir=DIRECTORY) as temp:
            incoming = Path(temp) / target.name
            with httpx.stream("GET", f"{base}/{REVISION}/{name}", follow_redirects=True, timeout=90) as response:
                response.raise_for_status()
                with incoming.open("wb") as stream:
                    for chunk in response.iter_bytes(1024 * 1024):
                        stream.write(chunk)
            verify(incoming, digest)
            incoming.replace(target)


@lru_cache(maxsize=1)
def _load():
    for name, digest in FILES.items():
        verify(DIRECTORY / Path(name).name, digest)
    tokenizer = Tokenizer.from_file(str(DIRECTORY / "tokenizer.json"))
    tokenizer.no_padding()
    tokenizer.enable_truncation(max_length=512, stride=96)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    model = ort.InferenceSession(str(DIRECTORY / "model_quantized.onnx"), sess_options=options,
                                 providers=["CPUExecutionProvider"])
    return tokenizer, model


def ready():
    with _lock:
        _load()


def is_injection(text: str) -> bool:
    """Share an identical in-flight classification. Never cache completed decisions."""
    task = Future()
    with _pending_lock:
        current = _pending.setdefault(text, task)
    if current is not task:
        return current.result()

    try:
        result = _classify(text)
    except BaseException as exc:
        task.set_exception(exc)
        raise
    else:
        task.set_result(result)
        return result
    finally:
        with _pending_lock:
            del _pending[text]


def _classify(text: str) -> bool:
    with _lock:
        tokenizer, model = _load()
        tokens = tokenizer.encode(text)
        for part in [tokens, *tokens.overflowing]:
            inputs = {"input_ids": np.array([part.ids], dtype=np.int64),
                      "attention_mask": np.array([part.attention_mask], dtype=np.int64)}
            logits = model.run(["logits"], inputs)[0]
            if logits.shape != (1, 2) or not np.isfinite(logits).all():
                raise ValueError("Invalid prompt guard result")
            # Class 0 is safe. Block a tie as well as a higher injection score.
            if logits[0, 1] >= logits[0, 0]:
                return True
    return False


if __name__ == "__main__":
    prepare()
    print("Verified local prompt guard files.")
