# Phase A weight estimator - integration handoff

## What to use

- Estimator code: `scripts/farm_pilot/phase_a_weight_estimator.py`.
- Fitted parameters: `phase_a_weight_estimator.npz`, shared privately in OneDrive under `PIIA2/INTEGRACION`. Put it in `data/03_final/farm_pilot_phase_a/integration_exports/` to use the paths below.
- Detector: use the YOLO checkpoint and native-scale crop code from Iago's integration run. Ask Iago for the exact checkpoint, code revision, and inference settings if these are not already listed in the handoff.
- Environment: use the `poultry_cv` environment. Inference uses PyTorch, torchvision, OpenCV, NumPy, and Pillow. The estimator loads the pretrained ResNet-50 weights through torchvision; they may need to download on the first run.

The paired Phase A notebook, `notebooks/farm_pilot/integration/01_manual_vs_yolo_crops.ipynb`, is the reference for how to load the estimator. It reproduced all 15 original manual predictions. On 42 paired frames, manual and YOLO crops yielded MAEs of 299.7 g and 301.2 g, respectively.

## Quick check

Run from the root of the repository, using an available Phase A manual crop. This tests that the model loads and returns an estimate; a single crop is not expected to match the reference prediction aggregated over several crops.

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

## Integrating the detector and estimator

1. Run YOLO on the full frame. Crop around each detection at the **original pixel scale** into the same **800 × 800** window used in Phase A. Do not resize a detection box to fill the window. Pass the clean crop without overlays to the estimator.
2. Use a unique ID per detection for single-frame inference. Reuse an ID across crops only when those crops belong to the same bird. Pass `(id, PIL image)` pairs to `predict_by_animal` and retain the frame ID, detection ID, YOLO box, and crop coordinates with each result. `weight_g` is in grams; `None` means the estimator found no usable silhouette for that ID. The result also includes crop, valid-mask, and border-mask counts.
3. Check crowded scenes visually. The Phase A mask heuristic selects a bright connected component; it does not use the YOLO box to isolate the target and can include a neighboring bird. Start with a few frames and inspect the crop and silhouette for each prediction before processing more scenes. Keep ambiguous and clipped cases visible in the results.

The multi-bird scenes do not have measured individual weights. Report detection and estimation coverage and show representative successes and failures; do not report a weight MAE or treat the Phase A MAE as evidence of multi-bird accuracy.
