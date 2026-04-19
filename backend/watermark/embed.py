import numpy as np

from .common import (
  WatermarkParams,
  capacity_max_watermark_bytes,
  bits_from_bytes,
  bytes_from_bits,
  encode_watermark_payload,
  load_wav_pcm16_int16,
  write_wav_pcm16_bytes,
)


def embed_watermark_file_to_wav_bytes(
  file_path: str,
  watermark_text: str,
  *,
  params: WatermarkParams = WatermarkParams(),
) -> bytes:
  """
  Embed watermark into WAV PCM16 using LSB of int16 samples.

  Lossless/symmetric requirements:
  - Operate on int16 samples directly (no float re-encoding).
  - Embed bits in LSB: (sample & ~1) | bit.
  - Extract using: sample & 1.
  """
  y_int16, sr = load_wav_pcm16_int16(file_path)
  flat = y_int16.reshape(-1).copy()  # flatten interleaved samples
  flat_len = int(flat.size)

  if flat_len < 1024 * params.repetition:
    raise ValueError("Audio is too short for watermark embedding")

  repetition = int(params.repetition)

  watermark_bytes, payload_bytes, payload_len_bytes = encode_watermark_payload(watermark_text)

  # Capacity check: payload = [uint32 length] + payload_bytes
  max_wm_bytes = capacity_max_watermark_bytes(flat_len, repetition)
  if len(watermark_bytes) > max_wm_bytes:
    raise ValueError("Watermark too large for this audio")

  # Build bitstream:
  #   [32-bit length][payload_bits]
  length_bytes = payload_len_bytes.to_bytes(4, "big", signed=False)
  length_bits = bits_from_bytes(length_bytes)
  payload_bits = bits_from_bytes(payload_bytes)
  all_bits = np.concatenate([length_bits, payload_bits]).astype(np.uint8)

  num_bits = int(all_bits.size)
  total_samples_needed = num_bits * repetition
  if total_samples_needed > flat_len:
    raise ValueError("Watermark too large for this audio")

  # Embed sequentially: bit i uses samples [i*rep .. i*rep + rep-1]
  carrier_indices = np.arange(total_samples_needed, dtype=np.int64)
  bit_indices = (carrier_indices // repetition).astype(np.int64)
  bits_for_carriers = all_bits[bit_indices]

  # Update only LSB.
  flat[carrier_indices] = (flat[carrier_indices] & np.int16(-2)) | bits_for_carriers.astype(np.int16)

  # Debug logs: show first 50 embedded bits.
  print("=== Watermark embed debug ===")
  print("First 50 embedded bits:", all_bits[:50].tolist())

  y_out = flat.reshape(y_int16.shape)
  # write_wav_pcm16_bytes uses soundfile subtype PCM_16 (never float32 WAV output).
  return write_wav_pcm16_bytes(y_out, sr)

