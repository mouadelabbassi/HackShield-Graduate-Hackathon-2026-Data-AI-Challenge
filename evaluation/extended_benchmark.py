import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter

from evaluation.evaluate_decisions import evaluate_claims, independent_command, summarize
from evaluation.final_checks import distribution
from evaluation.freeze_extended import DATA, LOCK
from vericlaim.workflow import process_manifest


def sample_memory(stop, result, psutil):
    parent = psutil.Process()
    while not stop.is_set():
        rss = 0
        for process in [parent, *parent.children(recursive=True)]:
            try:
                rss += process.memory_info().rss
            except psutil.Error:
                continue
        result.append(rss)
        stop.wait(0.05)


def benchmark(hourly_eur=None):
    data = DATA.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if LOCK.read_text().strip() != digest:
        raise ValueError("Frozen benchmark digest changed.")
    cases = json.loads(data)
    labels = {case["id"]: case for case in cases}
    if len(labels) != len(cases) or len(cases) != 200:
        raise ValueError("Expected 200 unique frozen cases.")
    by_id, latencies = {}, []
    stages = Counter()
    missing = Counter()
    batch_seconds = []
    for index in range(0, len(cases), 20):
        with TemporaryDirectory(prefix="vericlaim-protected-") as folder:
            manifest, _, registry, _, catalog = independent_command(Path(folder), cases[index:index + 20])
            profile = {}
            start = perf_counter()
            claims = process_manifest(Path(manifest), policies=Path(registry), contract_catalog=Path(catalog), profile=profile)
            elapsed = perf_counter() - start
            batch_seconds.append(elapsed)
            for item in profile["claims"]:
                latencies.append(item["extraction_seconds"] + item.get("decision_seconds", 0))
            print(f"{index + len(claims)}/{len(cases)} ({elapsed:.2f}s)", flush=True)
            for claim in claims:
                if claim["claim_id"] in by_id:
                    raise ValueError("Duplicate result ID.")
                by_id[claim["claim_id"]] = claim
                for stage in claim["execution"]["stages"]:
                    stages[f"{stage['specialist']}:{stage['status']}"] += 1
                store = claim["analysis"]["validated_evidence_store"]
                if store is None:
                    missing[claim["state"]] += 1
    if by_id.keys() != labels.keys():
        raise ValueError("Incomplete benchmark results.")
    rows = []
    for key, claim in by_id.items():
        if claim["analysis"]["validated_evidence_store"] is None:
            decision = claim["decision"]
            rows.append({"claim_id": key, "outcome": decision["outcome"], "expected": labels[key]["outcome"],
                         "route": decision["route"], "citation_valid": False, "report_checks_passed": False})
        else:
            rows.extend(evaluate_claims([claim], labels))
    confusion = Counter((row["expected"], row["outcome"]) for row in rows)
    total_seconds = sum(batch_seconds)
    return {
        "dataset_sha256": digest, "count": len(rows),
        "scope": "Developer-authored synthetic holdout. Labels frozen before execution. No insurance expert validation.",
        "metrics": summarize(rows), "confusion": [{"expected": a, "actual": b, "count": n} for (a, b), n in sorted(confusion.items())],
        "extraction_and_decision_seconds": distribution(latencies),
        "pipeline_total_seconds": total_seconds,
        "compute_estimate": {"hourly_eur": hourly_eur,
                             "claim_eur": total_seconds * hourly_eur / (3600 * len(rows))} if hourly_eur is not None else None,
        "stage_counts": dict(stages), "unvalidated_claims": dict(missing),
        "semantic_support": "Expected outcome and payment controls only. Independent source-level annotation unavailable.",
        "memory_peak_bytes": None, "fraud_benchmark": None, "rows": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--compute-eur-hour", type=float)
    parser.add_argument("--sample-memory", action="store_true", help="Sample parent and child RSS with psutil.")
    args = parser.parse_args()
    if args.compute_eur_hour is not None and not 0 <= args.compute_eur_hour <= 1000:
        parser.error("The hourly compute rate must be between 0 and 1000 EUR.")
    samples = []
    stop = Event()
    sampler = None
    if args.sample_memory:
        import psutil

        sampler = Thread(target=sample_memory, args=(stop, samples, psutil))
        sampler.start()
    try:
        outcome = benchmark(args.compute_eur_hour)
    finally:
        if sampler is not None:
            stop.set()
            sampler.join()
    if samples:
        outcome["memory_peak_bytes"] = max(samples)
        outcome["memory_scope"] = "Sampled sum of parent and child RSS every 50 ms, including shared pages."
    args.output.write_text(json.dumps(outcome, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
