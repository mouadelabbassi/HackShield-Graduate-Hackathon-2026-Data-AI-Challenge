import re
import warnings
from dataclasses import dataclass
from io import BytesIO
from typing import Protocol

from defusedxml import ElementTree
from PIL import Image, ImageOps

from ..models import Issue
from . import Observation, SpecialistOutput
from .image_integrity import validate_jpeg, validate_png


MAX_IMAGE_PIXELS = 20_000_000
MAX_DETECTOR_EDGE = 1600
MAX_SVG_BYTES = 1024 * 1024
MAX_DETECTIONS = 100
MAX_MASK_POINTS = 64
SVG_NS = "{http://www.w3.org/2000/svg}"
RASTER_FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG"}
MODEL_LABEL = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/@+-]{0,127}")


@dataclass(frozen=True)
class DamageDetection:
    label: str
    score: float
    box_xyxy: tuple[float, float, float, float]
    polygon_xy: tuple[tuple[float, float], ...] = ()


class DamageDetector(Protocol):
    model_id: str
    revision: str

    def predict(self, image: Image.Image) -> list[DamageDetection]: ...


class DetectorUnavailable(RuntimeError):
    pass


class DetectorInvalidOutput(ValueError):
    pass


@dataclass(frozen=True)
class InferenceRun:
    status: str
    detection_count: int = 0
    model_id: str | None = None
    revision: str | None = None


@dataclass(frozen=True)
class ImageRead:
    geometry: Observation | None = None
    metadata: tuple[Observation, ...] = ()
    detections: tuple[Observation, ...] = ()
    issues: tuple[Issue, ...] = ()
    inference: InferenceRun | None = None

    def findings(self) -> tuple[Observation, ...]:
        if self.geometry is not None:
            return (self.geometry, *self.detections)
        return self.metadata


def synthetic_svg(content: bytes) -> SpecialistOutput:
    if len(content) > MAX_SVG_BYTES:
        return SpecialistOutput(issues=(Issue("low_quality", "svg", "SVG exceeds the metadata limit."),))
    try:
        root = ElementTree.fromstring(content, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (ValueError, SyntaxError):
        return SpecialistOutput(issues=(Issue("low_quality", "svg", "SVG metadata could not be read safely."),))
    if root.tag != SVG_NS + "svg":
        return SpecialistOutput(issues=(Issue("low_quality", "svg", "Expected an SVG root element."),))
    observations = []
    issues = []
    for tag, field in (("title", "svg_title"), ("desc", "svg_description"), ("text", "svg_caption")):
        for index, element in enumerate(root.findall(SVG_NS + tag), start=1):
            locator = f"/svg/{tag}[{index}]"
            value = (element.text or "").strip()
            if not value:
                continue
            if len(value) > 256 or len(observations) >= 16:
                issues.append(Issue("low_quality", locator, "SVG metadata exceeds the supported limit."))
                break
            observations.append(Observation(locator, "synthetic_svg_metadata", {field: value}, 1.0))
    if not observations and not issues:
        issues.append(Issue("low_quality", "svg", "No readable SVG metadata was found."))
    return SpecialistOutput(tuple(observations), tuple(issues))


def prepare_raster(content: bytes, media_type: str) -> tuple[Image.Image, tuple[int, int]]:
    image_format = RASTER_FORMATS[media_type]
    if image_format == "PNG":
        validate_png(content)
    else:
        validate_jpeg(content)
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(BytesIO(content), formats=[image_format]) as raw:
            if raw.width * raw.height > MAX_IMAGE_PIXELS or getattr(raw, "n_frames", 1) != 1:
                raise ValueError("Image dimensions or frame count exceed the supported limits.")
            raw.load()
            oriented = ImageOps.exif_transpose(raw)
    original_size = oriented.size
    if "A" in oriented.getbands() or "transparency" in oriented.info:
        rgba = oriented.convert("RGBA")
        image = Image.new("RGB", rgba.size, "white")
        image.paste(rgba, mask=rgba.getchannel("A"))
    else:
        image = oriented.convert("RGB")
    image.thumbnail((MAX_DETECTOR_EDGE, MAX_DETECTOR_EDGE), Image.Resampling.LANCZOS)
    image.info.clear()
    return image, original_size


def valid_detection(item: DamageDetection, width: int, height: int) -> bool:
    if (
        not isinstance(item, DamageDetection) or type(item.label) is not str
        or MODEL_LABEL.fullmatch(item.label) is None
        or type(item.score) not in (int, float) or not 0 <= item.score <= 1
        or not isinstance(item.box_xyxy, (list, tuple)) or len(item.box_xyxy) != 4
        or any(type(value) not in (int, float) for value in item.box_xyxy)
        or type(width) is not int or type(height) is not int
        or not 0 < width <= MAX_DETECTOR_EDGE or not 0 < height <= MAX_DETECTOR_EDGE
    ):
        return False
    left, top, right, bottom = item.box_xyxy
    return (0 <= left < right <= width and 0 <= top < bottom <= height
            and isinstance(item.polygon_xy, (list, tuple))
            and (not item.polygon_xy or 3 <= len(item.polygon_xy) <= MAX_MASK_POINTS)
            and all(isinstance(point, (list, tuple)) and len(point) == 2
                    and all(type(value) in (float, int) for value in point)
                    and 0 <= point[0] <= width and 0 <= point[1] <= height for point in item.polygon_xy))


def detector_observations(results, model_id: str, revision: str, width: int, height: int) -> tuple[Observation, ...]:
    if not isinstance(results, (list, tuple)) or len(results) > MAX_DETECTIONS:
        raise ValueError("Invalid detector result shape or count.")
    if any(not valid_detection(item, width, height) for item in results):
        raise ValueError("Invalid detector observation.")
    ordered = sorted(results, key=lambda item: (-item.score, item.label, tuple(item.box_xyxy),
                                                tuple(map(tuple, item.polygon_xy))))
    return tuple(
        Observation(
            f"region={index}", "vehicle_detector",
            {"damage_label": item.label, "box_xyxy": list(item.box_xyxy), "model_id": model_id,
             "model_revision": revision, "image_width": width, "image_height": height,
             **({"polygon_xy": [list(point) for point in item.polygon_xy]} if item.polygon_xy else {})},
            item.score,
        )
        for index, item in enumerate(ordered, start=1)
    )


def run_detector(image: Image.Image, detector: DamageDetector | None) -> tuple:
    if detector is None:
        issue = Issue("model_unavailable", "image", "Vehicle-damage detector is unavailable.")
        return (), InferenceRun("unavailable"), (issue,)
    try:
        model_id, revision = detector.model_id, detector.revision
    except Exception:
        model_id = revision = None
    if any(type(value) is not str or MODEL_ID.fullmatch(value) is None for value in (model_id, revision)):
        issue = Issue("invalid_specialist_output", "image", "Detector identity is invalid.")
        return (), InferenceRun("invalid_output"), (issue,)

    width, height = image.size
    try:
        results = detector.predict(image)
    except DetectorUnavailable:
        issue = Issue("model_unavailable", "image", "Vehicle-damage detector is unavailable.")
        return (), InferenceRun("unavailable", model_id=model_id, revision=revision), (issue,)
    except DetectorInvalidOutput:
        issue = Issue("invalid_specialist_output", "image", "Detector returned invalid predictions.")
        return (), InferenceRun("invalid_output", model_id=model_id, revision=revision), (issue,)
    except Exception:
        issue = Issue("extraction_failed", "image", "Vehicle-damage inference failed.")
        return (), InferenceRun("inference_failed", model_id=model_id, revision=revision), (issue,)
    try:
        detections = detector_observations(results, model_id, revision, width, height)
    except (TypeError, ValueError, AttributeError):
        issue = Issue("invalid_specialist_output", "image", "Detector returned invalid predictions.")
        return (), InferenceRun("invalid_output", model_id=model_id, revision=revision), (issue,)
    return detections, InferenceRun("completed", len(detections), model_id, revision), ()


def read_image(
    content: bytes, media_type: str, allow_svg_metadata: bool = False, detector: DamageDetector | None = None,
) -> ImageRead:
    if media_type == "image/svg+xml":
        if allow_svg_metadata:
            metadata = synthetic_svg(content)
            return ImageRead(metadata=metadata.observations, issues=metadata.issues)
        return ImageRead(issues=(Issue("unsupported_format", "svg", "SVG metadata is reserved for official fixtures."),))
    if media_type not in RASTER_FORMATS:
        return ImageRead(issues=(Issue("unsupported_format", "image", "Image format is unsupported."),))
    try:
        image, (source_width, source_height) = prepare_raster(content, media_type)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        return ImageRead(
            issues=(Issue("low_quality", "image", "Raster image could not be decoded safely."),),
            inference=InferenceRun("input_rejected"),
        )

    geometry = Observation("image", "raster_preprocessing", {
        "source_width": source_width, "source_height": source_height,
        "image_width": image.width, "image_height": image.height, "color_mode": "RGB",
    }, 1.0)
    with image:
        detections, inference, issues = run_detector(image, detector)
    return ImageRead(geometry=geometry, detections=detections, issues=issues, inference=inference)


def extract_read_image(reading: ImageRead) -> SpecialistOutput:
    return SpecialistOutput(reading.findings(), reading.issues)


def extract_image(
    content: bytes, media_type: str, *, allow_svg_metadata: bool = False, detector: DamageDetector | None = None,
) -> SpecialistOutput:
    return extract_read_image(read_image(content, media_type, allow_svg_metadata, detector))
