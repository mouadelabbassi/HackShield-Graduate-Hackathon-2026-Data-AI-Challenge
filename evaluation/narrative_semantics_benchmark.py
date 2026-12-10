import argparse
import json
from pathlib import Path
from time import perf_counter

from vericlaim.claim_semantics import interpret_narrative
from vericlaim.semantic import E5Retriever


# These prototypes are retrieval queries. Similarity supplies no coverage or contradiction proof.
PROTOTYPES = {
    "affirmed": "The loss happened when the car collided with an obstruction.",
    "denied": "The witness explicitly stated that there had been no collision.",
    "uncertain": "The driver cannot establish whether a collision occurred.",
    "contradictory": "One account says the vehicle hit an object, and another account denies the collision.",
    "pre_existing": "The damage had been present before the reported accident.",
}
EXAMPLES = [
    ("en", "affirmed", "A shopping cart struck the passenger door."),
    ("en", "denied", "There wasn't any collision at the scene."),
    ("en", "uncertain", "The owner is not sure what caused the dent."),
    ("en", "contradictory", "The car hit a wall. No collision occurred."),
    ("en", "pre_existing", "The owner said the crease was already there."),
    ("fr", "affirmed", "Un camion a heurté la portière."),
    ("fr", "denied", "Il n’y a eu aucun accident."),
    ("fr", "uncertain", "Cause inconnue, sans certitude sur le choc."),
    ("fr", "contradictory", "Une collision a eu lieu. Aucun choc ne s’est produit."),
    ("fr", "pre_existing", "La bosse est apparue avant le sinistre."),
    ("ar", "affirmed", "وقع اصطدام عند مدخل المرآب."),
    ("ar", "denied", "لم يحدث اصطدام في الموقف."),
    ("ar", "uncertain", "ربما كان مصدر الخدوش حادثا لكنني لست متأكدا."),
    ("ar", "contradictory", "وقع اصطدام. لم يحدث تصادم."),
    ("ar", "pre_existing", "كان الخدش موجودا قبل الحادث."),
]


def rule_label(text: str) -> str:
    narrative = interpret_narrative(text)
    if narrative.damage_relation == "pre_existing":
        return "pre_existing"
    return narrative.collision if narrative.collision in {"affirmed", "denied", "contradictory"} else "uncertain"


def benchmark(model: E5Retriever) -> dict:
    rows = []
    for language, expected, narrative in EXAMPLES:
        start = perf_counter()
        rule = rule_label(narrative)
        rule_ms = (perf_counter() - start) * 1000
        start = perf_counter()
        best = model.rank(narrative, PROTOTYPES)[0]
        rows.append({"language": language, "expected": expected, "rule": rule, "e5": best.clause_id,
                     "rule_ms": round(rule_ms, 3), "e5_ms": round((perf_counter() - start) * 1000, 3)})
    return {"examples": len(rows), "model_revision": model.revision, "prototype_ranking_only": True,
            "correct": {method: sum(row[method] == row["expected"] for row in rows) for method in ("rule", "e5")},
            "false_affirmations": {method: sum(row[method] == "affirmed" and row["expected"] != "affirmed" for row in rows)
                                   for method in ("rule", "e5")}, "results": rows}


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare conservative narrative rules with E5 prototype ranking.")
    parser.add_argument("--embedding-model", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(benchmark(E5Retriever(args.embedding_model)), indent=2))


if __name__ == "__main__":
    main()
