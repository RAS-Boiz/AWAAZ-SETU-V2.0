"""Sentence embeddings (paraphrase-multilingual-MiniLM-L12-v2, 384 dimensions, ONNX).

Loaded once per process in the background at startup (about 240 MB download the first time,
kept in EMBEDDING_CACHE_DIR). Until it is ready, `embed` returns None and callers fall back:
/understand uses keywords and the LLM, grouping does not merge tickets.
"""

import asyncio
import logging
import threading
from typing import Any

import numpy as np
from anyio import to_thread

from core_api.settings import settings

log = logging.getLogger(__name__)

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


class Embedder:
    def __init__(self) -> None:
        self._model: Any = None
        self._lock = threading.Lock()
        self._failed = False

    @property
    def ready(self) -> bool:
        return self._model is not None

    def load(self) -> bool:
        """Blocking load; safe to call from several threads."""
        if self._model is not None or not settings.embeddings_enabled:
            return self._model is not None
        with self._lock:
            if self._model is None and not self._failed:
                try:
                    from fastembed import TextEmbedding

                    self._model = TextEmbedding(MODEL, cache_dir=settings.embedding_cache_dir)
                    log.info("embedding model loaded: %s", MODEL)
                except Exception:
                    self._failed = True
                    log.exception("embedding model failed to load; continuing without it")
        return self._model is not None

    def embed_sync(self, texts: list[str]) -> list[np.ndarray]:
        vectors = list(self._model.embed(texts))
        return [v / (np.linalg.norm(v) or 1.0) for v in vectors]

    async def embed(self, text: str) -> np.ndarray | None:
        if not self.ready:
            return None
        [vector] = await to_thread.run_sync(self.embed_sync, [text])
        return vector

    async def embed_meaning(self, label: str, text: str) -> np.ndarray | None:
        """Vector used for grouping: "<category>. <text>", averaged over the original and a
        romanised copy so Devanagari and Roman-script reports of one problem land close."""
        if not self.ready:
            return None
        from core_api.text import normalize, romanize

        sentence = f"{label}. {text}"
        a, b = await to_thread.run_sync(self.embed_sync, [sentence, romanize(normalize(sentence))])
        v: np.ndarray = a + b
        return v / float(np.linalg.norm(v) or 1.0)

    async def load_in_background(self) -> None:
        await asyncio.to_thread(self.load)


embedder = Embedder()
