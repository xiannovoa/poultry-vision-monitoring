# Poultry Vision Monitoring

A university–industry computer vision project developed at the **Universidade de Santiago de Compostela (USC)** in collaboration with **Balidea** and **Aviporto**. It began with a technical feasibility study using public data and grew into a poultry weight estimation pilot at an Aviporto farm.

**Data access.** The repository contains code, notebooks, and documentation. The datasets prepared for the project are not bundled here. The full Aviporto datasets, individual scale records, and fitted pilot checkpoints are private. The images below are illustrative examples from the pilot. PIIA1 used public source datasets, documented in the links below.

## PIIA1 · Technical feasibility with public data

The first phase explored whether images could provide useful signals for two poultry monitoring tasks. The notebooks and dataset preparation scripts for both lines are kept in the repository.

- **Weight estimation.** Given a crop of a single bird and its measured weight, we tested whether a vision model could estimate weight from the image. A ResNet-50 experiment reached **38.8 g mean absolute error (MAE)** and **10.1% mean relative error (MER)** on its public-data validation split. See the [weight estimation notebooks](notebooks/weight_estimation), [ResNet-50 experiment](notebooks/weight_estimation/06_weight_estimation_resnet50.ipynb), and [dataset preparation notes](docs/weight_datasets.md).
- **Disease classification from fecal images.** We built a separate hierarchical image classifier to distinguish healthy samples from those associated with specific diseases. The final pipeline reached **0.97 macro F1 on its internal test set** and **0.21 on a curated external benchmark**, revealing a generalization gap. See the [final pipeline](notebooks/disease_detection/poultry_feces_classification_final_pipeline.ipynb) and [dataset preparation notes](docs/disease_datasets.md). This line was separate from the Aviporto weight estimation pilot.

## PIIA2 · From public data to a farm pilot

At Aviporto, the camera captured **several birds in each frame**. The weight model from PIIA1 expected a crop of a single bird and underestimated weights when applied directly to farm data. We collected two datasets and built a two-module system: a detector to locate birds and generate crops, and an estimator to predict the weight of an individual bird.

| Farm dataset | Capture and evaluation |
|---|---|
| **Phase A · Individual birds** | 100 birds recorded individually with scale measurements and 293 image crops. Training, validation, and test splits were assigned by bird. |
| **Phase B · Multi-bird scenes** | 71 frames with 3,558 bounding-box annotations. The detector was evaluated on a held-out block of video. |

![Aviporto camera frame with red bounding-box annotations around multiple birds](images/grounding_dino.png)

*Grounding DINO-assisted annotation of a Phase B frame at Aviporto. The team reviewed and corrected the annotations before training the YOLO detector.*

### Two-module architecture

```mermaid
flowchart LR
    frame["Farm frame"] --> detector["1. YOLO11n detector"]
    detector --> crop["Native-scale crop + quality checks"]
    crop -->|"Usable silhouette"| estimator["2. ResNet-50 + shape estimator"]
    estimator --> weight["Estimated weight (g)"]
    crop -->|"Failed quality checks"| skip["No estimate"]
```

The integration uses native-scale 800 × 800 crops. It leaves the weight blank when the crop or the silhouette does not pass its quality checks.

### Example output

![Crop of a bird in a crowded scene with its selected detection outlined in green, its silhouette in cyan, and a model estimate of 1,879 grams](images/end_to_end_estimation.png)

*One detection from the multi-bird test footage. The green box is the target detection, the cyan overlay is the extracted silhouette, and **1,879 g** is the model estimate.*

### Pilot results

| Evaluation | Result | Scope |
|---|---|---|
| [Phase A weight estimator](docs/farm_pilot/phase_a_weight_estimator.md) | Adding silhouette features reduced MAE from **383.7 g to 299.7 g**. | Same 15 test birds with scale measurements and manual crops. |
| [Manual vs. YOLO crops](notebooks/farm_pilot/integration/01_manual_vs_yolo_crops.ipynb) | **299.7 g vs. 301.2 g MAE**, respectively. | Same fitted estimator on 42 paired frames from those 15 birds. |
| [Phase B poultry detector](docs/farm_pilot/phase_b_detector.md) | **95.29% mAP@50**. | Held-out test block of 11 frames. |
| [End-to-end multi-bird integration](docs/farm_pilot/end_to_end_multi_bird.md) | **60 estimates from 421 detections (14.3% coverage)**. | No individual reference weights were available in these scenes, so weight error could not be measured. |

The pilot used footage from one farm, one camera, and one recording session. Follow-up work would need to validate weight estimates in crowded frames against scale measurements and check how well the system tracks the average weight of the flock.

## Explore the repository

| Start here | What you will find |
|---|---|
| [PIIA2 notebooks](notebooks/farm_pilot) and [scripts](scripts/farm_pilot) | Detector experiments, weight estimation, and integration on farm data. |
| [PIIA2 technical documentation](docs/farm_pilot) | Evaluation protocols, configurations, limitations, and instructions for reproducing the experiments. |
| [PIIA1 weight notebooks](notebooks/weight_estimation) and [disease notebooks](notebooks/disease_detection) | The public-data feasibility experiments and the separate fecal-image classification pipeline. |
| [PIIA1 dataset scripts: weight](scripts/weight_datasets) and [disease](scripts/disease_detection) | Dataset assembly, preprocessing, and quality checks. |

To exercise the integration logic without private data or fitted checkpoints, run from the repository root with NumPy and Pillow installed:

```bash
python scripts/farm_pilot/end_to_end_multi_bird.py --self-test
```

## Team

- [Xián Novoa Gutiérrez](https://github.com/xiannovoa)
- [Iago Varela Rodríguez](https://github.com/IagoVarelaR)
- [Jesús Rodríguez Fernández](https://github.com/Jesusrf21)

The project’s original code and documentation are released under the MIT License. Third-party software and models retain their own licenses. Farm datasets, imagery, and trained checkpoints are outside the scope of the MIT license.
