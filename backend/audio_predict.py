"""
Audio Deepfake Detection - Prediction Module

Handles audio inference using the HuggingFace pipeline.
Returns predictions in the format expected by the API.

This module is completely separate from the video prediction logic.
"""

from __future__ import annotations

import logging
import math
import os
from typing import Any, Dict, List, Tuple

import numpy as np

from audio_model_utils import load_audio_pipeline, get_audio_model_info, AUDIO_MODEL_ID
from audio_preprocessing import (
  preprocess_audio,
  load_wav_chunks_adaptive,
  enhance_audio_chunk_dict,
  cleanup_temp_wav,
  AudioValidationError,
  AudioLoadError,
)
from inference_metrics import log_binary_scores

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class AudioPredictionError(Exception):
  """Raised when audio prediction fails."""
  pass


def _scores_from_pipeline_output(results: Any) -> Tuple[float, float]:
  """Map pipeline output to (real_score, fake_score) in [0,1]."""
  raw = {str(item["label"]).lower(): float(item["score"]) for item in results}
  return raw.get("real", 0.5), raw.get("fake", 0.5)


def _dual_view_scores(pipeline, chunk: dict) -> Tuple[float, float]:
  """
  Primary view: RMS-normalized chunk.
  Secondary view: librosa pre-emphasis (high-frequency emphasis) for a cheap robustness boost
  without loading a second HF checkpoint (would need separate trained weights).
  """
  import librosa

  c0 = enhance_audio_chunk_dict(chunk)
  r1, f1 = _scores_from_pipeline_output(pipeline(c0))
  y = np.asarray(c0["array"], dtype=np.float64)
  y2 = librosa.effects.preemphasis(y, coef=0.97)
  c1 = {"array": y2.astype(np.float32), "sampling_rate": int(c0["sampling_rate"])}
  r2, f2 = _scores_from_pipeline_output(pipeline(c1))
  w_primary = float(os.getenv("AUDIO_DUAL_VIEW_PRIMARY_WEIGHT", "0.68"))
  w_primary = min(max(w_primary, 0.5), 0.95)
  w2 = 1.0 - w_primary
  r = w_primary * r1 + w2 * r2
  f = w_primary * f1 + w2 * f2
  return r, f


def predict_audio(file_path: str, content_type: str = None) -> Dict[str, Any]:
  """
  Predict whether an audio file is real or fake.

  Returns:
    {
      "prediction": "REAL" | "FAKE",
      "confidence": float (0-100),
      "model": "<hf model id>",
      "all_scores": {"real": float, "fake": float}
    }
  """
  wav_path = None
  try:
    logger.info("Starting audio prediction for: %s", file_path)
    wav_path = preprocess_audio(file_path, content_type)

    chunks = load_wav_chunks_adaptive(wav_path, max_chunks=int(os.getenv("AUDIO_MAX_CHUNKS", "28")))
    pipeline = load_audio_pipeline()

    real_scores: List[float] = []
    fake_scores: List[float] = []
    weights: List[float] = []

    for i, chunk in enumerate(chunks):
      r, f = _dual_view_scores(pipeline, chunk)
      w = max(r, f)
      min_keep = float(os.getenv("AUDIO_CHUNK_CONF_THRESHOLD", "0.515"))
      if w < min_keep:
        logger.debug("[audio] skip low-conf chunk idx=%s w=%.4f", i, w)
        continue
      real_scores.append(r)
      fake_scores.append(f)
      weights.append(w)

    if not real_scores:
      logger.warning("[audio] all chunks below confidence threshold — using unweighted fallback")
      for i, chunk in enumerate(chunks):
        r, f = _dual_view_scores(pipeline, chunk)
        real_scores.append(r)
        fake_scores.append(f)
        weights.append(max(r, f, 0.01))

    wsum = sum(weights)
    real_score = sum(w * r for w, r in zip(weights, real_scores)) / wsum
    fake_score = sum(w * f for w, f in zip(weights, fake_scores)) / wsum

    logger.info(
      "[audio] aggregated weighted n=%s real=%.4f fake=%.4f",
      len(real_scores),
      real_score,
      fake_score,
    )

    temp = float(os.getenv("AUDIO_LOGIT_TEMPERATURE", "1.15"))
    real_score = max(min(real_score, 0.9999999), 0.0000001)
    fake_score = max(min(fake_score, 0.9999999), 0.0000001)
    real_logit = math.log(real_score) / temp
    fake_logit = math.log(fake_score) / temp
    mx = max(real_logit, fake_logit)
    real_scaled = math.exp(real_logit - mx)
    fake_scaled = math.exp(fake_logit - mx)
    tot = real_scaled + fake_scaled
    scaled_real = real_scaled / tot
    scaled_fake = fake_scaled / tot

    top_label = "real" if real_score > fake_score else "fake"
    prediction_label = top_label.upper()
    confidence = (scaled_real if top_label == "real" else scaled_fake) * 100.0

    result = {
      "prediction": prediction_label,
      "confidence": round(confidence, 2),
      "model": AUDIO_MODEL_ID,
      "all_scores": {
        "real": round(scaled_real * 100, 2),
        "fake": round(scaled_fake * 100, 2),
      },
    }

    log_binary_scores(
      "audio",
      prediction_label,
      (scaled_real if prediction_label == "REAL" else scaled_fake),
      class_names=("FAKE", "REAL"),
    )
    logger.info("Prediction complete: %s (%.1f%%)", prediction_label, confidence)
    return result

  except (AudioValidationError, AudioLoadError):
    raise
  except Exception as e:
    logger.error("Audio prediction failed: %s", e)
    raise AudioPredictionError(f"Prediction failed: {e}") from e
  finally:
    if wav_path and wav_path != file_path:
      cleanup_temp_wav(file_path, wav_path)


def get_model_status() -> Dict[str, Any]:
  """Get the current status of the audio model."""
  from audio_model_utils import is_audio_pipeline_loaded

  info = get_audio_model_info()
  info["loaded"] = is_audio_pipeline_loaded()
  return info
