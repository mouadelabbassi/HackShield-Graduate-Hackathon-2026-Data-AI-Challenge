import hashlib
from pathlib import Path

from .retrieval import Match


MODEL_ID = "Xenova/multilingual-e5-small"
MODEL_REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
ARTIFACTS = {
    "tokenizer.json": (17082730, "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"),
    "model_quantized.onnx": (118308185, "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193"),
}


def pinned_artifact(directory: Path, name: str) -> bytes:
    size, digest = ARTIFACTS[name]
    with (directory / name).open("rb") as file:
        content = file.read(size + 1)
    if len(content) != size or hashlib.sha256(content).hexdigest() != digest:
        raise ValueError(f"Embedding artifact failed verification: {name}.")
    return content


class E5Retriever:
    model_id = MODEL_ID
    revision = MODEL_REVISION

    def __init__(self, directory: Path):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.np = np
        self.tokenizer = Tokenizer.from_str(pinned_artifact(directory, "tokenizer.json").decode("utf-8"))
        self.tokenizer.enable_truncation(max_length=512)
        self.tokenizer.enable_padding(pad_id=self.tokenizer.token_to_id("<pad>"), pad_token="<pad>")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            pinned_artifact(directory, "model_quantized.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self.inputs = {item.name for item in self.session.get_inputs()}
        self.passage_cache = {}

    def embed(self, texts: list[str]):
        encodings = self.tokenizer.encode_batch(texts)
        ids = self.np.asarray([encoding.ids for encoding in encodings], dtype="int64")
        mask = self.np.asarray([encoding.attention_mask for encoding in encodings], dtype="int64")
        values = {"input_ids": ids, "attention_mask": mask, "token_type_ids": self.np.zeros_like(ids)}
        hidden = self.session.run(["last_hidden_state"], {key: values[key] for key in self.inputs})[0]
        weights = mask[:, :, None]
        pooled = (hidden * weights).sum(axis=1) / weights.sum(axis=1).clip(min=1)
        return pooled / self.np.linalg.norm(pooled, axis=1, keepdims=True).clip(min=1e-12)

    def rank(self, query: str, passages: dict[str, str]) -> list[Match]:
        if not passages or not query.strip():
            return []
        ordered = tuple(sorted(passages.items()))
        if ordered not in self.passage_cache:
            if len(self.passage_cache) >= 32:
                self.passage_cache.clear()
            vectors = [
                self.embed(["passage: " + passage for _, passage in ordered[i:i + 16]])
                for i in range(0, len(ordered), 16)
            ]
            self.passage_cache[ordered] = self.np.concatenate(vectors)
        query_vector = self.embed(["query: " + query])[0]
        scores = self.passage_cache[ordered] @ query_vector
        if not self.np.isfinite(scores).all():
            raise ValueError("Embedding model returned non-finite similarity.")
        return sorted(
            (Match(item[0], float(score)) for item, score in zip(ordered, scores)),
            key=lambda hit: (-hit.score, hit.clause_id),
        )
