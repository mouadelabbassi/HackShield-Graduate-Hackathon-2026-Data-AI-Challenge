import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def summary():
    holdout = load(ROOT / "results/extended-holdout.json")
    metrics = holdout["metrics"]
    speech = load(ROOT / "results/whisper-synthetic.json")
    return {
        "holdout": {
            "count": holdout["count"], "accuracy": metrics["accuracy"], "macro_f1": metrics["macro_f1"],
            "automatic_coverage": metrics["automatic_decision_coverage"],
            "automatic_precision": metrics["automatic_decision_accuracy"], "review_rate": metrics["human_review_rate"],
            "review_recall": metrics["per_class"]["human_review"]["recall"],
            "unsupported_approvals": metrics["unsupported_approvals"], "unsupported_denials": metrics["unsupported_denials"],
            "citations_valid": sum(row["citation_valid"] for row in holdout["rows"]),
            "citations_applicable": holdout["count"] - sum(holdout["unvalidated_claims"].values()),
        },
        "speech": {"count": len(speech["rows"]), "WER": speech["WER"], "CER": speech["CER"],
                   "assertion_accuracy": speech["assertion_accuracy"], "median_seconds": speech["seconds"]["median"]},
    }


if __name__ == "__main__":
    extensions = summary()
    for name in ("vericlaim/web/evaluation.json", "results/evaluation.json"):
        path = ROOT / name
        artifact = load(path)
        artifact["extensions"] = extensions
        path.write_text(json.dumps(artifact, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
