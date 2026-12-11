"""Measure advisory type matching on synthetic evidence records, without running a detector."""

import json

from vericlaim.consistency import compare_observations
from vericlaim.fraud import FraudConfig, score_fraud


CASES = [
    ("light", "A collision caused a broken light on the right fender.", "broken_light", .81, True),
    ("component", "Un choc a provoqué une pièce manquante sur le capot avant.", "missing_component", .81, True),
    ("dent", "An impact dented the left front door.", "dent", .81, True),
    ("tear", "Un choc a causé une déchirure sur la portière arrière.", "tear", .81, True),
    ("hole", "A collision caused a hole on the rear bumper.", "hole", .81, True),
    ("paint", "Un choc a causé une rayure de peinture sur la portière droite.", "paint_scratch", .81, True),
    ("glass", "A collision caused broken glass on the windshield.", "broken_glass", .81, True),
    ("bare_scratch", "An impact scratched the left front door.", "paint_scratch", .81, False),
    ("unmatched_type", "An impact dented the left front door.", "torn", .81, False),
    ("different_canonical_type", "An impact dented the left front door.", "tear", .81, False),
    ("low_score", "An impact dented the left front door.", "dent", .20, False),
    ("avoidance", "The driver nearly avoided an impact that dented the door.", "dent", .81, False),
    ("history", "My previous collision dented the left front door.", "dent", .81, False),
    ("different_date", "An impact dented the left front door on 2026-07-14.", "dent", .81, False),
    ("empty", "An impact dented the left front door.", None, .81, False),
    ("synthetic_caption", "An impact dented the left front door.", "dent", None, False),
]


def evidence_record(number, value, field, source, method, score=1.0):
    return {"evidence_id": f"ev-{number}", "attributes": {field: value}, "source_type": source,
            "source_ref": f"source#{number}", "extraction_method": method, "confidence": score,
            "confidence_basis": "detector_score" if method == "vehicle_detector" else "literal_observation"}


def evaluate_case(text, damage_type, score):
    forms = [evidence_record(1, "collision", "incident_type", "form", "form_field"),
             evidence_record(2, "2026-07-15", "incident_date", "form", "form_field"),
             evidence_record(3, text, "incident_description", "form", "form_field")]
    rows = [*forms, evidence_record(4, 640, "image_width", "image", "raster_preprocessing")]
    if damage_type:
        rows.append(evidence_record(5, damage_type, "damage_label", "image",
                                    "synthetic_svg_metadata" if score is None else "vehicle_detector", score or 1.0))
    config = FraudConfig()
    comparison = compare_observations(rows, config)
    observed = [item for item in comparison.findings if item.code == "damage_type_agreement"]
    return {
        "agreement": bool(observed), "material": any(item.material for item in observed),
        "evidence_ids": [ref for item in observed for ref in item.evidence_ids],
        "fraud_unchanged": score_fraud(comparison, {}, config) == score_fraud(compare_observations(forms, config), {}, config),
        "zone_assessed": comparison.comparable_damage, "repair_proof_count": len(comparison.repair_proofs),
    }


def benchmark():
    rows = [{"case": key, "expected": expected, **evaluate_case(text, label, score)}
            for key, text, label, score, expected in CASES]
    tp = sum(row["expected"] and row["agreement"] for row in rows)
    fp = sum(not row["expected"] and row["agreement"] for row in rows)
    fn = sum(row["expected"] and not row["agreement"] for row in rows)
    return {"input": "synthetic accepted observations and a no-result control",
            "baseline_positive_acknowledgments": 0, "cases": len(rows), "true_positives": tp,
            "false_positives": fp, "false_negatives": fn, "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None, "results": rows}


if __name__ == "__main__":
    print(json.dumps(benchmark(), indent=2))
