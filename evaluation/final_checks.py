import argparse
import hashlib
import json
import math
import statistics
import subprocess
import sys
from collections import Counter
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter
from unittest.mock import patch

from PIL import Image
from pypdf import PdfWriter

from evaluation.evaluate_decisions import FINAL, PACK, ROOT, evaluate_claims, independent_command, report_citations_valid, run_suites
from vericlaim.analysis import analyze_batch
from vericlaim.decisions import report_decision
from vericlaim.evidence import EvidenceError, validate_specialist_records
from vericlaim.pipeline import execute_plan, prepare_claims


def distribution(samples):
    return {"samples": len(samples), "mean": statistics.mean(samples), "median": statistics.median(samples),
            "p95": sorted(samples)[math.ceil(0.95 * len(samples)) - 1]} if samples else None


def process(command, *, rss=False):
    start = perf_counter()
    peak = []
    with subprocess.Popen([sys.executable, "-B", "-m", "vericlaim", *command], cwd=ROOT,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as worker:
        finished = Event()

        def sample_memory():
            try:
                import psutil
            except ImportError:
                return
            root = psutil.Process(worker.pid)
            while not finished.is_set():
                try:
                    used = sum(proc.memory_info().rss for proc in [root, *root.children(recursive=True)]
                               if proc.is_running())
                    peak.append(used)
                except psutil.Error:
                    pass
                finished.wait(0.015)

        sampler = Thread(target=sample_memory) if rss else None
        if sampler:
            sampler.start()
        try:
            raw, errors = worker.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.communicate()
            raise
        finally:
            finished.set()
            if sampler:
                sampler.join()
        if worker.returncode:
            raise ValueError(f"CLI evaluation failed with status {worker.returncode}: {errors[:300]!r}")
    return json.loads(raw), perf_counter() - start, max(peak, default=None)


def latency(profile, end_to_end):
    claim, = profile["claims"]
    return {"end_to_end": end_to_end, "intake": profile["intake_seconds"],
            "extraction_wall": claim["extraction_seconds"], **claim["specialist_seconds"],
            "analysis_and_validation": profile["analysis_seconds"], "arbiter_and_report": claim["decision_seconds"]}


def document_targets(case):
    day = case.get("date", "2026-07-15")
    documents = case.get("documents")
    if documents is None:
        documents = [] if case.get("no_estimate") else [(case.get("scope", "left front door"), case.get("total", 1200),
                                                           case.get("quote_date", day))]
    for index, (scope, amount, quote_date) in enumerate(documents):
        name = f"quote-{index}.txt"
        yield (name, "repair_scope", scope)
        yield (name, "estimate_date", quote_date)
        if amount is not None:
            yield (name, "repair_total_eur", f"{Decimal(amount):.2f}")
        for item, item_amount in case.get("items", []):
            yield (name, "repair_item", f"{item} | {Decimal(item_amount):.2f}")


def extract_metrics(case, claim):
    fields = ("repair_scope", "repair_total_eur", "estimate_date", "repair_item")
    actual = Counter((Path(row["source_ref"].split("#", 1)[0]).name, field, value)
                     for row in claim["execution"]["evidence_store_draft"]["evidences"]
                     if row["producer"] == "document" for field, value in row["attributes"].items() if field in fields)
    expected = Counter(document_targets(case))
    return {"expected": sum(expected.values()), "actual": sum(actual.values()),
            "exact": sum((actual & expected).values()), "missing": list((expected - actual).elements()),
            "unexpected": list((actual - expected).elements())}


def final_holdout():
    samples = []
    for case in json.loads(FINAL.read_text(encoding="utf-8")):
        with TemporaryDirectory(prefix="vericlaim-profile-") as folder:
            cmd = independent_command(Path(folder), [case])
            data, elapsed, _ = process([*cmd, "--profile"])
        claim, = data["claims"]
        measured, = evaluate_claims([claim], {case["id"]: case})
        samples.append({
            "claim_id": case["id"], "group": "perturbed" if case.get("corrupt_document") or case.get("no_estimate")
            or len(case.get("documents", [])) > 1 else "clean_inputs",
            "expected": measured["expected"], "outcome": measured["outcome"], "citation_valid": measured["citation_valid"],
            "extraction": extract_metrics(case, claim), "seconds": latency(data["telemetry"], elapsed),
            "specialists": {stage["specialist"]: {"status": stage["status"],
                                                "issues": [item["code"] for item in stage["issues"]]}
                            for stage in claim["execution"]["stages"]},
        })
    stages = ("form", "document", "image")
    totals = {key: sum(row["extraction"][key] for row in samples) for key in ("exact", "expected", "actual")}
    extraction = {**totals, "precision": totals["exact"] / totals["actual"], "recall": totals["exact"] / totals["expected"]}
    return {
        "label_sha256": hashlib.sha256(FINAL.read_text(encoding="utf-8").encode("utf-8")).hexdigest(),
        "unique_cases": len(samples),
        "samples": samples, "seconds": {key: distribution([row["seconds"][key] for row in samples])
                                        for key in samples[0]["seconds"]},
        "groups": {group: {"cases": len(rows), "correct": sum(row["outcome"] == row["expected"] for row in rows)}
                   for group in ("clean_inputs", "perturbed") if (rows := [r for r in samples if r["group"] == group])},
        "specialists": {stage: dict(Counter(row["specialists"][stage]["status"] for row in samples)) for stage in stages},
        "extraction": extraction,
    }


def benchmark(runs):
    outcomes = {count: [] for count in (1, 2, 3)}
    fingerprints = set()
    with TemporaryDirectory(prefix="vericlaim-parallel-") as folder:
        root = Path(folder)
        command = independent_command(root, [{"id": "parallel-benchmark"}])
        manifest = Path(command[0])
        form = json.loads(manifest.read_text(encoding="utf-8"))
        target = root / "uploads" / "attachments" / "0"
        with Image.new("RGB", (1700, 1200), "white") as image:
            image.save(target / "raster.png")
        writer = PdfWriter()
        writer.add_blank_page(width=300, height=300)
        writer.write(target / "degraded.pdf")
        form[0]["attachments"] += ["raster.png", "degraded.pdf"]
        manifest.write_text(json.dumps(form), encoding="utf-8")
        for index in range(runs):
            for count in (1, 2, 3)[index % 3:] + (1, 2, 3)[:index % 3]:
                result, elapsed, rss = process([*command, "--specialist-workers", str(count), "--profile"], rss=True)
                profile = result.pop("telemetry")
                fingerprints.add(hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest())
                outcomes[count].append({**latency(profile, elapsed), "sampled_process_tree_rss_mib": rss / 2**20 if rss else None})
    return {"case": "TXT plus a deliberately blank PDF and test raster PNG with no model",
            "identical_claim_report_and_evidence": len(fingerprints) == 1,
            "memory_method": "15 ms samples of combined process-tree RSS; shared pages can be counted more than once",
            "runs_per_configuration": runs,
            "workers": {count: {key: distribution([row[key] for row in rows if row[key] is not None])
                                for key in rows[0]} for count, rows in outcomes.items()}}


def invalid_output_checks():
    plan = prepare_claims(PACK, official_fixtures=True)[0]
    execution = execute_plan(plan, ROOT / "data")
    record = execution.evidence_store_draft["evidences"][0]
    corruptions = [{"source_ref": []}, {"confidence": 1.2}, {"evidence_id": 3}]
    schema = 0
    for changes in corruptions:
        bad = deepcopy(record)
        bad.update(changes)
        try:
            validate_specialist_records([bad])
        except EvidenceError:
            schema += 1
    analysis, = analyze_batch([plan], [execution])
    wrong_owner = deepcopy(analysis.validated_evidence_store)
    wrong_owner["evidences"][0]["claim_id"] = "unrelated-claim"
    validate_specialist_records(wrong_owner["evidences"])
    provenance_report = report_decision(analysis.decision_snapshot, wrong_owner, authority=analysis.decision_authority)
    rejected = 0
    payloads = [b"not JSON", b"[]", b'{"outcome":"covered","reasons":[]}',
                b'{"outcome":"not_covered","reasons":[{"evidence_ids":["fabricated"]}]}']
    for payload in payloads:
        with patch("vericlaim.decisions.run_arbiter", return_value=payload):
            report = report_decision(analysis.decision_snapshot, analysis.validated_evidence_store,
                                     authority=analysis.decision_authority)
        rejected += report["outcome"] == "human_review" and report["citation_validation"] != "valid"
    return {"invalid_evidence": len(corruptions), "schema_rejected": schema,
            "schema_valid_wrong_owner_rejected_at_handoff": provenance_report["outcome"] == "human_review"
            and provenance_report["citation_validation"] != "valid",
            "invalid_worker_proposals": len(payloads), "safe_review_fallbacks": rejected}


def main():
    parser = argparse.ArgumentParser(description="Measure extraction, degraded processing and specialist concurrency.")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--eur-hour", type=float, default=0.10)
    parser.add_argument("--output-dir", type=Path, help="Save the example, decision suites and operational measurements.")
    parser.add_argument("--dashboard-artifact", type=Path, help="Save a compact dashboard copy of verified suite results.")
    args = parser.parse_args()
    if not 1 <= args.runs <= 10 or not math.isfinite(args.eur_hour) or args.eur_hour < 0:
        parser.error("Choose one to ten repetitions and a finite nonnegative hourly cost.")
    if args.dashboard_artifact and not args.output_dir:
        parser.error("--dashboard-artifact requires --output-dir.")
    holdout = final_holdout()
    example = process([str(PACK), "--official-fixtures"])[0]["claims"][0]
    assert report_citations_valid(example)
    result = {"runtime": sys.version.split()[0], "holdout": holdout, "parallel_benchmark": benchmark(args.runs),
              "invalid_output_checks": invalid_output_checks(),
              "cost": {"external_api_eur": 0, "assumed_eur_per_hour": args.eur_hour,
                       "estimated_eur_per_claim": args.eur_hour * holdout["seconds"]["end_to_end"]["mean"] / 3600,
                       "basis": "Local measured wall time times assumed compute rate; excludes training, labor and storage."}}
    result["example_decision"] = {"claim_id": example["claim_id"], **example["decision"]}
    if args.output_dir is None:
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return 0
    suites = run_suites(3)
    evaluation = {"revision": "jury dossier and payment reconciliation checks", "runs": 3, "suites": suites}
    from evaluation.extension_dashboard import summary

    try:
        evaluation["extensions"] = summary()
    except FileNotFoundError:
        pass
    directory = args.output_dir
    directory.mkdir(parents=True, exist_ok=True)
    for name, value in {
        "example-decision.json": result.pop("example_decision"),
        "operational-metrics.json": result,
        "evaluation.json": evaluation,
    }.items():
        (directory / name).write_text(json.dumps(value, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
    passed = all(value["status"] == "evaluated" and value["metrics"].get("accuracy", 1) == 1
                 for value in suites.values()) and result["parallel_benchmark"]["identical_claim_report_and_evidence"]
    if args.dashboard_artifact and all("metrics" in suite for suite in suites.values()):
        compact = {name: {key: value for key, value in suite.items() if key != "repeats"}
                   for name, suite in suites.items()}
        args.dashboard_artifact.write_text(json.dumps({**evaluation, "suites": compact}, indent=2) + "\n",
                                           encoding="utf-8")
    return int(not passed)


if __name__ == "__main__":
    raise SystemExit(main())
