"""
Structured logging for inference (no labels at runtime — no confusion matrix).

Use for monitoring margins / entropy; evaluation with ground truth belongs in offline scripts.
"""

from __future__ import annotations

import logging
import math
from typing import Literal, Tuple

logger = logging.getLogger(__name__)


def log_binary_scores(
    modality: Literal["video", "audio"],
    pred_label: str,
    prob_positive_class: float,
    *,
    class_names: Tuple[str, str] = ("FAKE", "REAL"),
) -> None:
  """
  Log margin and binary entropy from the winning-class probability p in [0,1].
  """
  p = min(max(prob_positive_class, 1e-9), 1 - 1e-9)
  entropy = -(p * math.log(p) + (1 - p) * math.log(1 - p))
  margin = abs(p - 0.5) * 2.0
  logger.info(
    "[inference_metrics] modality=%s pred=%s p_win=%.4f margin=%.4f entropy=%.4f classes=%s/%s",
    modality,
    pred_label,
    prob_positive_class,
    margin,
    entropy,
    class_names[0],
    class_names[1],
  )
