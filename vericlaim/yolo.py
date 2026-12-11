import hashlib
import json
import math
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .files import open_regular_file
from .specialists.image import (
    MAX_DETECTOR_EDGE, MAX_MASK_POINTS, MODEL_ID, MODEL_LABEL, DamageDetection,
    DetectorInvalidOutput, DetectorUnavailable, valid_detection,
)
from .worker import WorkerLimits


DIGEST = re.compile(r"[0-9a-f]{64}")
ARTIFACT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
MAX_METADATA = 64 * 1024
MAX_CHECKPOINT = 512 * 1024 * 1024
MODEL_LIMITS = WorkerLimits(wall_seconds=60, cpu_seconds=45, memory_bytes=3 * 1024 ** 3, file_bytes=MAX_CHECKPOINT)


class BundleError(ValueError):
    pass


def checked_file(root: Path, filename: str, digest: str, limit: int, target=None, *, digest_only=False) -> bytes:
    if type(filename) is not str or not ARTIFACT_NAME.fullmatch(filename) or not DIGEST.fullmatch(digest):
        raise BundleError("Invalid artifact name or SHA-256.")
    calculator = hashlib.sha256()
    buffer = bytearray()
    with open_regular_file(root, root / filename) as (file, metadata):
        if not 0 < metadata.st_size <= limit:
            raise BundleError("Artifact size exceeds its configured limit.")
        remaining = metadata.st_size
        while remaining:
            chunk = file.read(min(1024 * 1024, remaining))
            if not chunk:
                raise BundleError("Artifact changed during verification.")
            remaining -= len(chunk)
            calculator.update(chunk)
            if target is not None:
                target.write(chunk)
            elif not digest_only:
                buffer.extend(chunk)
        if file.read(1) or calculator.hexdigest() != digest:
            raise BundleError("Artifact checksum verification failed.")
    return bytes(buffer)


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise BundleError("Duplicate model metadata key.")
    return result


def read_metadata(root: Path, filename: str, digest: str, limit: int = MAX_METADATA):
    return json.loads(checked_file(root, filename, digest, limit).decode("utf-8"), object_pairs_hook=unique_keys)


@dataclass(frozen=True)
class Bundle:
    root: Path
    model_id: str
    revision: str
    checkpoint: str
    checkpoint_digest: str
    classes: tuple[tuple[str, str], ...]
    image_size: int
    confidence: float
    iou: float
    max_detections: int
    masks: bool
    evaluation: dict | None
    class_thresholds: tuple[float, ...] = ()


def read_bundle(manifest: Path, digest: str) -> Bundle:
    root = manifest.absolute().parent.resolve()
    try:
        data = read_metadata(root, manifest.name, digest)
        artifacts = data["artifacts"]
        model_id, revision = data["model_id"], data["revision"]
        if (data["task"] != "segment" or not MODEL_ID.fullmatch(model_id) or not MODEL_ID.fullmatch(revision)
                or not {"checkpoint", "classes", "preprocessing", "inference"} <= artifacts.keys()
                or artifacts.keys() - {"checkpoint", "classes", "preprocessing", "inference", "evaluation"}):
            raise BundleError("Unsupported segmentation bundle manifest.")
        checkpoint = artifacts["checkpoint"]
        if (not ARTIFACT_NAME.fullmatch(checkpoint["file"]) or Path(checkpoint["file"]).suffix not in {".pt", ".onnx"}
                or not DIGEST.fullmatch(checkpoint["sha256"])):
            raise BundleError("Expected a pinned local .pt or .onnx model.")
        if Path(checkpoint["file"]).suffix == ".onnx" and any(
            not DIGEST.fullmatch(data[key]) for key in ("source_manifest_sha256", "source_checkpoint_sha256")
        ):
            raise BundleError("Expected the original export and checkpoint digests.")

        def metadata(key):
            entry = artifacts[key]
            return read_metadata(root, entry["file"], entry["sha256"])

        classes = metadata("classes")
        prep, settings = metadata("preprocessing"), metadata("inference")
        if (not isinstance(classes, list) or not 1 <= len(classes) <= 256
                or any(not isinstance(row, dict) or type(row["source"]) is not str or not 1 <= len(row["source"]) <= 128
                       or not MODEL_LABEL.fullmatch(row["label"]) for row in classes)
                or len({row["source"] for row in classes}) != len(classes)):
            raise BundleError("Invalid ordered checkpoint class mapping.")
        size, score, iou, limit, masks = (settings[k] for k in ("image_size", "confidence", "iou", "max_detections", "masks"))
        thresholds = settings.get("class_thresholds", [])
        if (prep != {"input": "exif_rgb", "resize": "ultralytics_letterbox"} or type(size) is not int
                or not 128 <= size <= 1280 or size % 32 or type(limit) is not int or not 1 <= limit <= 100
                or type(masks) is not bool or type(thresholds) is not list
                or any(type(v) not in (int, float) or not math.isfinite(v) or not 0 < v <= 1 for v in (score, iou))):
            raise BundleError("Unsupported segmentation preprocessing or inference configuration.")
        if thresholds and (len(thresholds) != len(classes) or not masks or any(
            type(value) not in (int, float) or not math.isfinite(value) or not score <= value <= 1
            for value in thresholds
        )):
            raise BundleError("Invalid class thresholds for the configured score floor.")
        evaluation = metadata("evaluation") if "evaluation" in artifacts else None
        if evaluation is not None and (
            not isinstance(evaluation, dict) or type(evaluation.get("images")) is not int or evaluation["images"] < 1
            or type(evaluation.get("split")) is not str or not 1 <= len(evaluation["split"]) <= 80
            or not isinstance(evaluation.get("metrics"), dict)
            or not 1 <= len(evaluation["metrics"]) <= 20
            or any(not MODEL_LABEL.fullmatch(k) or type(v) not in (float, int) or not math.isfinite(v) or not 0 <= v <= 1
                   for k, v in evaluation["metrics"].items())
        ):
            raise BundleError("Invalid segmentation evaluation metadata.")
        if evaluation is not None:
            fields = ["images", "split", "metrics"]
            if "development_gate_passed" in evaluation:
                if type(evaluation["development_gate_passed"]) is not bool:
                    raise BundleError("Invalid development gate status.")
                fields.append("development_gate_passed")
            for key in ("excluded", "near_duplicate_screen_count"):
                if key in evaluation:
                    if type(evaluation[key]) is not int or evaluation[key] < 0:
                        raise BundleError("Invalid evaluation screening counts.")
                    fields.append(key)
            evaluation = {key: evaluation[key] for key in fields}
        return Bundle(root, model_id, revision, checkpoint["file"], checkpoint["sha256"],
                      tuple((row["source"], row["label"]) for row in classes), size, score, iou, limit, masks, evaluation,
                      tuple(thresholds))
    except (OSError, KeyError, TypeError, AttributeError, ValueError) as error:
        if isinstance(error, BundleError):
            raise
        raise BundleError("Model manifest or accompanying artifacts could not be verified.") from error


def decode_results(results, bundle: Bundle, width: int, height: int) -> list[DamageDetection]:
    try:
        if len(results) != 1 or tuple(results[0].orig_shape) != (height, width):
            raise DetectorInvalidOutput("Unexpected inference image dimensions.")
        result = results[0]
        if len(result.names) != len(bundle.classes) or any(result.names[index] != row[0]
                                                           for index, row in enumerate(bundle.classes)):
            raise DetectorInvalidOutput("Checkpoint classes differ from the verified class mapping.")
        if len(result.boxes) > bundle.max_detections:
            raise DetectorInvalidOutput("Too many detections.")
        boxes = result.boxes.xyxy.tolist()
        classes = result.boxes.cls.tolist()
        scores = result.boxes.conf.tolist()
        if not len(boxes) == len(classes) == len(scores) == len(result.boxes):
            raise DetectorInvalidOutput("Detection rows are inconsistent.")
        masks = result.masks.xy if bundle.masks and result.masks is not None else None
        if bundle.class_thresholds and boxes and masks is None:
            raise DetectorInvalidOutput("The evaluated segmentation profile requires instance masks.")
        if masks is not None and len(masks) != len(boxes):
            raise DetectorInvalidOutput("Mask rows do not match the detection count.")
        detections = []
        for index, (box, class_id, score) in enumerate(zip(boxes, classes, scores)):
            if (type(class_id) not in (int, float) or not math.isfinite(class_id) or not 0 <= class_id < len(bundle.classes)
                    or int(class_id) != class_id):
                raise DetectorInvalidOutput("Unsupported checkpoint class index.")
            polygon = ()
            if masks is not None and len(masks[index]) >= 3:
                contour = masks[index]
                count = min(MAX_MASK_POINTS, len(contour))
                polygon = tuple(tuple(contour[offset * len(contour) // count].tolist()) for offset in range(count))
            detection = DamageDetection(bundle.classes[int(class_id)][1], score, tuple(box), polygon)
            if not valid_detection(detection, width, height):
                raise DetectorInvalidOutput("Detection coordinates or score are invalid.")
            if bundle.class_thresholds and score < bundle.class_thresholds[int(class_id)]:
                continue
            detections.append(detection)
        return detections
    except (TypeError, AttributeError, ValueError, IndexError, KeyError, OverflowError) as error:
        raise DetectorInvalidOutput("Malformed segmentation model result.") from error


@dataclass(frozen=True)
class YoloDamageDetector:
    manifest: Path
    manifest_sha256: str
    model_id: str
    revision: str
    device: str = "cpu"

    @contextmanager
    def loaded_model(self):
        with TemporaryDirectory(prefix="vericlaim-yolo-") as folder:
            try:
                bundle = read_bundle(self.manifest, self.manifest_sha256)
                if (bundle.model_id, bundle.revision) != (self.model_id, self.revision):
                    raise BundleError("Configured model identity changed.")
                suffix = Path(bundle.checkpoint).suffix
                local_checkpoint = Path(folder) / ("model" + suffix)
                with local_checkpoint.open("xb") as target:
                    checked_file(bundle.root, bundle.checkpoint, bundle.checkpoint_digest, MAX_CHECKPOINT, target)
                os.environ.update(YOLO_AUTOINSTALL="false", YOLO_OFFLINE="true", YOLO_CONFIG_DIR=folder,
                                  OMP_NUM_THREADS="2")
                from ultralytics import YOLO, settings
                import torch

                settings.update({"sync": False})
                torch.set_num_threads(2)
                if suffix == ".onnx":
                    import onnxruntime

                    if self.device != "cpu" and "CUDAExecutionProvider" not in onnxruntime.get_available_providers():
                        raise DetectorUnavailable("The ONNX Runtime CUDA provider is unavailable.")
                if self.device != "cpu":
                    if not torch.cuda.is_available() or int(self.device) >= torch.cuda.device_count():
                        raise DetectorUnavailable("The requested GPU is not available.")
            except (OSError, BundleError, ImportError) as error:
                raise DetectorUnavailable("The local checkpoint or its inference dependencies are unavailable.") from error
            model = YOLO(str(local_checkpoint), task="segment" if suffix == ".onnx" else None)
            if model.task != "segment":
                raise DetectorInvalidOutput("The checkpoint is not a segmentation model.")
            yield model, bundle

    def model_results(self, model, bundle: Bundle, image):
        if image.mode != "RGB" or not 0 < max(image.size) <= MAX_DETECTOR_EDGE:
            raise DetectorInvalidOutput("Expected the existing normalized RGB image.")
        results = model.predict(source=image, device=self.device, imgsz=bundle.image_size,
                                conf=bundle.confidence, iou=bundle.iou, max_det=bundle.max_detections, quantize=32,
                                rect=False, agnostic_nms=False, augment=False, retina_masks=bundle.masks,
                                verbose=False, save=False, stream=False)
        if bundle.checkpoint.endswith(".onnx") and self.device != "cpu":
            if "CUDAExecutionProvider" not in model.predictor.model.backend.session.get_providers():
                raise DetectorUnavailable("The ONNX session could not enable CUDA.")
        return results

    def predict(self, image) -> list[DamageDetection]:
        with self.loaded_model() as (model, bundle):
            results = self.model_results(model, bundle, image)
            return decode_results(results, bundle, *image.size)


def configure_detector(manifest: Path | None, digest: str | None, device: str = "cpu") -> tuple[YoloDamageDetector | None, dict]:
    if manifest is None and digest is None:
        return None, {"status": "unavailable", "configuration": "not_configured",
                      "message": "Automated photo analysis is off for this session. You can still upload and inspect original photos."}
    if manifest is None or digest is None or not re.fullmatch(r"cpu|[0-9]{1,2}", device):
        return None, {"status": "unavailable", "configuration": "verification_failed",
                      "message": "Provide a manifest SHA-256 and CPU or one GPU index."}
    try:
        bundle = read_bundle(manifest, digest)
        checked_file(bundle.root, bundle.checkpoint, bundle.checkpoint_digest, MAX_CHECKPOINT, digest_only=True)
    except BundleError as error:
        return None, {"status": "unavailable", "configuration": "verification_failed", "message": str(error)}
    except (OSError, ValueError):
        return None, {"status": "unavailable", "configuration": "verification_failed",
                      "message": "The checkpoint file is unavailable."}
    return YoloDamageDetector(manifest.absolute(), digest, bundle.model_id, bundle.revision, device), {
        "status": "configured", "model_id": bundle.model_id, "revision": bundle.revision, "device": device,
        "format": Path(bundle.checkpoint).suffix[1:],
        "manifest_sha256": digest,
        "message": "Automated photo analysis is enabled. Bundle checksums passed. Each photo shows its own analysis result.",
        "evaluation": bundle.evaluation,
    }
