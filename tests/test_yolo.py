import hashlib
import json
from types import SimpleNamespace

import pytest
from PIL import Image

from vericlaim.model_bundle import VEHIDE_CLASSES, convert_export, holdout_metrics
from vericlaim.specialist_evidence import valid_attachment_finding
from vericlaim.specialists.image import DetectorInvalidOutput, DetectorUnavailable, run_detector
from vericlaim.yolo import BundleError, configure_detector, decode_results, read_bundle


def make_bundle(root):
    contents = {
        "checkpoint": ("weights.pt", b"checksum-only test bytes"),
        "classes": ("classes.json", [{"source": "Panel dent", "label": "panel_dent"}]),
        "preprocessing": ("preprocessing.json", {"input": "exif_rgb", "resize": "ultralytics_letterbox"}),
        "inference": ("inference.json", {"image_size": 640, "confidence": 0.25, "iou": 0.5,
                                         "max_detections": 16, "masks": True}),
        "evaluation": ("evaluation.json", {"images": 7, "split": "interface-fixture", "metrics": {"mask_map50": 0.9}}),
    }
    artifacts = {}
    for role, (name, value) in contents.items():
        raw = value if isinstance(value, bytes) else json.dumps(value).encode()
        (root / name).write_bytes(raw)
        artifacts[role] = {"file": name, "sha256": hashlib.sha256(raw).hexdigest()}
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps({"model_id": "vehicle-segment", "revision": "local-2", "task": "segment",
                                    "artifacts": artifacts}), encoding="utf-8")
    return manifest, hashlib.sha256(manifest.read_bytes()).hexdigest()


def test_model_metadata_and_checkpoint_checksums_are_required(tmp_path):
    manifest, digest = make_bundle(tmp_path)
    detector, status = configure_detector(manifest, digest, "0")
    assert status["status"] == "configured" and status["revision"] == "local-2" and detector.device == "0"
    assert status["evaluation"]["images"] == 7
    with pytest.raises(BundleError, match="checksum"):
        read_bundle(manifest, "a" * 64)
    (tmp_path / "weights.pt").write_bytes(b"modified after bundle configuration")
    with Image.new("RGB", (32, 24)) as image:
        _, inference, issues = run_detector(image, detector)
    assert inference.status == "unavailable" and inference.revision == "local-2"
    assert issues[0].code == "model_unavailable"
    (tmp_path / "classes.json").write_text("[]", encoding="utf-8")
    assert configure_detector(manifest, digest)[0] is None


def test_bundle_rejects_path_redirects_and_missing_checkpoint(tmp_path):
    manifest, digest = make_bundle(tmp_path)
    (tmp_path / "weights.pt").unlink()
    assert configure_detector(manifest, digest)[1]["status"] == "unavailable"
    data = json.loads(manifest.read_text())
    data["artifacts"]["checkpoint"]["file"] = "../outside.pt"
    raw = json.dumps(data).encode()
    manifest.write_bytes(raw)
    with pytest.raises(BundleError, match="pinned"):
        read_bundle(manifest, hashlib.sha256(raw).hexdigest())


class Array(list):
    def tolist(self):
        return list(self)


class Boxes:
    def __init__(self, coordinates, classes, scores):
        self.xyxy, self.cls, self.conf = map(Array, (coordinates, classes, scores))

    def __len__(self):
        return len(self.xyxy)


def model_result(box, class_id=0, score=0.76, *, names=None, original=(50, 100), mask=None):
    return SimpleNamespace(orig_shape=original, names={0: "Panel dent"} if names is None else names,
                           boxes=Boxes([box], [class_id], [score]), masks=mask)


def test_decode_results_preserves_pixel_coordinates_native_scores_and_bounded_mask(tmp_path):
    bundle = read_bundle(*make_bundle(tmp_path))
    mask = SimpleNamespace(xy=[[Array([i / 10, 5.0 + i % 10]) for i in range(201)]])
    row = model_result((3.0, 7.0, 29.0, 28.0), score=0.7521, mask=mask)
    actual, = decode_results([row], bundle, 100, 50)
    assert actual.label == "panel_dent" and actual.score == 0.7521
    assert actual.box_xyxy == (3.0, 7.0, 29.0, 28.0) and len(actual.polygon_xy) == 64

    class ResultDetector:
        model_id = "vehicle-segment"
        revision = "local-2"

        def predict(self, _image):
            return [actual]

    with Image.new("RGB", (100, 50)) as image:
        observations, run, issues = run_detector(image, ResultDetector())
    assert run.status == "completed" and not issues
    assert valid_attachment_finding(observations[0]) and observations[0].attributes["polygon_xy"][0] == [0.0, 5.0]


@pytest.mark.parametrize("row", [model_result((3, 7, 101, 28)), model_result((3, 7, 30, 28), class_id=1.2),
                                  model_result((3, 7, 30, 28), score=float("nan")),
                                  model_result((3, 7, 30, 28), original=(100, 50)),
                                  model_result((3, 7, 30, 28), names={0: "wrong class"}),
                                  model_result((3, 7, 30, 28), mask=SimpleNamespace(xy=[]))])
def test_rejects_invalid_model_output_shapes_scores_and_classes(tmp_path, row):
    with pytest.raises(DetectorInvalidOutput):
        decode_results([row], read_bundle(*make_bundle(tmp_path)), 100, 50)


@pytest.mark.parametrize(("error", "expected"), [(DetectorUnavailable, "unavailable"),
                                                 (DetectorInvalidOutput, "invalid_output"),
                                                 (RuntimeError, "inference_failed"), (None, "completed")])
def test_successful_empty_result_and_detector_failure_have_distinct_states(tmp_path, error, expected):
    bundle = read_bundle(*make_bundle(tmp_path))

    class InputDetector:
        model_id = bundle.model_id
        revision = bundle.revision

        def predict(self, _image):
            if error is not None:
                raise error("fixture")
            row = SimpleNamespace(orig_shape=(50, 100), names={0: "Panel dent"}, boxes=Boxes([], [], []), masks=None)
            return decode_results([row], bundle, 100, 50)

    with Image.new("RGB", (100, 50)) as image:
        detections, inference, issues = run_detector(image, InputDetector())
    assert inference.status == expected and inference.detection_count == 0 and not detections
    assert bool(issues) == (error is not None)


def notebook_export(folder, *, method="plain", reordered=False, floor=0.01):
    folder.mkdir()
    classes = list(VEHIDE_CLASSES)
    if reordered:
        classes.reverse()
    raw_files = {
        "best.pt": b"test bytes only, not model weights",
        "class_mapping.json": {str(index): {"source": name, "canonical": label}
                               for index, (name, label) in enumerate(classes)},
        "inference_config.json": {"profile": {"imgsz": 768, "nms": 0.7, "method": method},
                                  "score_floor": floor, "max_det": 100,
                                  "thresholds": {str(index): 0.2 + index / 10 for index in range(7)}},
        "preprocessing.json": {"input": "EXIF-oriented Pillow RGB", "max_longest_edge": 1600,
                               "coordinates": "xyxy pixels of provided RGB image", "max_det": 100},
        "metrics.json": {"holdout": None},
    }
    pins = {}
    for name, value in raw_files.items():
        raw = value if isinstance(value, bytes) else json.dumps(value).encode()
        (folder / name).write_bytes(raw)
        pins[name] = hashlib.sha256(raw).hexdigest()
    raw = json.dumps({"model_id": "export", "revision": "frozen", "sha256": pins,
                      "checkpoint_sha256": pins["best.pt"], "holdout_evaluated": False}).encode()
    (folder / "model_manifest.json").write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def test_notebook_conversion_preserves_class_order_floor_and_operating_thresholds(tmp_path):
    source, output = tmp_path / "export", tmp_path / "runtime"
    digest = convert_export(source, notebook_export(source), output)
    bundle = read_bundle(output / "manifest.json", digest)
    assert bundle.classes == VEHIDE_CLASSES and bundle.evaluation is None
    assert (bundle.image_size, bundle.confidence, bundle.iou, bundle.max_detections) == (768, 0.01, 0.7, 100)
    names = {index: item[0] for index, item in enumerate(VEHIDE_CLASSES)}
    mask = SimpleNamespace(xy=[[Array([3, 7]), Array([4, 7]), Array([4, 8])]])
    row = model_result((3, 7, 29, 28), class_id=2, score=0.39, names=names, mask=mask)
    assert decode_results([row], bundle, 100, 50) == []
    row.boxes.conf[0] = 0.41
    kept, = decode_results([row], bundle, 100, 50)
    assert kept.label == "dent" and kept.score == 0.41 and kept.box_xyxy == (3, 7, 29, 28)
    row.masks = None
    with pytest.raises(DetectorInvalidOutput):
        decode_results([row], bundle, 100, 50)


@pytest.mark.parametrize("fault", ["tiles", "flip", "class_order", "threshold", "checkpoint", "metadata"])
def test_notebook_conversion_rejects_drift_without_a_partial_bundle(tmp_path, fault):
    source, output = tmp_path / "export", tmp_path / "runtime"
    digest = notebook_export(source, method=fault if fault in {"tiles", "flip"} else "plain",
                             reordered=fault == "class_order", floor=0.5 if fault == "threshold" else 0.01)
    if fault in {"checkpoint", "metadata"}:
        (source / ("best.pt" if fault == "checkpoint" else "class_mapping.json")).write_bytes(b"changed")
    with pytest.raises(BundleError):
        convert_export(source, digest, output)
    assert not output.exists()


def test_reported_holdout_is_bound_to_the_frozen_config_and_revision():
    config = {"profile": {"method": "plain", "nms": 0.7}}
    model = {"holdout_evaluated": True, "revision": "model-v1"}
    candidate = {"inference_config": config,
                 "coco": {"bbox": {"map50": 0.8, "map50_95": 0.6}, "segm": {"map50": 0.7, "map50_95": 0.5}}}
    report = {"holdout": {"release": {"lock_id": "model-v1", "images": 20}, "results": {"optimized": candidate}}}
    metrics = holdout_metrics(report, model, config)
    assert metrics["images"] == 20 and metrics["metrics"]["mask_map50_95"] == 0.5
    candidate["inference_config"] = {"profile": {"method": "flip", "nms": 0.7}}
    with pytest.raises(BundleError, match="configuration"):
        holdout_metrics(report, model, config)
