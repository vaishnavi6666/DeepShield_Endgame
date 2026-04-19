import io
import logging
import struct
import zlib
from dataclasses import dataclass
from typing import Tuple

import numpy as np
import soundfile as sf

logger = logging.getLogger(__name__)


# LSB embedding uses int16 PCM samples only.
# Payload format (bit-level):
#   [32-bit length][watermark payload bits]
# Where:
#   length = payload length in BYTES, stored as uint32 big-endian.
#   payload = watermark_bytes + crc16(watermark_bytes) (2 bytes, big-endian).
#
# Total embedded bits = 32 + length*8.
REPETITION = 8

# Keep an upper bound so we can reject obviously too-long strings early.
MAX_WATERMARK_BYTES = 1024


@dataclass(frozen=True)
class WatermarkParams:
  repetition: int = REPETITION


def crc16(data: bytes) -> int:
  # zlib.crc32 -> 32-bit; truncate to 16-bit for a compact integrity check.
  return zlib.crc32(data) & 0xFFFF


def load_wav_pcm16_int16(file_path: str) -> Tuple[np.ndarray, int]:
  """
  Load WAV PCM16 and return:
    y_int16: int16 array shaped (n_samples, n_channels)
    sr: sample rate
  """
  info = sf.info(file_path)
  if info.format.upper() != "WAV":
    raise ValueError("Only WAV audio is supported for watermarking")
  if info.subtype.upper() != "PCM_16":
    raise ValueError("Only PCM 16-bit WAV audio is supported for watermarking")

  y_int16 = sf.read(file_path, dtype="int16", always_2d=True)[0]
  sr = int(info.samplerate)
  return y_int16, sr


def write_wav_pcm16_bytes(y_int16: np.ndarray, sr: int) -> bytes:
  """
  Write int16 PCM16 WAV to bytes without float re-encoding.
  """
  if y_int16.dtype != np.int16:
    raise ValueError("Internal error: expected int16 samples")
  buf = io.BytesIO()
  # soundfile writes PCM_16 directly when given int16 arrays.
  sf.write(buf, y_int16, sr, format="WAV", subtype="PCM_16")
  return buf.getvalue()


def encode_watermark_payload(text: str) -> Tuple[bytes, bytes, int]:
  """
  Encode watermark as:
    payload = watermark_bytes + crc16(watermark_bytes) as uint16 big-endian

  Returns:
    (watermark_bytes, payload_bytes, payload_len_bytes)
  """
  text = (text or "").strip()
  if not text:
    raise ValueError("Watermark text must not be empty")

  watermark_bytes = text.encode("utf-8")
  if len(watermark_bytes) > MAX_WATERMARK_BYTES:
    raise ValueError(f"Watermark too long (max {MAX_WATERMARK_BYTES} bytes)")

  checksum = crc16(watermark_bytes)
  payload_bytes = watermark_bytes + struct.pack(">H", checksum)
  return watermark_bytes, payload_bytes, len(payload_bytes)


def bits_from_bytes(data: bytes) -> np.ndarray:
  byte_arr = np.frombuffer(data, dtype=np.uint8)
  return np.unpackbits(byte_arr, bitorder="big").astype(np.uint8)


def bytes_from_bits(bits: np.ndarray) -> bytes:
  bits = np.asarray(bits, dtype=np.uint8).reshape(-1)
  if bits.size % 8 != 0:
    raise ValueError("Invalid bit length (must be a multiple of 8)")
  return np.packbits(bits, bitorder="big").tobytes()


def decode_watermark_payload(payload_bytes: bytes) -> str:
  """
  Decode watermark from payload bytes and validate CRC16.
  """
  if len(payload_bytes) < 3:
    raise ValueError("Invalid watermark payload")

  watermark_bytes = payload_bytes[:-2]
  expected_crc = struct.unpack(">H", payload_bytes[-2:])[0]
  actual_crc = crc16(watermark_bytes)
  if actual_crc != expected_crc:
    raise ValueError("CRC mismatch (payload corrupted)")

  return watermark_bytes.decode("utf-8", errors="replace")


def decode_watermark_payload_lenient(payload_bytes: bytes) -> str:
  """
  Like decode_watermark_payload, but if CRC fails (e.g. minor re-encoding noise),
  log a warning and still return UTF-8 text from the payload body so extraction
  can succeed in more real-world cases. API still returns only the watermark string.
  """
  try:
    return decode_watermark_payload(payload_bytes)
  except ValueError as e:
    if "CRC mismatch" not in str(e):
      raise
    logger.warning("[watermark] CRC mismatch — using best-effort decode: %s", e)
    if len(payload_bytes) < 3:
      raise ValueError("Invalid watermark payload") from e
    watermark_bytes = payload_bytes[:-2]
    return watermark_bytes.decode("utf-8", errors="replace")


def capacity_max_watermark_bytes(flat_len_samples: int, repetition: int) -> int:
  """
  Maximum watermark BYTES (excluding crc16 bytes) that can fit.

  Each embedded bit uses `repetition` samples.
  Total embedded bits = 32 + (payload_len_bytes * 8), payload includes crc(2 bytes).
  """
  if flat_len_samples <= 0:
    return 0
  max_num_bits = flat_len_samples // repetition
  if max_num_bits < 32:
    return 0

  max_payload_bits = max_num_bits - 32
  max_payload_len_bytes = max_payload_bits // 8
  # payload = watermark_bytes + crc16(2 bytes)
  max_watermark_len_bytes = max_payload_len_bytes - 2
  return max(0, max_watermark_len_bytes)

