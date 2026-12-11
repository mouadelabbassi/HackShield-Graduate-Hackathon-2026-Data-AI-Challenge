"""Exercise the frozen ONNX release using authorized raster files outside the repository."""

import argparse
import hashlib
import json
import math
import platform
import shutil
import sys
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from evaluation.evaluate_decisions import DEMO, PACK, independent_command, report_citations_valid
from evaluation.final_checks import distribution, process
from vericlaim.model_bundle import VEHIDE_CLASSES
from vericlaim.specialists.image import MAX_MASK_POINTS, prepare_raster
from vericlaim.yolo import configure_detector, decode_results


def standalone(detector, images):
    rows = []
    start = perf_counter()
    with redirect_stdout(sys.stderr), detector.loaded_model() as (model, bundle):
        for path in images:
            raw = path.read_bytes()
            image, _ = prepare_raster(raw, "image/jpeg")
            inference_start = perf_counter()
            result = detector.model_results(model, bundle, image)
            detections = decode_results(result, bundle, *image.size)
            rows.append({
                "sha256": hashlib.sha256(raw).hexdigest(),
                "seconds": perf_counter() - (start if not rows else inference_start),
                "filtered_below_operating_threshold": len(result[0].boxes) - len(detections),
                "detections": detections,
            })
            image.close()
        provider = model.predictor.model.backend.session.get_providers()[0]
    return rows, provider


def dossier(image, expected, model_args, *, corrupt=False, hourly_rate=None):
    with TemporaryDirectory(prefix="vericlaim-vision-smoke-") as folder:
        root = Path(folder)
        command = independent_command(root, [{"id": "vision-smoke", "no_estimate": True}])
        target = root / "uploads/attachments/0/damage.jpg"
        if corrupt:
            target.write_bytes(image.read_bytes()[:1100])
        else:
            shutil.copyfile(image, target)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        manifest = Path(command[0])
        claims = json.loads(manifest.read_bytes())
        claims[0]["attachments"].append(target.name)
        manifest.write_text(json.dumps(claims), encoding="utf-8")
        result, elapsed, peak = process([*command, *model_args, "--profile"], rss=True)
    claim, = result["claims"]
    vision = next(row for row in claim["execution"]["stages"] if row["specialist"] == "image")
    inference, = vision["inferences"]
    status = inference["outcome"]["status"]
    records = claim["analysis"]["validated_evidence_store"]["evidences"]
    image_records = [row for row in records if row["extraction_method"] == "vehicle_detector"]
    decision = claim["decision"]
    detector_ids = {row["evidence_id"] for row in image_records}
    decision_ids = {evidence_id for reason in decision["reasons"] for evidence_id in reason["evidence_ids"]}
    fraud_ids = {evidence_id for signal in (decision["fraud"] or {}).get("signal_details", [])
                 for evidence_id in signal["evidence_ids"]}
    checks = {
        "inference_status": status == ("input_rejected" if corrupt else "completed"),
        "advisory_review": decision["outcome"] == "human_review" and decision["amounts"] is None,
        "citation_support": report_citations_valid(claim),
        "detector_not_a_decision_or_fraud_premise": detector_ids.isdisjoint(decision_ids | fraud_ids),
        "count_and_provenance": len(image_records) == inference["outcome"]["detection_count"] == len(expected)
        and all(row["claim_id"] == claim["claim_id"] and row["producer"] == "image"
                and row["source_ref"].startswith(inference["source_ref"] + "#region=")
                and row["evidence_id"].startswith("ev-") and row["attachment_sha256"] == digest
                and row["confidence_basis"] == "detector_score"
                and row["attributes"]["model_id"] == result["damage_model"]["model_id"]
                and row["attributes"]["model_revision"] == result["damage_model"]["revision"]
                for row in image_records)
        and len(detector_ids) == len(image_records),
        "same_inference": sorted((a.label, round(a.score, 5),
                                  tuple(round(x, 2) for x in a.box_xyxy), len(a.polygon_xy)) for a in expected)
        == sorted((row["attributes"]["damage_label"], round(row["confidence"], 5),
                   tuple(round(x, 2) for x in row["attributes"]["box_xyxy"]), len(row["attributes"].get("polygon_xy", [])))
                  for row in image_records),
        "bounded_and_grounded_contours": all(
            3 <= len(row["attributes"].get("polygon_xy", [])) <= MAX_MASK_POINTS
            and all(0 <= x <= row["attributes"]["image_width"] and 0 <= y <= row["attributes"]["image_height"]
                    for x, y in row["attributes"]["polygon_xy"])
            for row in image_records
        ),
    }
    return {
        "image_sha256": digest, "input": "corrupted_control" if corrupt else "authorized_dataset_image",
        "inference": status, "decision": decision["outcome"], "citation_validation": decision["citation_validation"],
        "end_to_end_seconds": elapsed, "image_worker_seconds": result["telemetry"]["claims"][0]["specialist_seconds"]["image"],
        "sampled_process_tree_peak_rss_mib": peak / 2**20 if peak else None,
        "estimated_compute_eur": elapsed * hourly_rate / 3600 if hourly_rate is not None else None,
        "detections": [{"evidence_id": row["evidence_id"], "source_ref": row["source_ref"], "score": row["confidence"],
                        "label": row["attributes"]["damage_label"], "box_xyxy": row["attributes"]["box_xyxy"],
                        "contour_points": len(row["attributes"].get("polygon_xy", []))}
                       for row in image_records],
        "checks": checks,
    }


def verify_official(model_args):
    suites = []
    for manifest in (DEMO, PACK):
        command = [str(manifest), "--official-fixtures"]
        baseline, _, _ = process(command)
        enabled, elapsed, _ = process([*command, *model_args])
        claims = enabled["claims"]
        suites.append({
            "manifest": manifest.name, "identical_to_unconfigured": baseline["claims"] == claims,
            "seconds": elapsed, "outcomes": {row["claim_id"]: row["decision"]["outcome"] for row in claims},
            "sourced_citations": all(report_citations_valid(row) for row in claims),
            "raster_inferences": sum(len(stage["inferences"]) for row in claims for stage in row["execution"]["stages"]),
        })
    return suites


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-manifest", required=True, type=Path)
    parser.add_argument("--model-sha256", required=True)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--compute-eur-hour", type=float)
    parser.add_argument("images", type=Path, nargs="+", help="Authorized JPEGs, including a known empty-detection image.")
    args = parser.parse_args()
    if args.compute_eur_hour is not None and (not math.isfinite(args.compute_eur_hour) or args.compute_eur_hour < 0):
        parser.error("Enter a finite nonnegative compute rate.")
    detector, model = configure_detector(args.model_manifest, args.model_sha256, args.device)
    if detector is None or model["format"] != "onnx":
        parser.error("A verified ONNX bundle is required.")
    model_args = ["--model-manifest", str(args.model_manifest), "--model-sha256", args.model_sha256,
                  "--device", args.device]
    live, provider = standalone(detector, args.images)
    rows = [dossier(path, item["detections"], model_args, hourly_rate=args.compute_eur_hour)
            for path, item in zip(args.images, live)]
    rows.append(dossier(args.images[0], [], model_args, corrupt=True, hourly_rate=args.compute_eur_hour))
    official = verify_official(model_args)
    labels = sorted({row["label"] for case in rows for row in case["detections"]})
    empty = sum(row["inference"] == "completed" and not row["detections"] for row in rows)
    report = {
        "environment": {"python": platform.python_version(), "platform": platform.system(), "provider": provider},
        "model": model, "coverage_of_canonical_labels": labels, "successful_empty_rasters": empty,
        "multi_damage_label_rasters": sum(len({d["label"] for d in row["detections"]}) > 1 for row in rows),
        "standalone_cold_seconds": live[0]["seconds"],
        "standalone_warm_seconds": distribution([row["seconds"] for row in live[1:]]),
        "below_threshold_candidates": {row["sha256"]: row["filtered_below_operating_threshold"] for row in live},
        "raster_end_to_end_seconds": distribution([row["end_to_end_seconds"] for row in rows[:-1]]),
        "hourly_compute_assumption_eur": args.compute_eur_hour,
        "explicit_external_api_cost_eur": 0,
        "memory_method": "process-tree RSS sampled every 15 ms, with possible shared-page duplication",
        "official": official, "raster_cases": rows,
    }
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(labels != sorted(label for _, label in VEHIDE_CLASSES) or not empty
               or not report["multi_damage_label_rasters"] or not any(report["below_threshold_candidates"].values())
               or not all(all(row["checks"].values()) for row in rows)
               or not all(row["identical_to_unconfigured"] and row["sourced_citations"] for row in official))


if __name__ == "__main__":
    raise SystemExit(main())
