import hashlib
import json
import re
from pathlib import Path

from .claim_semantics import normalized
from .worker import WorkerError, WorkerLimits, run_worker


TOPICS = {
    "auto": (r"collision|vehicle|vehicule|voiture|car|bumper|fender|automobile|engine failure", "vehicle damage or a motor accident"),
    "home": (r"home|house|apartment|maison|habitation|roof|toiture|appartement|incendie domestique", "damage to a house or its contents"),
    "liability": (r"responsabilite civile|liability|tiers|third party|negligence", "third-party civil liability"),
    "health": (r"hospital|hopital|medical|medicament|surgery|chirurgie|clinique", "healthcare or reimbursement of medical treatment"),
}
NLI_LIMITS = WorkerLimits(wall_seconds=35, cpu_seconds=25, memory_bytes=3 * 1024**3)


def lexical_domain(text):
    matched = [key for key, (words, _) in TOPICS.items() if re.search(r"\b(?:" + words + r")\b", normalized(text))]
    return matched[0] if len(matched) == 1 else "unknown"


def nli_scores(root: Path, text: str):
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    model = root / "onnx/model_quantized.onnx"
    tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=256)
    tokenizer.enable_padding()
    config = json.loads((root / "config.json").read_text(encoding="utf-8"))
    labels = {label.lower(): int(key) for key, label in config["id2label"].items()}
    if set(labels) != {"entailment", "neutral", "contradiction"}:
        raise ValueError("Expected a three-class NLI model.")
    session = ort.InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
    pairs = tokenizer.encode_batch([(text, f"This insurance claim concerns {topic}.") for _, topic in TOPICS.values()])
    inputs = {"input_ids": [item.ids for item in pairs], "attention_mask": [item.attention_mask for item in pairs],
              "token_type_ids": [item.type_ids for item in pairs]}
    logits = session.run(None, {item.name: np.asarray(inputs[item.name], dtype=np.int64) for item in session.get_inputs()})[0]
    if logits.shape != (len(TOPICS), 3) or not np.isfinite(logits).all():
        raise ValueError("Invalid NLI score matrix.")
    adjusted = np.exp(logits - logits.max(axis=1, keepdims=True))
    scores = adjusted[:, labels["entailment"]] / adjusted.sum(axis=1)
    with model.open("rb") as file:
        revision = hashlib.file_digest(file, "sha256").hexdigest()
    return {"scores": dict(zip(TOPICS, scores.tolist())), "model_revision": revision}


def classify_domain(text, root=None):
    baseline = lexical_domain(text)
    result = {"baseline": baseline, "predicted": baseline, "backend": "lexical", "status": "classified"}
    if root is None:
        return result
    try:
        prediction = run_worker(nli_scores, root, text[:2000], limits=NLI_LIMITS)
        ranked = sorted(prediction["scores"], key=prediction["scores"].get, reverse=True)
        best, runner_up = (prediction["scores"][key] for key in ranked[:2])
        label = ranked[0] if best >= .70 and best - runner_up >= .15 else "unknown"
        return {**result, **prediction, "backend": "nli", "predicted": label,
                "status": "abstained" if label == "unknown" else "classified"}
    except (WorkerError, ValueError, KeyError, TypeError):
        return {**result, "status": "model_unavailable"}


def corroborated_outside(domain):
    return domain["backend"] == "nli" and domain["baseline"] == domain["predicted"] not in {"unknown", "auto"}
