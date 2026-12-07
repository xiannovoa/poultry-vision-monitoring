"""Connect the Phase B YOLO detector to the frozen Phase A weight estimator.

Given a full-resolution RGB frame, the functions here run the detector once,
build native-scale 800 x 800 windows around each detection, apply conservative
abstention rules to the silhouette mask used by the estimator, and return one
result row per detection.

Conventions
-----------
* Boxes are (x0, y0, x1, y1) in pixels of the ORIGINAL frame. The origin is the
  top-left corner and x1, y1 are exclusive when slicing an image.
* Windows are 800 x 800, centred on the box, shifted inside the frame near the
  borders, and never padded or resized (same geometry as
  ``generar_ventanas_yolo.py``).
* The estimator and its mask heuristic are used unchanged. The abstention rules
  below live in this adapter and are initial demo rules, not calibrated
  thresholds.

Run ``python end_to_end_multi_bird.py --self-test`` for checks that need
neither the model weights nor the farm data.
"""

from __future__ import annotations

import csv
import hashlib
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

from generar_ventanas_yolo import SIDE as WINDOW_SIDE  # noqa: E402
from generar_ventanas_yolo import metadata as window_metadata  # noqa: E402

DOCUMENTED_CHECKPOINT_SHA256 = (
    "102a0fd2c2be370dbe21e4eecb417390b7aeb357a99b09afced88cb8f1ab5298"
)

# Abstention reasons.
NO_VALID_MASK = "no_valid_mask"
MASK_TOUCHES_CROP_BORDER = "mask_touches_crop_border"
BOX_NOT_IN_WINDOW = "box_not_in_window"
BOX_NEAR_FRAME_EDGE = "box_near_frame_edge"
MASK_TARGET_MISMATCH = "mask_target_mismatch"
AMBIGUOUS_MASK = "ambiguous_mask"

# Crop and estimation failure reasons.
FRAME_SMALLER_THAN_WINDOW = "frame_smaller_than_window"
INVALID_BOX = "invalid_box"
ESTIMATOR_RETURNED_NONE = "estimator_returned_none"
NON_FINITE_ESTIMATE = "non_finite_estimate"
NON_POSITIVE_ESTIMATE = "non_positive_estimate"

DETECTION_FIELDS = [
    "frame_id", "frame_file", "frame_width", "frame_height",
    "detection_id", "detection_index", "confidence",
    "box_x0", "box_y0", "box_x1", "box_y1",
    "window_x0", "window_y0", "window_side",
    "box_in_window_x0", "box_in_window_y0", "box_in_window_x1", "box_in_window_y1",
    "window_shifted", "box_near_frame_edge",
    "mask_area_px", "mask_touches_crop_border", "mask_in_box_fraction",
    "mask_centroid_in_box", "n_neighbour_boxes_in_window",
    "max_neighbour_mask_fraction", "neighbour_with_max_fraction",
    "status", "reason", "predicted_weight_g", "invalid_raw_value",
]

FRAME_FIELDS = [
    "frame_id", "frame_file", "frame_width", "frame_height", "frame_status",
    "n_detections", "n_estimated", "n_abstained", "n_crop_error",
    "n_no_estimate", "n_invalid_estimate", "n_estimation_error", "error",
]


@dataclass(frozen=True)
class DetectorConfig:
    """Inference settings. Defaults are the final detector settings in
    docs/farm_pilot/phase_b_detector.md; ``device`` is chosen at run time."""

    imgsz: int = 1280
    conf: float = 0.50
    iou: float = 0.50
    max_det: int = 300
    device: str = "cpu"


@dataclass(frozen=True)
class AbstentionRules:
    """Initial abstention rules for the demo, not calibrated thresholds."""

    frame_edge_px: float = 5.0
    min_mask_in_box_fraction: float = 0.80
    max_neighbour_mask_fraction: float = 0.30


def sha256_file(path, chunk_size=1 << 20):
    digest = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_device(preferred="auto"):
    """Return a detector device string: ``"0"`` for the first GPU, else ``"cpu"``."""
    if preferred != "auto":
        return str(preferred)
    try:
        import torch

        return "0" if torch.cuda.is_available() else "cpu"
    except ImportError:
        return "cpu"


def environment_report(device):
    """Return the effective versions of the libraries the pipeline uses."""
    import importlib
    import platform

    report = {"python": platform.python_version(), "detector_device": str(device)}
    for name in ("torch", "torchvision", "cv2", "ultralytics", "numpy", "PIL"):
        try:
            report[name] = importlib.import_module(name).__version__
        except Exception:  # noqa: BLE001 - report any import problem as text
            report[name] = "not available"
    try:
        import torch

        report["cuda_available"] = bool(torch.cuda.is_available())
        if torch.cuda.is_available():
            report["gpu"] = torch.cuda.get_device_name(0)
    except ImportError:
        pass
    return report


def load_detector(weights_path, expected_sha256=DOCUMENTED_CHECKPOINT_SHA256):
    """Load the detector once and verify the checkpoint and the class map."""
    digest = sha256_file(weights_path)
    if expected_sha256 and digest != expected_sha256:
        raise ValueError(
            "Checkpoint SHA-256 does not match the documented final detector: "
            f"{digest} != {expected_sha256}"
        )
    from ultralytics import YOLO

    model = YOLO(str(weights_path))
    names = dict(model.names)
    if len(names) != 1 or str(names[0]).lower() != "pollo":
        raise ValueError(f"Expected a single class 'pollo' as id 0, got {names}")
    return model, digest


def load_estimator(parameters_path):
    """Load the frozen Phase A estimator (downloads ResNet-50 weights if needed)."""
    from phase_a_weight_estimator import PhaseAWeightEstimator

    return PhaseAWeightEstimator(parameters_path)


def compute_mask(crop_rgb):
    """Return the exact silhouette mask the estimator uses for an RGB array."""
    from phase_a_weight_estimator import silhouette_mask_v2

    return silhouette_mask_v2(np.asarray(crop_rgb))


def _device_arg(device):
    return int(device) if str(device).isdigit() else device


def detect_frame(model, rgb, config):
    """Run the detector once on a full-resolution RGB array.

    Returns a list of dicts with ``confidence`` and ``box`` = (x0, y0, x1, y1) in
    original-frame pixels, in the order the detector returns them.
    """
    height, width = rgb.shape[:2]
    # Ultralytics expects BGR for numpy sources; the RGB frame itself stays untouched.
    bgr = np.ascontiguousarray(rgb[:, :, ::-1])
    result = model.predict(
        source=bgr, imgsz=config.imgsz, conf=config.conf, iou=config.iou,
        max_det=config.max_det, device=_device_arg(config.device),
        verbose=False, save=False,
    )[0]
    if tuple(result.orig_shape) != (height, width):
        raise RuntimeError("Detector coordinates do not refer to the original frame.")
    boxes = result.boxes.xyxy.cpu().numpy()
    scores = result.boxes.conf.cpu().numpy()
    classes = result.boxes.cls.cpu().numpy()
    return [
        {"confidence": float(score), "box": tuple(float(v) for v in box)}
        for box, score, klass in zip(boxes, scores, classes)
        if int(klass) == 0 and float(score) >= config.conf
    ]


def project_box(box, window_x0, window_y0):
    """Express a frame box in window coordinates."""
    x0, y0, x1, y1 = box
    return (x0 - window_x0, y0 - window_y0, x1 - window_x0, y1 - window_y0)


def _fraction_in_box(xs, ys, box):
    """Fraction of pixels (by pixel centre) that fall inside ``box``."""
    bx0, by0, bx1, by1 = box
    cx, cy = xs + 0.5, ys + 0.5
    return float(((cx >= bx0) & (cx < bx1) & (cy >= by0) & (cy < by1)).mean())


def check_mask(mask, box_in_window, neighbour_boxes, near_frame_edge, rules,
               window_side=WINDOW_SIDE):
    """Apply the abstention rules to the silhouette mask of one window.

    ``neighbour_boxes`` maps detection IDs to boxes already projected into the
    window. Every fraction is measured over the mask area, not the box area.
    Returns ``reasons`` (all that apply, possibly empty) and the metrics used.
    """
    reasons = []
    metrics = {
        "mask_area_px": int(mask.sum()),
        "mask_touches_crop_border": "",
        "mask_in_box_fraction": "",
        "mask_centroid_in_box": "",
        "max_neighbour_mask_fraction": "",
        "neighbour_with_max_fraction": "",
    }
    bx0, by0, bx1, by1 = box_in_window
    if bx0 < 0 or by0 < 0 or bx1 > window_side or by1 > window_side:
        reasons.append(BOX_NOT_IN_WINDOW)
    if near_frame_edge:
        reasons.append(BOX_NEAR_FRAME_EDGE)

    ys, xs = np.nonzero(mask)
    if xs.size == 0:
        reasons.insert(0, NO_VALID_MASK)
        return {"reasons": reasons, "metrics": metrics}

    touches = bool(mask[0, :].any() or mask[-1, :].any()
                   or mask[:, 0].any() or mask[:, -1].any())
    metrics["mask_touches_crop_border"] = touches
    if touches:
        reasons.append(MASK_TOUCHES_CROP_BORDER)

    centroid_x, centroid_y = float((xs + 0.5).mean()), float((ys + 0.5).mean())
    centroid_in_box = bx0 <= centroid_x < bx1 and by0 <= centroid_y < by1
    in_box = _fraction_in_box(xs, ys, box_in_window)
    metrics["mask_centroid_in_box"] = bool(centroid_in_box)
    metrics["mask_in_box_fraction"] = round(in_box, 4)
    if not centroid_in_box or in_box < rules.min_mask_in_box_fraction:
        reasons.append(MASK_TARGET_MISMATCH)

    best_id, best_fraction = "", 0.0
    for neighbour_id, box in neighbour_boxes.items():
        fraction = _fraction_in_box(xs, ys, box)
        if fraction > best_fraction:
            best_id, best_fraction = neighbour_id, fraction
    metrics["max_neighbour_mask_fraction"] = round(best_fraction, 4)
    metrics["neighbour_with_max_fraction"] = best_id
    if best_fraction >= rules.max_neighbour_mask_fraction:
        reasons.append(AMBIGUOUS_MASK)
    return {"reasons": reasons, "metrics": metrics}


def _intersects_window(box, window_side=WINDOW_SIDE):
    x0, y0, x1, y1 = box
    return x0 < window_side and y0 < window_side and x1 > 0 and y1 > 0


def _empty_row(frame_id, frame_file, width, height, index):
    row = dict.fromkeys(DETECTION_FIELDS, "")
    row.update(
        frame_id=frame_id, frame_file=frame_file, frame_width=width,
        frame_height=height, detection_id=f"{frame_id}_d{index:04d}",
        detection_index=index,
    )
    return row


def process_frame(frame_id, frame_file, image, detector, estimator, config, rules,
                  mask_fn=compute_mask, batch_size=8):
    """Detect, crop, check and estimate for one PIL RGB frame.

    Returns ``(frame_row, detection_rows)``. Frames without detections still get
    a frame row, and every detection gets a row with its status and reason.
    """
    width, height = image.size
    frame_row = dict.fromkeys(FRAME_FIELDS, "")
    frame_row.update(frame_id=frame_id, frame_file=frame_file, frame_width=width,
                     frame_height=height, error="")
    counts = dict.fromkeys(
        ("n_estimated", "n_abstained", "n_crop_error", "n_no_estimate",
         "n_invalid_estimate", "n_estimation_error"), 0)

    try:
        detections = detect_frame(detector, np.asarray(image), config)
    except Exception as exc:  # noqa: BLE001 - keep the frame visible with its error
        frame_row.update(frame_status="detector_error", n_detections=0, **counts,
                         error=f"{type(exc).__name__}: {exc}")
        return frame_row, []

    rows = []
    for index, det in enumerate(detections, start=1):
        row = _empty_row(frame_id, frame_file, width, height, index)
        x0, y0, x1, y1 = det["box"]
        row.update(confidence=round(det["confidence"], 6), box_x0=x0, box_y0=y0,
                   box_x1=x1, box_y1=y1)
        rows.append(row)

    prepared = {}
    for row, det in zip(rows, detections):
        try:
            if width < WINDOW_SIDE or height < WINDOW_SIDE:
                raise ValueError(FRAME_SMALLER_THAN_WINDOW)
            meta = window_metadata(det["box"], width, height)
        except ValueError as exc:
            reason = FRAME_SMALLER_THAN_WINDOW if FRAME_SMALLER_THAN_WINDOW in str(exc) else INVALID_BOX
            row.update(status="crop_error", reason=reason)
            continue
        wx, wy = meta["win_x0"], meta["win_y0"]
        box_in_window = project_box(det["box"], wx, wy)
        near_edge = min(det["box"][0], det["box"][1],
                        width - det["box"][2], height - det["box"][3]) <= rules.frame_edge_px
        row.update(
            window_x0=wx, window_y0=wy, window_side=meta["win_side"],
            box_in_window_x0=box_in_window[0], box_in_window_y0=box_in_window[1],
            box_in_window_x1=box_in_window[2], box_in_window_y1=box_in_window[3],
            window_shifted=bool(meta["ventana_desplazada"]),
            box_near_frame_edge=bool(near_edge),
        )
        prepared[row["detection_id"]] = (row, wx, wy, box_in_window, near_edge, det["box"])

    pending = []
    for detection_id, (row, wx, wy, box_in_window, near_edge, _) in prepared.items():
        crop = image.crop((wx, wy, wx + WINDOW_SIDE, wy + WINDOW_SIDE))
        if crop.size != (WINDOW_SIDE, WINDOW_SIDE) or crop.mode != "RGB":
            row.update(status="crop_error", reason="crop_failed")
            continue
        neighbours = {}
        for other_id, (*_, other_frame_box) in prepared.items():
            if other_id == detection_id:
                continue
            other_box = project_box(other_frame_box, wx, wy)
            if _intersects_window(other_box):
                neighbours[other_id] = other_box
        row["n_neighbour_boxes_in_window"] = len(neighbours)
        checked = check_mask(mask_fn(np.asarray(crop)), box_in_window, neighbours,
                             near_edge, rules)
        row.update(checked["metrics"])
        if checked["reasons"]:
            row.update(status="abstained", reason=";".join(checked["reasons"]))
        else:
            pending.append((detection_id, crop))

    if pending:
        by_id = {row["detection_id"]: row for row in rows}
        try:
            results = estimator.predict_by_animal(iter(pending), batch_size=batch_size)
            if set(results) != {item[0] for item in pending}:
                raise RuntimeError("Estimator did not return one result per detection.")
        except Exception as exc:  # noqa: BLE001
            for detection_id, _ in pending:
                by_id[detection_id].update(status="estimation_error",
                                           reason=type(exc).__name__)
            frame_row["error"] = f"{type(exc).__name__}: {exc}"
            results = {}
        for detection_id, result in results.items():
            row, weight = by_id[detection_id], result["weight_g"]
            if weight is None:
                row.update(status="no_estimate", reason=ESTIMATOR_RETURNED_NONE)
            elif not math.isfinite(weight):
                row.update(status="invalid_estimate", reason=NON_FINITE_ESTIMATE,
                           invalid_raw_value=str(weight))
            elif weight <= 0:
                row.update(status="invalid_estimate", reason=NON_POSITIVE_ESTIMATE,
                           invalid_raw_value=repr(weight))
            else:
                row.update(status="estimated", predicted_weight_g=round(weight, 3))

    for row in rows:
        key = {"estimated": "n_estimated", "abstained": "n_abstained",
               "crop_error": "n_crop_error", "no_estimate": "n_no_estimate",
               "invalid_estimate": "n_invalid_estimate",
               "estimation_error": "n_estimation_error"}[row["status"]]
        counts[key] += 1
    frame_row.update(frame_status="ok" if rows else "no_detections",
                     n_detections=len(rows), **counts)
    return frame_row, rows


def read_frame_error_row(frame_id, frame_file, error):
    """Frame row for a file that could not be read."""
    row = dict.fromkeys(FRAME_FIELDS, "")
    row.update(frame_id=frame_id, frame_file=frame_file, frame_status="read_error",
               n_detections=0, n_estimated=0, n_abstained=0, n_crop_error=0,
               n_no_estimate=0, n_invalid_estimate=0, n_estimation_error=0,
               error=error)
    return row


def write_csv(path, rows, fields, overwrite=False):
    """Write rows with a fixed header. Refuses to replace a file by default."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w" if overwrite else "x", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _self_test():
    from PIL import Image

    rules = AbstentionRules()

    def blob(x0, y0, x1, y1):
        mask = np.zeros((800, 800), dtype=bool)
        mask[y0:y1, x0:x1] = True
        return mask

    # Clean case: blob inside its box, no neighbours.
    ok = check_mask(blob(300, 300, 500, 500), (280, 280, 520, 520), {}, False, rules)
    assert ok["reasons"] == [], ok
    # Empty mask keeps the box-based reasons.
    empty = check_mask(np.zeros((800, 800), bool), (280, 280, 520, 520), {}, True, rules)
    assert empty["reasons"] == [NO_VALID_MASK, BOX_NEAR_FRAME_EDGE], empty
    # Mask touching the crop border and box outside the window.
    cut = check_mask(blob(0, 300, 200, 500), (-40, 280, 220, 520), {}, False, rules)
    assert MASK_TOUCHES_CROP_BORDER in cut["reasons"] and BOX_NOT_IN_WINDOW in cut["reasons"], cut
    # Mask belongs to somewhere else: centroid outside the target box.
    mismatch = check_mask(blob(600, 300, 700, 400), (280, 280, 520, 520), {}, False, rules)
    assert MASK_TARGET_MISMATCH in mismatch["reasons"], mismatch
    # 70 % of the mask inside the box: below the 80 % rule although centroid is inside.
    partial = check_mask(blob(300, 300, 400, 400), (280, 280, 370, 520), {}, False, rules)
    assert MASK_TARGET_MISMATCH in partial["reasons"], partial
    # Neighbour box holds 40 % of the mask: ambiguous. 20 %: fine.
    amb = check_mask(blob(300, 300, 400, 400), (250, 250, 450, 450),
                     {"n1": (300, 300, 340, 400)}, False, rules)
    assert AMBIGUOUS_MASK in amb["reasons"], amb
    assert amb["metrics"]["max_neighbour_mask_fraction"] == 0.4
    fine = check_mask(blob(300, 300, 400, 400), (250, 250, 450, 450),
                      {"n1": (300, 300, 320, 400)}, False, rules)
    assert AMBIGUOUS_MASK not in fine["reasons"], fine
    # Several reasons are all kept.
    many = check_mask(blob(0, 0, 100, 100), (400, 400, 500, 500), {}, True, rules)
    assert {MASK_TARGET_MISMATCH, MASK_TOUCHES_CROP_BORDER, BOX_NEAR_FRAME_EDGE} <= set(many["reasons"])

    class FakeBoxes:
        def __init__(self, xyxy, conf):
            self.xyxy, self.conf = _Tensor(np.array(xyxy, float)), _Tensor(np.array(conf, float))
            self.cls = _Tensor(np.zeros(len(conf)))

    class _Tensor:
        def __init__(self, a):
            self.a = a

        def cpu(self):
            return self

        def numpy(self):
            return self.a

    class FakeResult:
        def __init__(self, shape, boxes):
            self.orig_shape, self.boxes = shape, boxes

    class FakeDetector:
        def predict(self, source, **kwargs):
            assert tuple(source[0, 0]) == (0, 0, 255), "detector source must be BGR"
            h, w = source.shape[:2]
            return [FakeResult((h, w), FakeBoxes(
                [[1500, 800, 1900, 1200], [2, 700, 300, 1000], [3000, 1000, 3300, 1300]],
                [0.9, 0.8, 0.7]))]

    class FakeEstimator:
        def predict_by_animal(self, crops, batch_size=8):
            out = {}
            for key, image in crops:
                assert image.size == (800, 800)
                out[key] = {"weight_g": 2500.0, "n_crops": 1, "n_valid_masks": 1, "n_border_masks": 0}
            return out

    frame = Image.new("RGB", (3840, 2160), (255, 0, 0))
    pixels = frame.load()
    for x0, y0, x1, y1 in ((1500, 800, 1900, 1200), (2, 700, 300, 1000), (3000, 1000, 3300, 1300)):
        for x in range(x0, x1):
            for y in range(y0, y1):
                pixels[x, y] = (250, 250, 250)

    def simple_mask(crop):
        return np.asarray(crop)[:, :, 1] > 200

    frame_row, rows = process_frame("F1", "F1.png", frame, FakeDetector(), FakeEstimator(),
                                    DetectorConfig(), rules, mask_fn=simple_mask)
    assert frame_row["frame_status"] == "ok" and frame_row["n_detections"] == 3
    statuses = [r["status"] for r in rows]
    assert statuses == ["estimated", "abstained", "estimated"], statuses
    assert rows[1]["window_shifted"] is True and rows[0]["window_shifted"] is False
    assert (rows[0]["window_x0"], rows[0]["window_y0"]) == (1300, 600)
    assert rows[0]["predicted_weight_g"] == 2500.0 and rows[1]["predicted_weight_g"] == ""
    assert all(r["detection_id"] == f"F1_d{r['detection_index']:04d}" for r in rows)
    assert frame_row["n_estimated"] == 2 and frame_row["n_abstained"] == 1

    class NoDetections(FakeDetector):
        def predict(self, source, **kwargs):
            h, w = source.shape[:2]
            return [FakeResult((h, w), FakeBoxes(np.zeros((0, 4)), []))]

    empty_frame, empty_rows = process_frame("F2", "F2.png", frame, NoDetections(), FakeEstimator(),
                                            DetectorConfig(), rules, mask_fn=simple_mask)
    assert empty_frame["frame_status"] == "no_detections" and empty_rows == []

    class Broken(FakeDetector):
        def predict(self, source, **kwargs):
            raise RuntimeError("boom")

    broken, _ = process_frame("F3", "F3.png", frame, Broken(), FakeEstimator(),
                              DetectorConfig(), rules, mask_fn=simple_mask)
    assert broken["frame_status"] == "detector_error" and "boom" in broken["error"]

    class BadEstimator:
        def __init__(self, value):
            self.value = value

        def predict_by_animal(self, crops, batch_size=8):
            return {key: {"weight_g": self.value} for key, _ in crops}

    for value, status in ((None, "no_estimate"), (float("nan"), "invalid_estimate"),
                          (-5.0, "invalid_estimate"), (float("inf"), "invalid_estimate")):
        _, bad_rows = process_frame("F4", "F4.png", frame, FakeDetector(), BadEstimator(value),
                                    DetectorConfig(), rules, mask_fn=simple_mask)
        assert bad_rows[0]["status"] == status and bad_rows[0]["predicted_weight_g"] == "", bad_rows[0]

    print("END-TO-END ADAPTER SELF-TEST PASSED")


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        _self_test()
    else:
        print(__doc__)
