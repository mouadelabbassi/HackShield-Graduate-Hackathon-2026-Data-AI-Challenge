import math
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from .intake import read_json


DEFAULT_WEIGHTS = {
    "estimate_precedes_incident": 0.40,
    "amount_discrepancy": 0.35,
    "declared_before_incident": 0.25,
    "damage_zone_conflict": 0.25,
    "event_narrative_conflict": 0.25,
    "potential_document_reuse": 0.10,
}


@dataclass(frozen=True)
class FraudConfig:
    amount_min_eur: float = 500.0
    amount_min_ratio: float = 0.35
    ocr_min_confidence: float = 0.60
    detector_min_confidence: float = 0.60
    elevated_threshold: float = 0.30
    high_threshold: float = 0.65
    weights: dict[str, float] = field(default_factory=DEFAULT_WEIGHTS.copy)


def config_number(value, low: float, high: float) -> float:
    if type(value) not in (int, float, Decimal):
        raise ValueError("Fraud configuration expects numeric values.")
    result = float(value)
    if not math.isfinite(result) or not low <= result <= high:
        raise ValueError("Fraud configuration value is out of range.")
    return result


def load_fraud_config(path: Path) -> FraudConfig:
    document, _ = read_json(path, path.absolute().parent.resolve(), "fraud_config")
    defaults = FraudConfig()
    numeric_fields = {
        "amount_min_eur": (0.01, 999999999.99), "amount_min_ratio": (0.01, 1),
        "ocr_min_confidence": (0, 1), "detector_min_confidence": (0, 1),
        "elevated_threshold": (0.01, 1), "high_threshold": (0.01, 1),
    }
    if not isinstance(document, dict) or not set(document) <= set(numeric_fields) | {"weights"}:
        raise ValueError("Fraud configuration contains unsupported settings.")
    values = {
        name: config_number(document.get(name, getattr(defaults, name)), low, high)
        for name, (low, high) in numeric_fields.items()
    }
    weights = document.get("weights", {})
    if not isinstance(weights, dict) or not set(weights) <= set(DEFAULT_WEIGHTS):
        raise ValueError("Fraud configuration contains unsupported signal weights.")
    values["weights"] = {key: config_number(weights.get(key, default), 0, 1) for key, default in DEFAULT_WEIGHTS.items()}
    if values["elevated_threshold"] >= values["high_threshold"]:
        raise ValueError("Fraud thresholds are out of order.")
    return FraudConfig(**values)


def reuse_observations(comparisons: dict, fixtures: set[str]) -> dict[str, list[dict]]:
    by_digest: dict[str, set[str]] = {}
    for claim_id, comparison in comparisons.items():
        for estimate in comparison.relevant_documents:
            by_digest.setdefault(estimate.digest, set()).add(claim_id)

    def corroboration(comparison, reused_digest):
        incident = comparison.incident
        if not incident:
            return []
        incident_date = incident["attributes"]["incident_date"]
        support = []
        for estimate in comparison.relevant_documents:
            if estimate.digest == reused_digest or len(by_digest[estimate.digest]) != 1:
                continue
            dates = [row for row in estimate.records if "estimate_date" in row["attributes"]]
            if {row["attributes"]["estimate_date"] for row in dates} == {incident_date}:
                support.extend(dates)
        return support

    results = {}
    for claim_id, comparison in comparisons.items():
        entries = []
        for estimate in comparison.relevant_documents:
            peers = by_digest[estimate.digest] - {claim_id}
            if not peers:
                continue
            local_support = corroboration(comparison, estimate.digest)
            estimate_dates = {row["attributes"]["estimate_date"] for row in estimate.records
                              if "estimate_date" in row["attributes"]}
            independently_supported = bool(claim_id not in fixtures and local_support and any(
                peer not in fixtures
                and estimate_dates == {comparisons[peer].incident["attributes"]["incident_date"]}
                and comparison.incident["attributes"]["incident_date"] not in estimate_dates
                for peer in sorted(peers) if corroboration(comparisons[peer], estimate.digest)
            ))
            rows = list(estimate.records)
            if independently_supported:
                rows.extend([comparison.incident, *local_support])
            entries.append({
                "digest": estimate.digest, "relevant_peer_count": len(peers),
                "independently_supported": independently_supported,
                "evidence_ids": list(dict.fromkeys(row["evidence_id"] for row in rows)),
            })
        results[claim_id] = entries
    return results


def score_fraud(comparison, reuse: list[dict], config: FraudConfig) -> dict:
    candidates = [
        {"code": item.code, "explanation": item.message, "evidence_ids": item.evidence_ids}
        for item in comparison.findings if item.kind == "contradiction" and item.code in config.weights
    ]
    for item in comparison.findings:
        if item.code != "amount_discrepancy" or not comparison.comparable_estimate:
            continue
        delta = Decimal(item.details["difference_eur"])
        reference = max(Decimal(item.details["declared_amount_eur"]),
                        Decimal(item.details["repair_total_eur"]), Decimal("0.01"))
        if delta >= Decimal(str(config.amount_min_eur)) and delta / reference >= Decimal(str(config.amount_min_ratio)):
            candidates.append({
                "code": item.code, "explanation": "Declared and documented amounts differ above the fraud thresholds.",
                "evidence_ids": item.evidence_ids,
            })
    for entry in reuse:
        if entry["independently_supported"]:
            candidates.append({
                "code": "potential_document_reuse",
                "explanation": "Shared relevant estimate matches a separately corroborated peer incident date instead of this one.",
                "evidence_ids": entry["evidence_ids"],
                "context": {"relevant_peer_count": entry["relevant_peer_count"]},
            })
    score = Decimal("0")
    signals = []
    for code, weight in config.weights.items():
        matching = [item for item in candidates if item["code"] == code]
        if not matching or not weight:
            continue
        contribution = min(Decimal(str(weight)), Decimal("1") - score)
        score += contribution
        ids = list(dict.fromkeys(evidence_id for item in matching for evidence_id in item["evidence_ids"]))
        signal = {**matching[0], "evidence_ids": ids, "weight": weight, "contribution": float(contribution)}
        if len(matching) > 1:
            signal["occurrences"] = len(matching)
        signals.append(signal)
    dimensions = {
        "amount": comparison.comparable_estimate, "chronology": comparison.comparable_chronology,
        "damage_consistency": comparison.comparable_damage,
        "document_reuse": any(entry["independently_supported"] for entry in reuse),
    }
    core_complete = dimensions["amount"] and dimensions["chronology"]
    limited = not core_complete and (any(dimensions.values()) or bool(signals))
    if not score and not core_complete:
        level = "unknown"
    elif score >= Decimal(str(config.high_threshold)):
        level = "high"
    elif score >= Decimal(str(config.elevated_threshold)):
        level = "elevated"
    else:
        level = "low"
    return {
        "score": float(score),
        "signals": [item["explanation"] for item in signals],
        "signal_details": signals,
        "risk_level": level,
        "assessment_status": "assessed" if core_complete else ("limited" if limited else "insufficient_evidence"),
        "decision_risk_score": float(score) if score or core_complete else None,
        "assessed_dimensions": [name for name, assessed in dimensions.items() if assessed],
        "unassessed_dimensions": [name for name, assessed in dimensions.items() if not assessed],
        "score_basis": "rule_based_indicators",
        "confirmed_fraud": False,
        "review_threshold": config.high_threshold,
        "document_reuse_scope": "current_verified_batch",
    }
