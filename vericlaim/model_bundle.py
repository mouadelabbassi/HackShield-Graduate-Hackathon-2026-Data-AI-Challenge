import argparse
import hashlib
import json
import math
from ast import literal_eval
from pathlib import Path
from tempfile import TemporaryDirectory

from .specialists.image import MAX_DETECTOR_EDGE
from .yolo import MAX_CHECKPOINT, MAX_METADATA, BundleError, checked_file, read_bundle, read_metadata


VEHIDE_CLASSES = (
    ("be_den", "broken_light"), ("mat_bo_phan", "missing_component"), ("mop_lom", "dent"),
    ("rach", "tear"), ("thung", "hole"), ("tray_son", "paint_scratch"), ("vo_kinh", "broken_glass"),
)


def verify_onnx(path: Path, image_size: int) -> None:
    try:
        import onnx
    except ImportError as error:
        raise BundleError("Install the vision extra to verify the ONNX graph.") from error
    try:
        graph = onnx.load(path, load_external_data=False)
    except Exception as error:
        raise BundleError("Could not parse the ONNX model.") from error
    if graph.functions or graph.training_info or any(op.domain not in ("", "ai.onnx") for op in graph.opset_import):
        raise BundleError("Expected a standard standalone ONNX inference graph.")
    messages = [graph.graph]
    while messages:
        message = messages.pop()
        if isinstance(message, onnx.NodeProto) and message.domain not in ("", "ai.onnx"):
            raise BundleError("Custom ONNX operators are unsupported.")
        if isinstance(message, onnx.TensorProto) and (message.external_data or message.data_location):
            raise BundleError("External ONNX tensor data is unsupported.")
        for field, value in message.ListFields():
            if field.message_type is not None:
                repeated = getattr(field, "is_repeated", None)
                if repeated is None:
                    repeated = field.label == field.LABEL_REPEATED
                messages.extend(value if repeated else [value])

    def shape(value):
        tensor = value.type.tensor_type
        if tensor.elem_type != onnx.TensorProto.FLOAT:
            raise BundleError("Expected FP32 model tensors.")
        return tuple(dim.dim_value for dim in tensor.shape.dim)

    metadata = {entry.key: entry.value for entry in graph.metadata_props}
    allowed_keys = {"description", "author", "date", "version", "license", "docs", "stride", "task",
                    "head", "batch", "imgsz", "names", "args", "channels", "end2end"}
    if (len(metadata) != len(graph.metadata_props) or metadata.keys() - allowed_keys
            or any(len(value) > 4096 for value in metadata.values())):
        raise BundleError("Unsupported ONNX model metadata.")
    try:
        names_from_export = literal_eval(metadata["names"])
        exported_size = literal_eval(metadata["imgsz"])
        args = literal_eval(metadata["args"])
    except (KeyError, SyntaxError, ValueError) as error:
        raise BundleError("Invalid ONNX export metadata.") from error
    names = {index: name for index, (name, _) in enumerate(VEHIDE_CLASSES)}
    grid = sum((image_size // stride) ** 2 for stride in (8, 16, 32))
    if (metadata.get("task") != "segment" or metadata.get("end2end") != "False" or metadata.get("stride") != "32"
            or metadata.get("batch") != "1" or metadata.get("channels") != "3"
            or names_from_export != names or exported_size != [image_size, image_size] or type(args) is not dict
            or args.get("nms") is not False or args.get("dynamic") is not False or args.get("quantize") != 32
            or [shape(value) for value in graph.graph.input] != [(1, 3, image_size, image_size)]
            or [shape(value) for value in graph.graph.output] != [
                (1, 4 + len(names) + 32, grid), (1, 32, image_size // 4, image_size // 4)
            ]):
        raise BundleError("The ONNX model shape or classes differ from the evaluated profile.")
    try:
        onnx.checker.check_model(graph)
    except onnx.checker.ValidationError as error:
        raise BundleError("The ONNX model failed graph validation.") from error


def verify_parity(report: dict, model: dict) -> None:
    comparisons, bounds = report["comparisons"], report["criteria"]
    if (model.get("onnx_parity_passed") is not True or report.get("passed") is not True or report["failures"] != []
            or type(report["images"]) is not int or report["images"] < 1
            or not comparisons or report["matched_detections"] != len(comparisons)
            or bounds["box_iou_min"] < .98 or bounds["mask_iou_min"] < .95 or bounds["score_delta_max"] > .005
            or any(not all(type(row[key]) in (int, float) and math.isfinite(row[key])
                           for key in ("box_iou", "mask_iou", "score_delta"))
                   or not bounds["box_iou_min"] <= row["box_iou"] <= 1
                   or not bounds["mask_iou_min"] <= row["mask_iou"] <= 1
                   or not 0 <= row["score_delta"] <= bounds["score_delta_max"]
                   for row in comparisons)):
        raise BundleError("The export does not contain passing ONNX parity measurements.")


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
    metrics = {f"{label}_{key}": ap[area][key] for area, label in (("bbox", "box"), ("segm", "mask"))
               for key in ("map50", "map50_95")}
    for area in ("box", "mask"):
        if area in holdout.get("operating", {}):
            for key in ("precision", "recall"):
                metrics[f"{area}_{key}"] = holdout["operating"][area][key]
    evaluation = {"split": "VehiDE audited holdout", "images": images, "metrics": metrics}
    if "development_constraint_met" in model:
        evaluation["development_gate_passed"] = model["development_constraint_met"]
    for key in ("excluded", "near_duplicate_screen_count"):
        if key in holdout:
            evaluation[key] = holdout[key]
    return evaluation


def convert_export(source: Path, manifest_sha256: str, output: Path, *, onnx_export=False,
                   checkpoint_sha256: str | None = None) -> str:
    source, output = source.resolve(), output.absolute()
    if output.exists() or output.is_relative_to(source):
        raise BundleError("Choose a new runtime directory outside the notebook export.")
    try:
        model = read_metadata(source, "model_manifest.json", manifest_sha256, 512 * 1024)
        pins = model["sha256"]
        if model.get("smoke") or pins["best.pt"] != model["checkpoint_sha256"]:
            raise BundleError("Expected a final checkpoint with matching export digests.")
        if checkpoint_sha256 is not None and checkpoint_sha256 != pins["best.pt"]:
            raise BundleError("The checkpoint differs from the independently supplied digest.")

        def metadata(name, limit=MAX_METADATA):
            return read_metadata(source, name, pins[name], limit)

        classes = metadata("class_mapping.json")
        expected = {str(index): {"source": name, "canonical": label}
                    for index, (name, label) in enumerate(VEHIDE_CLASSES)}
        if classes != expected:
            raise BundleError("The seven VehiDE classes must match the checkpoint index order.")
        config = metadata("inference_config.json")
        settings = runtime_config(config, metadata("preprocessing.json"))
        metrics = metadata("metrics.json", 8 * 1024 * 1024)
        evaluation = holdout_metrics(metrics, model, config)
        filename = "best.onnx" if onnx_export else "best.pt"
        with TemporaryDirectory(dir=output.parent, prefix="vericlaim-bundle-") as folder:
            root = Path(folder) / "bundle"
            root.mkdir()
            if onnx_export:
                checked_file(source, "best.pt", pins["best.pt"], MAX_CHECKPOINT, digest_only=True)
                selection = metadata("selection.json")
                if (selection["checkpoint_sha256"] != pins["best.pt"] or selection["lock_id"] != model["revision"]
                        or selection["inference_config"] != config
                        or config["development_constraint_met"] is not model["development_constraint_met"]):
                    raise BundleError("The selected checkpoint, revision or evaluation profile disagrees with the export.")
                parity = metadata("onnx_parity.json")
                verify_parity(parity, model)
                if metrics.get("onnx_parity") != parity:
                    raise BundleError("The parity reports disagree.")
            with (root / filename).open("xb") as file:
                checked_file(source, filename, pins[filename], MAX_CHECKPOINT, target=file)
            if onnx_export:
                verify_onnx(root / filename, settings["image_size"])
            artifacts = {"checkpoint": {"file": filename, "sha256": pins[filename]}}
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
                              "source_manifest_sha256": manifest_sha256, "source_checkpoint_sha256": pins["best.pt"],
                              "artifacts": artifacts}, indent=2).encode()
            manifest.write_bytes(raw)
            digest = hashlib.sha256(raw).hexdigest()
            read_bundle(manifest, digest)
            if output.exists():
                raise BundleError("The runtime directory already exists.")
            root.rename(output)
        return digest
    except BundleError:
        raise
    except (OSError, KeyError, TypeError, ValueError, SyntaxError, RecursionError, RuntimeError) as error:
        raise BundleError("Could not verify and convert the notebook export.") from error


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify a trusted Kaggle export and build the local VeriClaim bundle.")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--export-sha256", required=True, help="Trusted digest of the notebook model_manifest.json.")
    parser.add_argument("--checkpoint-sha256", help="Independently supplied digest of the training checkpoint.")
    parser.add_argument("--onnx", action="store_true", help="Verify and use the parity-tested ONNX export.")
    args = parser.parse_args()
    try:
        digest = convert_export(args.source, args.export_sha256, args.output, onnx_export=args.onnx,
                                checkpoint_sha256=args.checkpoint_sha256)
    except BundleError as error:
        parser.error(str(error))
    print(json.dumps({"manifest": str(args.output / "manifest.json"), "sha256": digest, "inference_verified": False}))


if __name__ == "__main__":
    main()
