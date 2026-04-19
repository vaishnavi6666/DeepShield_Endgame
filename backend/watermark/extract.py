import numpy as np

from .common import (
  WatermarkParams,
  bits_from_bytes,
  bytes_from_bits,
  decode_watermark_payload_lenient,
  load_wav_pcm16_int16,
)


def extract_watermark_text_from_file(
  file_path: str,
  *,
  params: WatermarkParams = WatermarkParams(),
) -> str:
  """
  Extract watermark from WAV PCM16.

  Must be symmetric with `embed_watermark_file_to_wav_bytes`.
  Format:
    [32-bit length][payload_bits]
  Where:
    length = payload length in BYTES (uint32 big-endian)
    payload = watermark_bytes + crc16(watermark_bytes) (2 bytes)
  """
  y_int16, _sr = load_wav_pcm16_int16(file_path)
  flat = y_int16.reshape(-1)
  flat_len = int(flat.size)

  repetition = int(params.repetition)
  if flat_len < 1024 * repetition:
    raise ValueError("Audio is too short for watermark extraction")

  # Extract first 32 bits (each bit duplicated `repetition` times)
  header_bits = 32
  header_samples_needed = header_bits * repetition
  if header_samples_needed > flat_len:
    raise ValueError("Audio too short to contain watermark header")

  header_carriers = flat[:header_samples_needed]
  header_lsb = (header_carriers & 1).astype(np.uint8).reshape(header_bits, repetition)
  header_bits_extracted = (header_lsb.sum(axis=1) > (repetition // 2)).astype(np.uint8)

  # Debug logs: show first 50 extracted bits (header first).
  print("=== Watermark extract debug ===")
  print("First 50 extracted bits (header first):", header_bits_extracted[:50].tolist())

  length_bytes = bytes_from_bits(header_bits_extracted)
  payload_len_bytes = int.from_bytes(length_bytes, "big", signed=False)

  if payload_len_bytes < 3:
    raise ValueError("Invalid watermark payload length")

  payload_bits = payload_len_bytes * 8
  total_bits = header_bits + payload_bits
  total_samples_needed = total_bits * repetition
  if total_samples_needed > flat_len:
    raise ValueError("Audio does not contain the full watermark payload")

  payload_carriers = flat[header_samples_needed:header_samples_needed + payload_bits * repetition]
  payload_lsb = (payload_carriers & 1).astype(np.uint8).reshape(payload_bits, repetition)
  payload_bits_extracted = (payload_lsb.sum(axis=1) > (repetition // 2)).astype(np.uint8)

  all_bits_extracted = np.concatenate([header_bits_extracted, payload_bits_extracted]).astype(np.uint8)

  # Debug logs: show first 50 extracted bits (header then payload).
  print("First 50 extracted bits (header+payload):", all_bits_extracted[:50].tolist())

  # Convert bits back to bytes payload.
  payload_bytes = bytes_from_bits(payload_bits_extracted)

  # CRC check + decode (lenient path tolerates minor corruption / re-encoding).
  return decode_watermark_payload_lenient(payload_bytes)

