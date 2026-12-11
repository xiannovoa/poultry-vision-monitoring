# Farm Pilot - End-to-End Multi-Bird Integration

## Objective

Run the [Phase B detector](phase_b_detector.md) and the frozen [Phase A weight estimator](phase_a_weight_estimator.md) together on full-resolution farm frames containing several birds. The integration measures how often the system produces an estimate and records why it abstains. Phase B has no measured individual weights, so this run does not measure weight error.

## Pipeline

1. Run the detector once per full-resolution RGB frame.
2. Build an 800 × 800 native-scale crop around each detection using the [YOLO crop geometry](../../scripts/farm_pilot/generar_ventanas_yolo.py).
3. Inspect the mask produced by the Phase A silhouette heuristic. Reject empty, truncated, or ambiguous cases according to the rules below.
4. Return a weight estimate in grams or an abstention for each detection, with its coordinates and status.

## Final detector configuration

- Model: YOLO11n, experiment `exp03_1280`.
- Image size: `imgsz=1280`.
- Confidence threshold: 0.50; NMS IoU threshold: 0.50.
- Maximum detections: 300; tiling disabled.
- Class mapping: `0 = pollo`.

Boxes are `(x0, y0, x1, y1)` in pixels of the original frame, with the origin at the top left and the upper bounds exclusive when slicing. The notebook verifies the detector checkpoint against the SHA-256 documented in [Phase B Poultry Detector](phase_b_detector.md) and stops if it does not match.

## Abstention rules

The frozen estimator's `silhouette_mask_v2` selects a bright connected region without using the YOLO box. The adapter checks whether the selected mask can reasonably be assigned to the target detection. If any of the following signals is present, the weight is left blank and all applicable reasons are recorded.

| Reason | Signal |
|---|---|
| `no_valid_mask` | The mask is empty. |
| `mask_touches_crop_border` | The mask touches the border of the 800 × 800 crop. |
| `box_not_in_window` | The target box is not contained in the crop. |
| `box_near_frame_edge` | The box is within 5 px of the original frame border. |
| `mask_target_mismatch` | The mask centroid is outside the target box, or less than 80% of the mask pixels fall inside it. |
| `ambiguous_mask` | A neighboring detection box contains 30% or more of the mask pixels. |

Percentages use the total mask area as the denominator. The thresholds are configured in the notebook and were not calibrated as guarantees of prediction quality.

## Final test results

The integrated run reported in the project presentation used the 11 frames in the documented Phase B test block (B06).

| Result | Count |
|---|---:|
| Detections returned by the detector | 421 |
| Detections with a weight estimate | 60 (14.3%) |
| Detections where the system abstained | 361 (85.7%) |

Coverage is calculated over detections, so it excludes birds missed by the detector. These counts do not measure weight accuracy or how many distinct birds were weighed.

## Reproduction

- Integrated evaluation: [02_end_to_end_multi_bird.ipynb](../../notebooks/farm_pilot/integration/02_end_to_end_multi_bird.ipynb).
- Reusable adapter: [end_to_end_multi_bird.py](../../scripts/farm_pilot/end_to_end_multi_bird.py).

Place the input files under the default `data/` paths or point the corresponding environment variables to them.

| File | Default location | Environment variable |
|---|---|---|
| Fitted estimator parameters | `data/03_final/farm_pilot_phase_a/integration_exports/phase_a_weight_estimator.npz` | `POULTRY_ESTIMATOR_NPZ` |
| Final detector checkpoint | `data/03_final/farm_pilot_phase_b/detector/best.pt` | `POULTRY_DETECTOR_WEIGHTS` |
| Phase B frames and annotations | `data/03_final/farm_pilot_phase_b/farm_pilot_phase_b_integrated_v2.zip` | `POULTRY_PHASE_B_ARCHIVE` |
| Phase A example crop (regression check) | `data/03_final/farm_pilot_phase_a/recortes/P086_01.png` | `POULTRY_PHASE_A_EXAMPLE_CROP` |
| Output directory | `data/02_work/farm_pilot/integration/multi_bird/` | `POULTRY_MULTI_BIRD_OUTPUT` |

The following checks run from the repository root without farm data or fitted checkpoints:

```bash
python scripts/farm_pilot/end_to_end_multi_bird.py --self-test
python scripts/farm_pilot/generar_ventanas_yolo.py --self-test
```

The adapter self-test uses test doubles for the models and checks the abstention rules, RGB-to-BGR conversion before detection, crop bookkeeping, and the handling of empty detections, detector errors, and invalid estimates.

## Outputs

Results are written under the output directory and are overwritten only when `OVERWRITE_OUTPUTS = True`:

- `frame_summary.csv`: one row per frame, including frames with no detections and frames with read or detector errors.
- `detection_results.csv`: one row per detection with IDs, confidence, box, crop coordinates, `window_shifted`, quality signals, `status`, `reason`, and `predicted_weight_g` (blank on abstention).
- `run_summary.json`: environment versions, checkpoint hash, inference settings, and counts.

A detection ID (`<frame_id>_d<index>`) identifies one observation in one frame. The adapter does not track birds across frames.

## Limitations

- All Phase B frames come from one recording session, farm, and camera. Each detection produces at most one estimate from one crop.
- A mask that passes the checks can still be wrong. A box near a frame edge indicates possible truncation; box overlap indicates possible ambiguity.
- No position-dependent correction has been validated or applied.
- The Phase A weight error, including the 301.2 g MAE for YOLO crops, must not be extrapolated to multi-bird Phase B footage.

## Data access

The farm inputs and fitted checkpoints listed above are shared privately by the project team. The default `data/` paths are ignored by Git.
