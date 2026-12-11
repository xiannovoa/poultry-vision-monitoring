# Farm Pilot - Phase A Weight Estimator

## Objective

Estimate the weight of an individual bird from a native-scale RGB crop. Phase A uses images of birds recorded individually at Aviporto, with scale measurements as the weight reference.

## Dataset and experimental protocol

The dataset contains 293 crops from 100 birds. All crops of a bird were assigned to the same split, so images of a test bird were not used for training or validation.

| Split | Birds | Crops |
|---|---:|---:|
| Training | 70 | 208 |
| Validation | 15 | 43 |
| Test | 15 | 42 |

## Final estimator configuration

- Input: clean, native-scale RGB crops of 800 × 800 pixels, without overlays.
- Image features: a frozen ResNet-50 pretrained on ImageNet.
- Shape features: silhouette area and the lengths of the major and minor axes of an equivalent ellipse.
- Regression: a ridge head fitted on the farm data, combining the image and shape features.
- Output: one weight estimate in grams per bird. When several crops are available for the same bird, the estimator aggregates their features before prediction.

## Final test results

The comparison used the same 15 test birds. The first two rows isolate the effect of adding silhouette features to the ImageNet model. The last two rows compare manual and YOLO crops using the same fitted estimator on 42 paired frames.

| Estimator | Crops | MAE | MER |
|---|---|---:|---:|
| ResNet-50 only | Manual | 383.7 g | 19.3% |
| ResNet-50 + silhouette features | Manual | 299.7 g | 12.6% |
| ResNet-50 + silhouette features | YOLO | 301.2 g | 13.1% |

MAE is mean absolute error; MER is mean relative error. The paired evaluation reproduced all 15 original manual-crop predictions.

## Reproduction

- Weight estimation experiments: [02_resnet50_transfer.ipynb](../../notebooks/farm_pilot/weight_estimation/02_resnet50_transfer.ipynb) and [03_shape_and_weight.ipynb](../../notebooks/farm_pilot/weight_estimation/03_shape_and_weight.ipynb).
- Paired evaluation: [01_manual_vs_yolo_crops.ipynb](../../notebooks/farm_pilot/integration/01_manual_vs_yolo_crops.ipynb).
- Reusable inference code: [phase_a_weight_estimator.py](../../scripts/farm_pilot/phase_a_weight_estimator.py).

Use the team's `poultry_cv` environment or an environment with PyTorch, torchvision, OpenCV, NumPy, and Pillow. The estimator loads the pretrained ResNet-50 weights through torchvision, which may download them on the first run.

With access to the private inputs, place the fitted parameters in `data/03_final/farm_pilot_phase_a/integration_exports/phase_a_weight_estimator.npz` and the example crop in `data/03_final/farm_pilot_phase_a/recortes/P086_01.png`. Run from the repository root:

```bash
PYTHONPATH=scripts/farm_pilot python - <<'PY'
from pathlib import Path

from PIL import Image

from phase_a_weight_estimator import PhaseAWeightEstimator

phase_a = Path("data/03_final/farm_pilot_phase_a")
estimator = PhaseAWeightEstimator(
    phase_a / "integration_exports/phase_a_weight_estimator.npz"
)
with Image.open(phase_a / "recortes/P086_01.png") as crop:
    result = estimator.predict_by_animal([("P086", crop)])
print(result["P086"])
PY
```

This checks that the fitted estimator loads and accepts one crop. A result from one crop need not match the reference prediction aggregated over several crops.

## Detector integration

1. Run the [Phase B detector](phase_b_detector.md) on the full frame. Crop around each detection at the original pixel scale so the estimator receives the same 800 × 800 input format used in Phase A.
2. Pass `(id, PIL image)` pairs to `predict_by_animal`. Use a unique ID per detection for single-frame inference. Reuse an ID across crops only when they belong to the same bird.
3. Retain the frame ID, detection ID, YOLO box, and crop coordinates with each result. The estimator returns `weight_g` (or `None` if no usable silhouette was found) and counts of crops, valid masks, and masks touching the crop border.

See [End-to-End Multi-Bird Integration](end_to_end_multi_bird.md) for the adapter and its abstention rules.

## Limitations

- The weight results are based on 15 individually recorded test birds. They do not establish weight accuracy in scenes with several birds.
- The silhouette heuristic selects a bright connected component without using the YOLO box. In crowded scenes, the selected mask can belong to a neighboring bird or cover more than one bird.
- The multi-bird Phase B footage has no individual reference weights. The integrated run reports coverage and abstention for those scenes.

## Data access

The fitted Phase A parameters and the inputs needed to reproduce the farm evaluation are shared privately by the project team. The repository provides the code and experimental notebooks.
