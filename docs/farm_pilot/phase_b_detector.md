# Farm Pilot - Phase B Poultry Detector

## Objective

Develop and evaluate an individual poultry detector capable of processing full-resolution farm images and generating native-scale crops for the weight estimation pipeline.

## Dataset and experimental protocol

The integrated dataset contains 71 frames and 3,558 bounding box annotations from six videos recorded during the same farm session.

A temporal split was established to reduce leakage between training and evaluation:

| Split | Videos | Frames | Annotations |
|---|---|---:|---:|
| Training | B01–B03 | 42 | 2161 |
| Validation | B04 | 10 | 543 |
| Excluded temporal gap | B05 | 8 | 431 |
| Test | B06 | 11 | 423 |

Model selection and inference threshold optimization were performed exclusively on B04. B06 was reserved for final evaluation.

## Model comparison

Three YOLO11n models were fine-tuned independently from pretrained weights.

All experiments used a maximum of 100 epochs, early stopping patience of 20 and random seed 42.

| Experiment | Image size | Batch size | Precision | Recall | mAP50 | mAP50-95 |
|---|---:|---:|---:|---:|---:|---:|
| EXP01 | 640 | 2 | 94.92% | 90.61% | 96.76% | 84.51% |
| EXP02 | 960 | 2 | 91.66% | 93.12% | 96.59% | 87.72% |
| EXP03 | 1280 | 1 | 92.91% | 93.74% | 96.63% | 88.67% |

EXP03 was selected according to its validation mAP50-95.

## Final detector configuration

- Architecture: YOLO11n.
- Experiment: `exp03_1280`.
- Input size: 1280.
- Confidence threshold: 0.50.
- NMS IoU threshold: 0.50.
- Maximum detections: 300.
- Class mapping: `0 = pollo`.
- Tiling: disabled.

Twelve confidence and NMS threshold combinations were evaluated on the validation split. The final combination was selected according to detection F1-score.

Checkpoint SHA256:

`102a0fd2c2be370dbe21e4eecb417390b7aeb357a99b09afced88cb8f1ab5298`

The checkpoint is available through the team's private shared storage and is not included in the repository.

## Final test results

Evaluation on B06, containing 11 frames and 423 annotations.

Standard AP metrics:

- mAP50: 95.29%.
- mAP50-95: 87.25%.

Fixed-threshold detection metrics:

- Precision: 93.35%.
- Recall: 92.91%.
- F1-score: 93.13%.
- True positives: 393.
- False positives: 28.
- False negatives: 30.
- Count MAE: 2.55 birds/frame.
- Count RMSE: 3.46 birds/frame.
- Count bias: -0.18 birds/frame.

## Native-scale crop generation

The crop generator extracts RGB windows of 800 × 800 pixels directly from the original frame.

Each window is centered on the YOLO bounding box. Near frame boundaries, the window is shifted inside the image without resizing or padding.

Bounding box coordinates remain in original-frame pixels. Crop metadata includes confidence, bounding box coordinates, window coordinates and boundary indicators.

## Phase A integration

The final detector was applied to 42 frames corresponding to 15 birds with measured weights.

Target detections were associated with manual crop references using center distance and visual verification.

All 42 target associations were accepted and visually reviewed. No missing or doubtful associations were reported.

The same frozen weight estimator was evaluated using manual and automatic crops.

| Method | MAE | MER |
|---|---:|---:|
| Manual crops | 299.7 g | 12.6% |
| YOLO crops | 301.2 g | 13.1% |

Automatic crop generation increased the observed MAE by only 1.5 g on this sample.

## Reproduction

- Experimental notebook: [02_yolo11n_experiments.ipynb](../../notebooks/farm_pilot/detection/02_yolo11n_experiments.ipynb).
- Crop generation: [generar_ventanas_yolo.py](../../scripts/farm_pilot/generar_ventanas_yolo.py).
- Phase A matching: [integrar_test_xian.py](../../scripts/farm_pilot/integrar_test_xian.py).

Both scripts provide a `--self-test` option. Run from the repository root:

```bash
python scripts/farm_pilot/generar_ventanas_yolo.py --self-test
python scripts/farm_pilot/integrar_test_xian.py --self-test
```

Original environment:

- Python 3.12.16.
- PyTorch 2.14.1+cu126.
- Ultralytics 8.4.224.
- NVIDIA RTX 3050 Laptop GPU, 4 GB.

## Limitations

All detection images originate from the same recording session, farm and camera. The temporal split reduces potential leakage but does not establish generalization across farms, recording sessions or independent animals.

The three experiments differ in input resolution, and EXP03 also uses a different batch size.

The Phase A comparison is limited to 15 birds and does not establish weight estimation accuracy in multi-bird scenes.

Phase B does not contain individual ground-truth weights. End-to-end evaluation on Phase B must therefore focus on detection, crop generation, estimation coverage and abstention rather than weight estimation accuracy.

## Data privacy

Farm images, individual weight records, private manifests, trained checkpoints and generated crops are stored outside the public repository.
