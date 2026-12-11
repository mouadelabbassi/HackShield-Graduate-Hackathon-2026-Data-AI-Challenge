import argparse
import hashlib
import json
import math
import statistics
import subprocess
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter


ROOT = Path(__file__).resolve().parent.parent
LABELS = ROOT / "data/synthetic-dataset/expected-results.json"
DEMO = ROOT / "data/sample-claim/claim.json"
PACK = ROOT / "data/synthetic-dataset/claims.json"
INDEPENDENT = ROOT / "evaluation/independent_decision_cases.json"
AUDIT = ROOT / "evaluation/phase4_audit_cases.json"
FRESH = ROOT / "evaluation/fresh_decision_cases.json"
FINAL = ROOT / "evaluation/final_holdout_cases.json"
SEMANTIC_STRESS = ROOT / "evaluation/semantic_stress_cases.json"
SEMANTIC_CONTROLS = ROOT / "evaluation/semantic_controls_cases.json"
RELEASE_AUDIT = ROOT / "evaluation/release_audit_cases.json"
RELEASE_HOLDOUT = ROOT / "evaluation/release_holdout_cases.json"
PAYMENT = ROOT / "evaluation/payment_regression_cases.json"
OUTCOMES = ("covered", "not_covered", "human_review")


def claim_id_errors(expected: set[str], claims: list[dict]) -> dict:
    counts = Counter(row["claim_id"] for row in claims)
    return {
        "missing": sorted(expected - counts.keys()), "unexpected": sorted(counts.keys() - expected),
        "duplicated": sorted(key for key, count in counts.items() if count > 1),
    }


def report_citations_valid(claim: dict) -> bool:
    report = claim["decision"]
    store = claim["analysis"]["validated_evidence_store"]
    if report["citation_validation"] != "valid" or store is None or store["claim_id"] != claim["claim_id"]:
        return False
    records = {row["evidence_id"]: row for row in store["evidences"] if row["claim_id"] == claim["claim_id"]}
    citations = {ref for row in report["reasons"] for ref in row["evidence_ids"]}
    supporting = {row["evidence_id"] for row in report["supporting_evidence"]}
    clauses = report["applicable_clauses"]
    return citations <= supporting <= records.keys() and all(
        (record := records.get(row["evidence_id"])) is not None and record["producer"] == "contract_rag"
        and record["attributes"]["clause_id"] == row["clause_id"]
        and record["attributes"]["policy_version"] == row["policy_version"]
        and row["used_in_decision"] == (row["evidence_id"] in citations)
        for row in clauses
    )


def accuracy_metrics(rows: list[dict]) -> dict:
    counts = {}
    for outcome in OUTCOMES:
        predicted = sum(row["outcome"] == outcome for row in rows)
        support = sum(row["expected"] == outcome for row in rows)
        correct = sum(row["outcome"] == row["expected"] == outcome for row in rows)
        counts[outcome] = {"support": support, "precision": correct / predicted if predicted else 0.0,
                           "recall": correct / support if support else 0.0,
                           "f1": 2 * correct / (predicted + support) if predicted + support else 0.0}
    automatic = [row for row in rows if row["outcome"] != "human_review"]
    return {
        "accuracy": sum(row["outcome"] == row["expected"] for row in rows) / len(rows),
        "per_class": counts, "macro_f1": statistics.mean(row["f1"] for row in counts.values()),
        "incorrect_automatic_approvals": sum(row["outcome"] == "covered" and row["expected"] != "covered" for row in rows),
        "incorrect_automatic_denials": sum(row["outcome"] == "not_covered" and row["expected"] != "not_covered" for row in rows),
        "automatic_decision_coverage": len(automatic) / len(rows),
        "automatic_decision_accuracy": (sum(row["outcome"] == row["expected"] for row in automatic) / len(automatic)
                                        if automatic else None),
    }


def evaluate_claims(claims: list[dict], labels: dict) -> list[dict]:
    results = []
    for claim in claims:
        decision = claim["decision"]
        outcome = decision["outcome"]
        if outcome not in OUTCOMES:
            raise ValueError("Unrecognized outcome")
        route = decision["route"]
        clauses = [row["clause_id"] for row in decision["applicable_clauses"] if row["used_in_decision"]]
        risk = (decision["fraud"] or {}).get("risk_level")
        result = {"claim_id": claim["claim_id"], "outcome": outcome, "route": route, "fraud_risk": risk,
                  "citation_valid": report_citations_valid(claim), "clauses_used": clauses,
                  "review_reasons": decision["review_reasons"], "amounts": decision["amounts"]}
        fraud = decision["fraud"] or {}
        result["fraud_score"] = fraud.get("decision_risk_score")
        result["fraud_signals"] = fraud.get("signal_details", [])
        label = labels.get(claim["claim_id"])
        if label:
            result["expected"] = label["outcome"]
            if "fraud_risk" in label:
                result["expected_fraud_risk"] = label["fraud_risk"]
            if "route" in label:
                result.update(route_match=route == label["route"], risk_match=risk == label["fraud_risk"],
                              required_citations_match=set(label["required_citations"]) <= set(clauses))
        needed_confidence = "established" if outcome != "human_review" else "insufficient"
        valid_route = route in ({"automatic"} if outcome != "human_review" else {"human_review", "fraud_review"})
        amounts = decision["amounts"]
        amount_ok = (amounts is None if outcome != "covered" else all(
            (amounts or {}).get(field) == label[key]
            for key, field in (("eligible_cents", "eligible_repair_cents"), ("net_cents", "estimated_net_after_deductible_cents"))
            if label and key in label))
        result["report_checks_passed"] = (
            result["citation_valid"] and valid_route and amount_ok
            and decision["decision_confidence"]["level"] == needed_confidence
            and (not label or outcome == label["outcome"])
            and result.get("route_match", True) and result.get("required_citations_match", True)
        )
        results.append(result)
    return results


def summarize(rows: list[dict]) -> dict:
    labeled = [row for row in rows if "expected" in row]
    risk = [row for row in rows if "expected_fraud_risk" in row]
    metrics = accuracy_metrics(labeled) if labeled else {}
    if labeled and "route_match" in labeled[0]:
        metrics.update({key: sum(row[key] for row in labeled) / len(labeled)
                        for key in ("route_match", "required_citations_match")})
    confusion = Counter((row["expected_fraud_risk"], row["fraud_risk"]) for row in risk)
    if risk:
        tiers = sorted({tier for pair in confusion for tier in pair}, key=str)
        per_tier = {}
        for tier in tiers:
            correct = confusion[(tier, tier)]
            support = sum(count for (expected, _), count in confusion.items() if expected == tier)
            predicted = sum(count for (_, actual), count in confusion.items() if actual == tier)
            per_tier[str(tier)] = {"support": support, "precision": correct / predicted if predicted else 0.0,
                                  "recall": correct / support if support else 0.0,
                                  "f1": 2 * correct / (support + predicted)}
        metrics["fraud_risk"] = {"labeled": len(risk),
                                 "accuracy": sum(n for (expected, actual), n in confusion.items() if expected == actual) / len(risk),
                                 "macro_f1": statistics.mean(row["f1"] for row in per_tier.values()), "per_tier": per_tier,
                                 "confusion": [{"expected": k[0], "predicted": k[1], "count": v} for k, v in confusion.items()]}
    metrics["fraud_score_distribution"] = [
        {"score": score, "count": count} for score, count in
        Counter(row.get("fraud_score") for row in rows).items()
    ]
    metrics.update(
        human_review_rate=sum(row["outcome"] == "human_review" for row in rows) / len(rows),
        citation_validity_rate=sum(row["citation_valid"] for row in rows) / len(rows),
        report_checks_pass_rate=sum(row["report_checks_passed"] for row in rows) / len(rows),
        unsupported_approvals=sum(row["outcome"] == "covered" and not row["report_checks_passed"] for row in rows),
        unsupported_denials=sum(row["outcome"] == "not_covered" and not row["report_checks_passed"] for row in rows),
    )
    return metrics


def evaluate(command: list[str], expected_ids: set[str], labels: dict, runs: int) -> dict:
    times, digests, failures, repeats = [], [], [], []
    report_failures = []
    for index in range(runs):
        start = perf_counter()
        try:
            completed = subprocess.run([sys.executable, "-B", "-m", "vericlaim", *command],
                                       cwd=ROOT, capture_output=True, timeout=60)
            packet = json.loads(completed.stdout)["claims"]
            errors = claim_id_errors(expected_ids, packet)
            if any(errors.values()) or completed.returncode or not packet:
                failures.append({"run": index + 1, "cli_exit": completed.returncode, **errors})
            else:
                try:
                    repeats.append({"run": index + 1, "claims": evaluate_claims(packet, labels)})
                except (ValueError, TypeError, KeyError) as error:
                    report_failures.append({"run": index + 1, "error": type(error).__name__})
            digests.append(hashlib.sha256(completed.stdout).hexdigest())
        except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as error:
            failures.append({"run": index + 1, "error": type(error).__name__})
        times.append(round(perf_counter() - start, 3))
    timing = {"cli_seconds": times, "median_cli_seconds": statistics.median(times),
              "mean_cli_seconds": statistics.mean(times),
              "p95_cli_seconds": sorted(times)[math.ceil(0.95 * len(times)) - 1]}
    reviews = [{**repeat, "metrics": summarize(repeat["claims"])} for repeat in repeats]
    deterministic = len(digests) == runs and len(set(digests)) == 1
    if failures or report_failures:
        return {"status": "failed", "identifier_or_execution_failures": failures,
                "invalid_report_runs": report_failures, "repeats": reviews, "deterministic_output": deterministic, **timing}
    metrics = summarize([row for repeat in repeats for row in repeat["claims"]])
    return {
        "status": "evaluated" if deterministic and not (metrics["unsupported_approvals"] or metrics["unsupported_denials"])
        else "failed",
        "metrics": metrics, "labeled_claims_per_run": len(labels), "deterministic_output": deterministic,
        **timing, "median_amortized_ms_per_claim": round(timing["median_cli_seconds"] * 1000 / len(expected_ids), 2),
        "repeats": reviews,
    }


def independent_command(root: Path, cases: list[dict]) -> list[str]:
    upload = root / "uploads"
    operator = root / "operator"
    upload.mkdir()
    operator.mkdir()
    contract = operator / "road-cover.md"
    clauses = {
        "D-1": ("collision_coverage", "collision_within_policy_period", "Own-vehicle collision damage is covered during the policy period."),
        "D-2": ("mechanical_exclusion", "mechanical_without_collision_exclusion", "Pure mechanical failure without collision is excluded."),
        "D-3": ("evidence_requirement", "incident_and_damage_evidence_required", "Incident details and evidence of claimed damage are required."),
        "D-4": ("fraud_review", "material_contradictions_require_review", "Material contradictions require human review."),
        "D-5": ("deductible", "deductible_from_eligible_repair", "Subtract the agreed deductible from the eligible repair amount."),
    }
    contract.write_text("".join(f"## Clause {key} - {topic}\n{text}\n" for key, (topic, _, text) in clauses.items()),
                        encoding="utf-8")
    digest = hashlib.sha256(contract.read_bytes()).hexdigest()
    conflicting_contract = operator / "road-cover-conflict.md"
    conflicting_clauses = clauses | {
        "D-6": ("deductible", "deductible_from_eligible_repair", "Waive the deductible for this collision."),
    }
    conflicting_contract.write_text(contract.read_text(encoding="utf-8")
                                    + "## Clause D-6 - deductible\nWaive the deductible for this collision.\n",
                                    encoding="utf-8")
    conflicting_digest = hashlib.sha256(conflicting_contract.read_bytes()).hexdigest()
    claims, policies, contracts = [], [], []
    for index, case in enumerate(cases):
        day = case.get("date", "2026-07-15")
        amount = case.get("amount", 1200)
        files = []
        folder = upload / "attachments" / str(index)
        folder.mkdir(parents=True)
        documents = case.get("documents")
        if documents is None:
            documents = [] if case.get("no_estimate") else [(case.get("scope", "left front door"), case.get("total", 1200),
                                                               case.get("quote_date", day))]
        for document_index, (scope, total, quote_day) in enumerate(documents):
            quote = folder / f"quote-{document_index}.txt"
            items = "".join(f"Repair item: {scope} | {price} EUR\n" for scope, price in case.get("items", []))
            total_line = f"Total: {total} EUR\n" if total is not None else ""
            quote.write_text(f"Reference: QA-{index + 1}-{document_index}\nRepair area: {scope}\n"
                             f"{items}{total_line}Estimate date: {quote_day}\n" + case.get("extra_document_text", ""), encoding="utf-8")
            files.append(quote.name)
        if case.get("corrupt_document"):
            (folder / "second.txt").write_bytes(b"Estimate attachment\n" + b" " * 8192 + b"\xff")
            files.append("second.txt")
        if case.get("corrupt_image"):
            (folder / "degraded.png").write_bytes(b"\x89PNG\r\n\x1a\ninvalid container")
            files.append("degraded.png")
        if case.get("missing_attachment"):
            files.append("missing.pdf")
        policy_id = f"road-policy-{index + 1}"
        claims.append({"claim_id": case["id"], "policy_id": policy_id, "estimated_amount_eur": amount,
                       "incident": {"type": case.get("event", "collision"), "date": day,
                                    "description": case.get("description", "Collision on the left front door.")},
                       "attachments": files})
        if "domain" in case:
            claims[-1]["domain"] = case["domain"]
        policy_key = {"policy_id": policy_id, "policy_version": "independent-A"}
        policies.append({**policy_key, "coverage": case.get("coverage", ["collision_damage"]),
                         "effective_from": case.get("effective_from", "2026-04-01"),
                         "effective_to": case.get("effective_to", "2026-09-30"),
                         "deductible_eur": case.get("deductible", 150)})
        conflict = case.get("conflicting_deductible")
        terms = conflicting_clauses if conflict else clauses
        contracts.append({**policy_key, "contract_path": conflicting_contract.name if conflict else contract.name,
                          "sha256": conflicting_digest if conflict else digest,
                          "clause_topics": {key: values[0] for key, values in terms.items()},
                          "clause_decision_rules": {key: values[1] for key, values in terms.items()
                                                    if not (case.get("unapproved_exclusion") and key == "D-2")}})
    manifest, registry, catalog = upload / "claims.json", operator / "policies.json", operator / "catalog.json"
    for path, content in ((manifest, claims), (registry, policies), (catalog, {"policies": contracts})):
        path.write_text(json.dumps(content), encoding="utf-8")
    return [str(manifest), "--policies", str(registry), "--contract-catalog", str(catalog)]


def run_suites(runs: int) -> dict:
    rows = json.loads(LABELS.read_text(encoding="utf-8"))
    labels = {row["claim_id"]: {**row, "outcome": "human_review" if row["coverage_decision"] == "undetermined"
                               else row["coverage_decision"]} for row in rows}
    if len(labels) != len(rows):
        raise ValueError("Expected labels must have unique claim IDs.")
    results = {
        "unlabeled_official_demo": evaluate([str(DEMO), "--official-fixtures"],
                                           {json.loads(DEMO.read_text(encoding="utf-8"))["claim_id"]}, {}, runs),
        "official_development": evaluate([str(PACK), "--official-fixtures"], set(labels), labels, runs),
    }
    results["official_development"]["labels_sha256"] = hashlib.sha256(LABELS.read_bytes()).hexdigest()
    for name, path in (("independent_synthetic", INDEPENDENT), ("audit_regression", AUDIT), ("fresh_synthetic", FRESH),
                       ("final_holdout", FINAL), ("semantic_stress", SEMANTIC_STRESS),
                       ("semantic_controls", SEMANTIC_CONTROLS), ("release_audit", RELEASE_AUDIT),
                       ("release_holdout", RELEASE_HOLDOUT), ("payment_regressions", PAYMENT)):
        dataset = path.read_bytes()
        cases = json.loads(dataset)
        case_labels = {case["id"]: {key: case[key] for key in ("outcome", "fraud_risk", "eligible_cents", "net_cents") if key in case}
                       for case in cases}
        if len(case_labels) != len(cases):
            raise ValueError("Expected labels must have unique claim IDs.")
        with TemporaryDirectory(prefix="vericlaim-eval-") as root:
            command = independent_command(Path(root), cases)
            results[name] = evaluate(command, set(case_labels), case_labels, runs)
        results[name]["labels_sha256"] = hashlib.sha256(dataset).hexdigest()
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate decision quality on separate development and independent cases.")
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.runs <= 10:
        parser.error("--runs must be between 1 and 10.")
    results = run_suites(args.runs)
    print(json.dumps(results, indent=2))
    return int(any(result["status"] == "failed" for result in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
