"""Run the Farm Pilot Phase A weight estimator on native-resolution RGB crops."""

from collections import defaultdict
from itertools import islice

import cv2
import numpy as np
import torch
from torch import nn
from torchvision import transforms
from torchvision.models import ResNet50_Weights, resnet50


def silhouette_mask_v2(rgb):
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    blurred = cv2.GaussianBlur(gray, (7, 7), 0)

    otsu, _ = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    binary = (blurred > max(otsu, 160)).astype(np.uint8)

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel)
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)

    count, labels = cv2.connectedComponents(binary, connectivity=8)
    bright_counts = np.bincount(labels[blurred >= 200], minlength=count)
    bright_counts[0] = 0

    if not bright_counts.any():
        return np.zeros_like(binary, dtype=bool)

    return labels == bright_counts.argmax()


def measure_silhouette(mask):
    moments = cv2.moments(mask.astype(np.uint8), binaryImage=True)
    area_px2 = int(moments["m00"])

    if area_px2 == 0:
        return 0, np.nan, np.nan, False

    covariance = np.array([
        [moments["mu20"], moments["mu11"]],
        [moments["mu11"], moments["mu02"]],
    ]) / area_px2
    minor_px, major_px = 4 * np.sqrt(np.linalg.eigvalsh(covariance).clip(min=0))

    touches_border = bool(
        mask[0, :].any() or mask[-1, :].any()
        or mask[:, 0].any() or mask[:, -1].any()
    )
    return area_px2, float(major_px), float(minor_px), touches_border


class PhaseAWeightEstimator:
    """ResNet-50 with the fitted Phase A silhouette and ridge regression head."""

    def __init__(self, parameters_path):
        with np.load(parameters_path, allow_pickle=False) as params:
            self.coef = np.asarray(params["fused_coef"], dtype=np.float64)
            self.intercept = float(params["fused_intercept"].item())
            self.shape_center = np.asarray(params["shape_center"], dtype=np.float64)
            self.shape_scale = np.asarray(params["shape_scale"], dtype=np.float64)
            self.shape_gain = float(params["shape_gain"].item())

        if (
            self.coef.shape != (2051,)
            or self.shape_center.shape != (3,)
            or self.shape_scale.shape != (3,)
            or np.any(self.shape_scale <= 0)
        ):
            raise ValueError("Invalid Phase A regression parameters.")

        self.encoder_weights = ResNet50_Weights.DEFAULT
        self.encoder = resnet50(weights=self.encoder_weights)
        self.encoder.fc = nn.Identity()
        self.encoder.eval()
        self.image_transform = transforms.Compose([
            transforms.Resize((224, 224)),
            transforms.ToTensor(),
            transforms.Normalize(
                mean=(0.485, 0.456, 0.406),
                std=(0.229, 0.224, 0.225),
            ),
        ])

    @torch.inference_mode()
    def predict_by_animal(self, crops, *, batch_size=8):
        """Take (animal_id, PIL image) pairs and return estimates in grams by ID.

        Images must be native-scale 800 × 800 crops. Use one ID per bird, or
        a distinct ID per detection for single-image inference. A bird with
        no valid silhouette receives no estimate (weight_g is None).
        The mask heuristic does not use a bounding box to distinguish neighbors.
        """
        if batch_size < 1:
            raise ValueError("batch_size must be positive.")

        features_by_animal = defaultdict(list)
        shapes_by_animal = defaultdict(list)
        border_counts = defaultdict(int)
        crops = iter(crops)

        while True:
            ids, images = [], []
            for animal_id, image in islice(crops, batch_size):
                if image.size != (800, 800):
                    raise ValueError("Expected an 800 × 800 crop at native scale.")
                rgb = image.convert("RGB")
                area, length, width, border = measure_silhouette(
                    silhouette_mask_v2(np.asarray(rgb))
                )
                if area > 0:
                    shapes_by_animal[animal_id].append((area, length, width))
                    border_counts[animal_id] += int(border)
                ids.append(animal_id)
                images.append(self.image_transform(rgb))

            if not images:
                break

            vectors = self.encoder(torch.stack(images)).numpy()
            for animal_id, vector in zip(ids, vectors, strict=True):
                features_by_animal[animal_id].append(vector)

        predictions = {}
        for animal_id, vectors in sorted(features_by_animal.items()):
            shapes = shapes_by_animal[animal_id]
            weight_g = None
            if shapes:
                shape_features = np.median(shapes, axis=0)
                standardized = (shape_features - self.shape_center) / self.shape_scale
                scaled = self.shape_gain * standardized
                embedding = np.mean(vectors, axis=0).astype(np.float64)
                fused = np.concatenate((embedding, scaled))
                weight_g = float(fused @ self.coef + self.intercept)

            predictions[animal_id] = {
                "weight_g": weight_g,
                "n_crops": len(vectors),
                "n_valid_masks": len(shapes),
                "n_border_masks": border_counts[animal_id],
            }
        return predictions
