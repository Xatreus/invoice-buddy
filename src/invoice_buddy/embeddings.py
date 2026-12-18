"""CPU-only MiniLM. Model files are pinned, checked and kept outside invoice storage."""

import hashlib
import os
import tempfile
import urllib.request
from functools import lru_cache
from pathlib import Path
from threading import Lock

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

ort.disable_telemetry_events()

REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
BASE = (
    f"https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/{REVISION}"
)
FILES = {
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
    "onnx/model.onnx": "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
}
_lock = Lock()


def _verify(path, checksum):
    with path.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != checksum:
            raise RuntimeError("Embedding model checksum mismatch.")


@lru_cache
def _asset(name: str) -> Path:
    directory = Path(os.getenv("EMBEDDING_DIR", ".cache/minilm"))
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / Path(name).name
    with _lock:
        if dest.exists():
            _verify(dest, FILES[name])
        else:
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as file:
                tmp = Path(file.name)
            try:
                with (
                    urllib.request.urlopen(f"{BASE}/{name}", timeout=90) as response,
                    tmp.open("wb") as file,
                ):
                    while block := response.read(1024 * 1024):
                        file.write(block)
                _verify(tmp, FILES[name])
                tmp.replace(dest)
            finally:
                tmp.unlink(missing_ok=True)
    return dest


@lru_cache
def tokenizer():
    result = Tokenizer.from_file(str(_asset("tokenizer.json")))
    result.no_truncation()
    result.no_padding()
    return result


@lru_cache
def get_embedding_model():
    config = ort.SessionOptions()
    config.intra_op_num_threads = 2
    return ort.InferenceSession(
        str(_asset("onnx/model.onnx")), config, providers=["CPUExecutionProvider"]
    )


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    model = get_embedding_model()
    vectors = []
    for start in range(0, len(texts), 16):
        ids = [
            entry.ids[:256]
            for entry in tokenizer().encode_batch(texts[start : start + 16])
        ]
        tokens = np.zeros((len(ids), max(map(len, ids))), dtype=np.int64)
        for row, values in enumerate(ids):
            tokens[row, : len(values)] = values
        mask = (tokens != 0).astype(np.int64)
        hidden = model.run(
            None,
            {
                "input_ids": tokens,
                "attention_mask": mask,
                "token_type_ids": np.zeros_like(tokens),
            },
        )[0]
        pooled = (hidden * mask[..., None]).sum(axis=1) / mask.sum(
            axis=1, keepdims=True
        )
        vectors.extend(
            (pooled / np.linalg.norm(pooled, axis=1, keepdims=True)).tolist()
        )
    return vectors


def embed_query(query: str) -> list[float]:
    if not query.strip():
        raise ValueError("Query cannot be empty.")
    return embed_texts([query])[0]


if __name__ == "__main__":
    assert len(embed_query("invoice")) == 384
