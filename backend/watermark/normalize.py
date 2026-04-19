"""
Audio normalization for the watermark pipeline.

Embed: always convert through this path so any supported input becomes mono PCM16
before LSB embedding (existing LSBs are overwritten anyway).

Extract: if the file is already lossless WAV PCM_16, use it in-place so we do not
run float round-trips that would destroy LSBs. Otherwise convert with librosa
(best-effort for re-encoded uploads).
"""

from __future__ import annotations

import logging
import os
import tempfile
from typing import Optional, Tuple

import librosa
import numpy as np
import soundfile as sf

logger = logging.getLogger(__name__)


def _wav_pcm16_probe(path: str) -> Tuple[bool, Optional[int], Optional[str]]:
  """Return (is_wav_pcm16, sample_rate, subtype_name)."""
  try:
    info = sf.info(path)
    fmt = (info.format or "").upper()
    sub = (info.subtype or "").upper()
    sr = int(info.samplerate)
    ok = fmt == "WAV" and sub == "PCM_16"
    return ok, sr, sub
  except Exception as e:  # noqa: BLE001 — probe is best-effort
    logger.debug("[watermark] sf.info failed for %s: %s", path, e)
    return False, None, None


def normalize_audio_to_pcm16_wav(
  input_path: str,
  content_type: Optional[str] = None,
) -> str:
  """
  Convert any audio readable by librosa to mono WAV PCM 16-bit at the file's native sample rate.

  - librosa.load(sr=None): preserve original SR
  - mono=True
  - Peak-normalize to 0.99 before int16 quantization
  - soundfile.write(..., subtype='PCM_16')

  Returns:
    Path to a new tempfile ending in .wav (caller must os.unlink).

  Raises:
    ValueError: if librosa cannot decode the file or output would be empty.
  """
  ext = os.path.splitext(input_path)[1].lower() or "(no extension)"
  logger.info(
    "[watermark] normalize: path=%s ext=%s content_type=%s",
    input_path,
    ext,
    content_type,
  )

  try:
    y, sr = librosa.load(input_path, sr=None, mono=True, dtype=np.float32)
  except Exception as e:  # noqa: BLE001
    raise ValueError(f"Could not decode audio (unsupported or corrupt file): {e}") from e

  if y.size == 0 or sr is None or int(sr) <= 0:
    raise ValueError("Decoded audio is empty or has invalid sample rate")

  sr_i = int(sr)
  dtype_before = str(y.dtype)
  logger.info(
    "[watermark] after librosa.load: sample_rate=%s n_samples=%s dtype=%s",
    sr_i,
    y.size,
    dtype_before,
  )

  peak = float(np.max(np.abs(y))) if y.size else 0.0
  logger.info("[watermark] amplitude peak before normalize: %.6f", peak)
  if peak > 1e-9:
    y = (y / peak) * np.float32(0.99)
  else:
    logger.warning("[watermark] near-silent audio after decode")

  y = np.clip(y, -1.0, 1.0)
  y_i16 = (y * 32767.0).astype(np.int16)
  y_out = y_i16.reshape(-1, 1)

  fd, out_path = tempfile.mkstemp(suffix=".wav", prefix="wm_pcm16_")
  os.close(fd)
  sf.write(out_path, y_out, sr_i, format="WAV", subtype="PCM_16")

  logger.info(
    "[watermark] wrote PCM_16 WAV: sr=%s shape=%s dtype=%s (int16 on disk)",
    sr_i,
    y_out.shape,
    y_out.dtype,
  )
  return out_path


def resolve_audio_path_for_extract(
  input_path: str,
  content_type: Optional[str] = None,
) -> Tuple[str, bool]:
  """
  Choose a filesystem path safe for LSB extraction.

  When the upload is already WAV + PCM_16, return the original path and False
  (caller deletes only the upload temp). A librosa float round-trip would alter
  LSBs and break extraction after download/re-upload of our own files.

  Otherwise normalize to a new temp file; second return value is True if that
  temp must be deleted by the caller.
  """
  ok, sr, sub = _wav_pcm16_probe(input_path)
  logger.info(
    "[watermark] extract probe: is_wav_pcm16=%s sample_rate=%s subtype=%s",
    ok,
    sr,
    sub,
  )
  if ok:
    return input_path, False

  out = normalize_audio_to_pcm16_wav(input_path, content_type)
  return out, True
