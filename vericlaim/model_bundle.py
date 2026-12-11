import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .specialists.image import MAX_DETECTOR_EDGE
from .yolo import MAX_CHECKPOINT, MAX_METADATA, BundleError, checked_file, read_bundle, read_metadata


VEHIDE_CLASSES = (
    ("be_den", "broken_light"), ("mat_bo_phan", "missing_component"), ("mop_lom", "dent"),
    ("rach", "tear"), ("thung", "hole"), ("tray_son", "paint_scratch"), ("vo_kinh", "broken_glass"),
)


def runtime_config(config: dict, preprocessing: dict) -> dict:
    profile = config["profile"]
    if profile["method"] != "plain" or config.get("rect", False) is not False or (
        config.get("class_agnostic_nms", False) is not False or config.get("dtype", "float32") != "float32"
    ):
        raise BundleError("Only the evaluated plain, square FP32 class-aware NMS profile is supported.")
    expected = {
        "input": "Pillow RGB image already EXIF-oriented by the VeriClaim backend", "alpha_background": "white",
        "longest_edge_max_px": MAX_DETECTOR_EDGE, "downsampling": "Pillow LANCZOS thumbnail, no upsampling",
        "model": "Ultralytics letterbox", "model_side_px": profile["imgsz"], "model_input": "RGB CHW float32 / 255",
        "box_format": "xyxy", "coordinate_frame": "pixels of supplied image",
    }
    legacy = {"input": "EXIF-oriented Pillow RGB", "max_longest_edge": MAX_DETECTOR_EDGE,
              "coordinates": "xyxy pixels of provided RGB image", "max_det": config["max_det"]}
    if preprocessing not in (expected, legacy):
        raise BundleError("Export preprocessing does not match the application image contract.")
    thresholds = config["thresholds"]
    indexes = [str(index) for index in range(len(VEHIDE_CLASSES))]
    if set(thresholds) != set(indexes):
        raise BundleError("One threshold per checkpoint class is required.")
    return {"image_size": profile["imgsz"], "confidence": config["score_floor"], "iou": profile["nms"],
            "max_detections": config["max_det"], "masks": True,
            "class_thresholds": [thresholds[index] for index in indexes]}


def holdout_metrics(export: dict, model: dict, config: dict) -> dict | None:
    holdout = export.get("holdout")
    if holdout is None and model.get("holdout_evaluated") is False:
        return None
    if model.get("holdout_evaluated") is not True or not isinstance(holdout, dict):
        raise BundleError("The holdout evaluation metadata does not match the export manifest.")
    if "results" in holdout:
        candidate = holdout["results"]["optimized"]
        if candidate["inference_config"] != config or holdout["release"]["lock_id"] != model["revision"]:
            raise BundleError("Holdout results use a different inference configuration or revision.")
        ap, images = candidate["coco"], holdout["release"]["images"]
    else:
        ap, images = holdout["ap"], holdout["images"]
    return {"split": "VehiDE audited holdout", "images": images,
            "metrics": {f"{label}_{key}": ap[area][key] for area, label in (("bbox", "box"), ("segm", "mask"))
                        for key in ("map50", "map50_95")}}


def convert_export(source: Path, manifest_sha256: str, output: Path) -> str:
    source, output = source.resolve(), output.absolute()
    if output.exists() or output.is_relative_to(source):
        raise BundleError("Choose a new runtime directory outside the notebook export.")
    try:
        model = read_metadata(source, "model_manifest.json", manifest_sha256, 512 * 1024)
        pins = model["sha256"]
        if model.get("smoke") or pins["best.pt"] != model["checkpoint_sha256"]:
            raise BundleError("Expected a final checkpoint with matching export digests.")

        def metadata(name, limit=MAX_METADATA):
            return read_metadata(source, name, pins[name], limit)

        classes = metadata("class_mapping.json")
        expected = {str(index): {"source": name, "canonical": label}
                    for index, (name, label) in enumerate(VEHIDE_CLASSES)}
        if classes != expected:
            raise BundleError("The seven VehiDE classes must match the checkpoint index order.")
        config = metadata("inference_config.json")
        settings = runtime_config(config, metadata("preprocessing.json"))
        evaluation = holdout_metrics(metadata("metrics.json", 8 * 1024 * 1024), model, config)
        with TemporaryDirectory(dir=output.parent, prefix="vericlaim-bundle-") as folder:
            root = Path(folder) / "bundle"
            root.mkdir()
            with (root / "best.pt").open("xb") as file:
                checked_file(source, "best.pt", pins["best.pt"], MAX_CHECKPOINT, target=file)
            artifacts = {"checkpoint": {"file": "best.pt", "sha256": pins["best.pt"]}}
            files = {"classes": [{"source": name, "label": label} for name, label in VEHIDE_CLASSES],
                     "preprocessing": {"input": "exif_rgb", "resize": "ultralytics_letterbox"},
                     "inference": settings}
            if evaluation is not None:
                files["evaluation"] = evaluation
            for role, data in files.items():
                raw = json.dumps(data, indent=2, allow_nan=False).encode("utf-8")
                filename = f"{role}.json"
                (root / filename).write_bytes(raw)
                artifacts[role] = {"file": filename, "sha256": hashlib.sha256(raw).hexdigest()}
            manifest = root / "manifest.json"
            raw = json.dumps({"task": "segment", "model_id": model["model_id"], "revision": model["revision"],
                              "source_manifest_sha256": manifest_sha256, "artifacts": artifacts}, indent=2).encode()
            manifest.write_bytes(raw)
            digest = hashlib.sha256(raw).hexdigest()
            read_bundle(manifest, digest)
            if output.exists():
                raise BundleError("The runtime directory already exists.")
            root.rename(output)
        return digest
    except BundleError:
        raise
    except (OSError, KeyError, TypeError, ValueError, RecursionError) as error:
        raise BundleError("Could not verify and convert the notebook export.") from error


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify a trusted Kaggle export and build the local VeriClaim bundle.")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--export-sha256", required=True, help="Trusted digest of the notebook model_manifest.json.")
    args = parser.parse_args()
    try:
        digest = convert_export(args.source, args.export_sha256, args.output)
    except BundleError as error:
        parser.error(str(error))
    print(json.dumps({"manifest": str(args.output / "manifest.json"), "sha256": digest, "inference_verified": False}))


if __name__ == "__main__":
    main()
