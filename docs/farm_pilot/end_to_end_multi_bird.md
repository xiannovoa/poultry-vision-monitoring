# Farm Pilot — End-to-end multi-bird integration

## What it does

`notebooks/farm_pilot/integration/02_end_to_end_multi_bird.ipynb` runs the final Phase B YOLO11n detector on full-resolution frames with several birds, builds the native-scale 800 × 800 windows used in Phase A, and passes each window to the frozen Phase A weight estimator. It reports detection and estimation coverage, the detections where the system abstains, and the failures that are visible in the images.

Reusable code is in `scripts/farm_pilot/end_to_end_multi_bird.py`. It reuses the window geometry of `scripts/farm_pilot/generar_ventanas_yolo.py` and the mask of `scripts/farm_pilot/phase_a_weight_estimator.py`. Neither file is modified.

Phase B has no individually measured weights. The notebook does not report a weight error for Phase B, and its estimates are model outputs, not weights.

## Private inputs

Nothing below is stored in the repository. Place the files under `data/` (ignored by Git) or point the environment variables to them.

| File | Default location | Environment variable |
|---|---|---|
| Estimator parameters | `data/03_final/farm_pilot_phase_a/integration_exports/phase_a_weight_estimator.npz` | `POULTRY_ESTIMATOR_NPZ` |
| Final detector checkpoint | `data/03_final/farm_pilot_phase_b/detector/best.pt` | `POULTRY_DETECTOR_WEIGHTS` |
| Phase B frames and annotations | `data/03_final/farm_pilot_phase_b/farm_pilot_phase_b_integrated_v2.zip` | `POULTRY_PHASE_B_ARCHIVE` |
| Phase A example crop (regression check) | `data/03_final/farm_pilot_phase_a/recortes/P086_01.png` | `POULTRY_PHASE_A_EXAMPLE_CROP` |
| Outputs | `data/02_work/farm_pilot/integration/multi_bird/` | `POULTRY_MULTI_BIRD_OUTPUT` |

The checkpoint is identified by its SHA-256 (`102a0fd2c2be370dbe21e4eecb417390b7aeb357a99b09afced88cb8f1ab5298`, see `phase_b_detector.md`), not by its file name. The notebook stops if the hash does not match.

## Detector settings

YOLO11n `exp03_1280`, `imgsz` 1280, confidence 0.50, NMS IoU 0.50, `max_det` 300, class 0 = `pollo`, no tiling. Boxes are returned in pixels of the original frame as `(x0, y0, x1, y1)` with the origin at the top left and the end exclusive when slicing.

## Abstention rules

The estimator is frozen. Its mask heuristic selects a bright connected region and does not use the YOLO box, so in a crowded window the mask can belong to a neighbour or span two birds. The adapter inspects the same mask (`silhouette_mask_v2`) and leaves the weight empty when any of these signals appears. All reasons that apply are recorded.

| Reason | Signal |
|---|---|
| `no_valid_mask` | The mask is empty. |
| `mask_touches_crop_border` | The mask touches the border of the 800 × 800 window. |
| `box_not_in_window` | The box is not contained in the window. |
| `box_near_frame_edge` | The box is within 5 px of the frame border. |
| `mask_target_mismatch` | The mask centroid is outside the target box, or less than 80 % of the mask pixels are inside it. |
| `ambiguous_mask` | A neighbouring detection box contains 30 % or more of the mask pixels. |

Fractions are measured over the mask area. These are initial demo rules, not calibrated thresholds, and they are declared together in the notebook configuration. A mask that passes them can still be wrong. A box near the frame border is a signal of possible truncation, not a label saying that the animal is cut. Box overlap is a signal of confusion, not a measured occlusion.

## Outputs

Written outside Git and never overwritten unless `OVERWRITE_OUTPUTS = True`:

- `frame_summary.csv`: one row per frame, including frames without detections and frames with read or detector errors.
- `detection_results.csv`: one row per detection with IDs, confidence, box, window, `window_shifted`, quality signals, `status`, `reason` and `predicted_weight_g` (empty for rejected detections).
- `run_summary.json`: environment versions, checkpoint hash, settings and counts.

A detection ID (`<frame_id>_d<index>`) identifies one observation in one frame, not one bird across a video. There is no temporal tracking.

## Checks that need no private data

```bash
python scripts/farm_pilot/end_to_end_multi_bird.py --self-test
python scripts/farm_pilot/generar_ventanas_yolo.py --self-test
```

The first covers the abstention rules, the BGR hand-off to the detector, window bookkeeping and the handling of frames without detections, detector errors and invalid estimates, using fake models.

## Limitations

- Phase B has no measured weights, so coverage and abstention are described but accuracy is not.
- Rates are shares of detections, not shares of real birds weighed. Birds the detector misses are not in the tables.
- Each detection is estimated from one crop. Phase A predictions could be aggregated over several crops of one bird.
- All frames come from one recording session, farm and camera.
- No position-dependent correction is applied, because none has been validated.
