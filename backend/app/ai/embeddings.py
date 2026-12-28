"""Text similarity with a small local model (all-MiniLM-L6-v2, Apache 2.0).

It runs inside the API process, so no profile or job text is sent anywhere. If the model cannot be
downloaded, matching goes on without it.
"""

import hashlib
import logging
import os
import shutil
import tarfile
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np

from app.core.config import get_settings

log = logging.getLogger(__name__)
DIMENSIONS = 384
MAX_TOKENS = 192
MODEL_URL = "https://chroma-onnx-models.s3.amazonaws.com/all-MiniLM-L6-v2/onnx.tar.gz"
MODEL_SHA256 = "913d7300ceae3b2dbc2c50d1de4baacab4be7b9380491c27fab7418616a16ec3"
RETRY_AFTER = 600  # seconds

_lock = threading.Lock()
_loaded: tuple[Any, Any] | None = None
_failed_at: float | None = None


def _download(target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        archive = Path(tmp) / "model.tar.gz"
        digest = hashlib.sha256()
        with (
            httpx.stream("GET", MODEL_URL, timeout=60) as response,
            archive.open("wb") as out,
        ):
            response.raise_for_status()
            for chunk in response.iter_bytes():
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != MODEL_SHA256:
            raise ValueError("The embedding model does not match its checksum")
        with tarfile.open(archive) as tar:
            tar.extractall(tmp, filter="data")
        try:
            (Path(tmp) / "onnx").rename(target)
        except OSError:
            if not (target / "model.onnx").exists():  # another process finished first
                raise


def ensure_model() -> Path:
    path = Path(get_settings().embedding_model_path) / "all-MiniLM-L6-v2"
    if not (path / "model.onnx").exists():
        shutil.rmtree(path, ignore_errors=True)
        _download(path)
    return path


def _load() -> tuple[Any, Any] | None:
    global _loaded, _failed_at
    if not get_settings().embeddings_enabled:
        return None
    with _lock:
        if _loaded:
            return _loaded
        if _failed_at and time.monotonic() - _failed_at < RETRY_AFTER:
            return None
        try:
            # By default the library reports its usage to Microsoft. Read when it is imported.
            os.environ["ORT_DISABLE_TELEMETRY"] = "1"
            import onnxruntime
            from tokenizers import Tokenizer

            onnxruntime.disable_telemetry_events()
            path = ensure_model()
            tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
            tokenizer.enable_truncation(MAX_TOKENS)
            tokenizer.enable_padding()
            session = onnxruntime.InferenceSession(
                str(path / "model.onnx"), providers=["CPUExecutionProvider"]
            )
            _loaded = tokenizer, session
        except Exception:
            log.exception("The embedding model is not available; matching continues without it")
            _failed_at = time.monotonic()
        return _loaded


def embed(texts: list[str]) -> np.ndarray | None:
    """Unit vectors, one row per text, or None when the model is not available."""
    if not texts or (loaded := _load()) is None:
        return None
    tokenizer, session = loaded
    rows = []
    for start in range(0, len(texts), 32):
        batch = tokenizer.encode_batch([t or " " for t in texts[start : start + 32]])
        ids = np.array([b.ids for b in batch], dtype=np.int64)
        mask = np.array([b.attention_mask for b in batch], dtype=np.int64)
        hidden = session.run(
            None,
            {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)},
        )[0]
        mean = (hidden * mask[..., None]).sum(axis=1) / mask.sum(axis=1, keepdims=True)
        rows.append(mean / np.linalg.norm(mean, axis=1, keepdims=True))
    return np.concatenate(rows).astype(np.float32)
