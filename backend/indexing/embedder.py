"""Turn chunk text into vectors.

The real embedder loads a sentence-transformers model from data/models/,
fully offline: it never contacts Hugging Face and never runs code shipped
with a model. The model is fetched once, as an install step, with
`python -m backend.indexing.download --repo <name>`. Tests use a fake embedder
with the same interface, so they never need the model.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

import numpy as np

from backend.config import MODELS_DIR, EmbeddingConfig

BATCH_SIZE = 32

# Files fetched by the download step and expected in the cache: weights in
# safetensors format plus config and tokenizer files; no ONNX, OpenVINO,
# TensorFlow or pickled PyTorch copies.
MODEL_FILES = ["*.json", "*.safetensors", "*.txt", "*.model"]
SKIP_FILES = ["onnx/*", "openvino/*"]


class Embedder(Protocol):
    model_name: str
    max_seq_length: int

    @property
    def dimension(self) -> int: ...

    def encode(self, texts: Sequence[str], show_progress: bool = False) -> np.ndarray:
        """float32 array of shape (len(texts), dimension), each row of length 1."""
        ...

    def count_tokens(self, texts: Sequence[str]) -> list[int]:
        """Token count of each text before truncation."""
        ...


class ModelNotDownloaded(RuntimeError):
    pass


class SentenceTransformerEmbedder:
    def __init__(self, settings: EmbeddingConfig, cache_dir: Path = MODELS_DIR) -> None:
        # Offline for everything below: no update checks, no telemetry.
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        from huggingface_hub import snapshot_download
        from sentence_transformers import SentenceTransformer

        try:
            local = snapshot_download(
                settings.model,
                revision=settings.revision,
                cache_dir=str(cache_dir),
                allow_patterns=MODEL_FILES,
                ignore_patterns=SKIP_FILES,
                local_files_only=True,
            )
        except Exception as exc:  # the hub raises several types for "not in cache"
            raise ModelNotDownloaded(
                f"Embedding model {settings.model} at revision {settings.revision[:12]} "
                f"is not in {cache_dir}. Download it once with "
                "`python -m backend.indexing.download --repo <name>`."
            ) from exc

        self.model_name = settings.model
        self.max_seq_length = settings.max_seq_length
        # float32: some models ship bfloat16 weights, which are less precise on CPU.
        self._model = SentenceTransformer(
            local,
            device="cpu",
            trust_remote_code=False,
            local_files_only=True,
            model_kwargs={"dtype": "float32"},
        )
        self._model.max_seq_length = settings.max_seq_length

    @property
    def dimension(self) -> int:
        return int(self._model.get_embedding_dimension())

    def encode(self, texts: Sequence[str], show_progress: bool = False) -> np.ndarray:
        vectors = self._model.encode(
            list(texts),
            batch_size=BATCH_SIZE,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=show_progress,
        )
        return np.asarray(vectors, dtype=np.float32)

    def count_tokens(self, texts: Sequence[str]) -> list[int]:
        tokenizer = self._model.tokenizer
        counts: list[int] = []
        for i in range(0, len(texts), 256):
            batch = tokenizer(list(texts[i : i + 256]), add_special_tokens=True, verbose=False)
            counts.extend(len(ids) for ids in batch["input_ids"])
        return counts
