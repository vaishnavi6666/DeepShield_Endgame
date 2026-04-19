"""
Audio Deepfake Detection - Preprocessing Utilities

Handles audio file loading, validation, and preprocessing.
Converts non-WAV formats to WAV using ffmpeg for compatibility
with the HuggingFace pipeline.

This module is completely separate from the video preprocessing.py.
"""

import os
import subprocess
import tempfile
from typing import Optional
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Audio configuration
REQUIRED_SAMPLE_RATE = 16000  # Wav2Vec2 requires 16kHz

# Supported audio formats
SUPPORTED_EXTENSIONS = {'.wav', '.mp3', '.flac', '.m4a', '.ogg', '.wma', '.aac'}
SUPPORTED_MIME_TYPES = {
    'audio/wav', 'audio/x-wav', 'audio/wave',
    'audio/mpeg', 'audio/mp3',
    'audio/flac', 'audio/x-flac',
    'audio/mp4', 'audio/x-m4a', 'audio/m4a',
    'audio/ogg', 'audio/vorbis',
    'audio/x-ms-wma',
    'audio/aac'
}


class AudioValidationError(Exception):
    """Raised when audio validation fails."""
    pass


class AudioLoadError(Exception):
    """Raised when audio loading fails."""
    pass


def validate_audio_file(file_path: str, content_type: Optional[str] = None) -> None:
    """
    Validate an audio file before processing.
    
    Args:
        file_path: Path to the audio file
        content_type: Optional MIME type from upload
        
    Raises:
        AudioValidationError: If validation fails
    """
    # Check file exists
    if not os.path.exists(file_path):
        raise AudioValidationError("Audio file not found")
    
    # Check file size (max 50MB)
    file_size = os.path.getsize(file_path)
    if file_size == 0:
        raise AudioValidationError("Audio file is empty")
    if file_size > 50 * 1024 * 1024:  # 50MB
        raise AudioValidationError("Audio file too large (max 50MB)")
    
    # Check extension
    _, ext = os.path.splitext(file_path)
    ext = ext.lower()
    if ext and ext not in SUPPORTED_EXTENSIONS:
        raise AudioValidationError(
            f"Unsupported audio format: {ext}. "
            f"Supported formats: {', '.join(sorted(SUPPORTED_EXTENSIONS))}"
        )
    
    # Check MIME type if provided
    if content_type:
        # Normalize content type (remove charset, etc.)
        base_type = content_type.split(';')[0].strip().lower()
        if base_type not in SUPPORTED_MIME_TYPES and not base_type.startswith('audio/'):
            raise AudioValidationError(
                f"Invalid content type: {content_type}. Must be an audio file."
            )
    
    logger.info(f"Audio file validated: {file_path} ({file_size} bytes)")


def convert_to_wav(input_path: str) -> str:
    """
    Convert audio file to WAV format using ffmpeg.
    
    The HuggingFace pipeline uses soundfile internally, which only supports
    WAV, FLAC, OGG. For other formats (MP3, M4A, AAC), we need to convert.
    
    Args:
        input_path: Path to the input audio file
        
    Returns:
        Path to the WAV file (either original or converted)
        
    Raises:
        AudioLoadError: If conversion fails
    """
    _, ext = os.path.splitext(input_path)
    ext = ext.lower()
    
    # Formats that soundfile can read directly
    if ext in {'.wav', '.flac', '.ogg'}:
        logger.info(f"File format {ext} is directly supported, no conversion needed")
        return input_path
    
    # Need to convert to WAV
    logger.info(f"Converting {ext} to WAV using ffmpeg...")
    
    # Create temp file for WAV output
    temp_wav = tempfile.NamedTemporaryFile(suffix='.wav', delete=False)
    temp_wav.close()
    output_path = temp_wav.name
    
    try:
        # Use ffmpeg to convert to WAV (16kHz, mono, PCM)
        result = subprocess.run(
            [
                'ffmpeg', '-y',  # Overwrite output
                '-i', input_path,  # Input file
                '-ar', str(REQUIRED_SAMPLE_RATE),  # Sample rate 16kHz
                '-ac', '1',  # Mono
                '-c:a', 'pcm_s16le',  # PCM 16-bit signed little-endian
                output_path
            ],
            capture_output=True,
            text=True,
            timeout=60
        )
        
        if result.returncode != 0:
            logger.error(f"ffmpeg conversion failed: {result.stderr}")
            raise AudioLoadError(f"Failed to convert audio: {result.stderr[:200]}")
        
        logger.info(f"Audio converted to WAV: {output_path}")
        return output_path
        
    except subprocess.TimeoutExpired:
        raise AudioLoadError("Audio conversion timed out")
    except FileNotFoundError:
        raise AudioLoadError("ffmpeg not found. Please install ffmpeg.")
    except Exception as e:
        raise AudioLoadError(f"Audio conversion failed: {e}")


def preprocess_audio(file_path: str, content_type: Optional[str] = None) -> str:
    """
    Preprocessing pipeline for audio files.
    
    This validates the file, converts to WAV if needed, and returns
    the path for the HuggingFace pipeline to process.
    
    Args:
        file_path: Path to uploaded audio file
        content_type: Optional MIME type from upload
        
    Returns:
        Path to the processed audio file (WAV format)
        
    Raises:
        AudioValidationError: If validation fails
        AudioLoadError: If conversion fails
    """
    # Validate file metadata
    validate_audio_file(file_path, content_type)
    
    # Convert to WAV if needed (for soundfile compatibility)
    wav_path = convert_to_wav(file_path)
    
    logger.info(f"Audio file ready for inference: {wav_path}")
    return wav_path


def cleanup_temp_wav(original_path: str, wav_path: str) -> None:
    """
    Clean up temporary WAV file if it was created during conversion.
    
    Args:
        original_path: Original input file path
        wav_path: WAV file path (may be same as original)
    """
    if wav_path != original_path and os.path.exists(wav_path):
        try:
            os.unlink(wav_path)
            logger.info(f"Cleaned up temporary WAV file: {wav_path}")
        except Exception as e:
            logger.warning(f"Could not delete temporary WAV: {e}")


def load_wav_chunks(
    wav_path: str,
    chunk_seconds: float = 8.0,
    stride_seconds: float = 4.0,
    max_chunks: int = 20,
) -> list:
    """
    Load a WAV file and split into overlapping chunks for robust inference.
    
    Args:
        wav_path: Path to 16 kHz mono WAV file
        chunk_seconds: Length of each chunk in seconds
        stride_seconds: Stride between chunk starts (overlap = chunk_seconds - stride_seconds)
        max_chunks: Maximum number of chunks to process (avoids huge files dominating)
        
    Returns:
        List of dicts: [{"array": np.ndarray, "sampling_rate": 16000}, ...]
    """
    try:
        import soundfile as sf
        import numpy as np
    except ImportError:
        raise AudioLoadError("soundfile is required for chunked audio loading")
    
    data, sr = sf.read(wav_path, dtype="float32")
    if sr != REQUIRED_SAMPLE_RATE:
        raise AudioLoadError(f"Expected {REQUIRED_SAMPLE_RATE} Hz WAV; got {sr} Hz")
    
    if data.ndim > 1:
        data = data.mean(axis=1)
    
    nsamples = len(data)
    chunk_samples = int(chunk_seconds * sr)
    stride_samples = int(stride_seconds * sr)
    
    if nsamples <= chunk_samples:
        return [{"array": data, "sampling_rate": sr}]
    
    chunks = []
    start = 0
    while start + chunk_samples <= nsamples and len(chunks) < max_chunks:
        chunk = data[start : start + chunk_samples]
        chunks.append({"array": chunk, "sampling_rate": sr})
        start += stride_samples
    
    if not chunks:
        chunks = [{"array": data[:chunk_samples], "sampling_rate": sr}]
    
    logger.info(f"Split audio into {len(chunks)} chunks ({chunk_seconds}s each, {stride_seconds}s stride)")
    return chunks


def enhance_audio_chunk_dict(chunk: dict) -> dict:
  """
  RMS normalization to a stable level + clip for classifier-friendly dynamics.
  Keeps sampling_rate unchanged (16 kHz expected).
  """
  import numpy as np

  arr = np.asarray(chunk["array"], dtype=np.float32)
  sr = int(chunk["sampling_rate"])
  if arr.ndim > 1:
    arr = np.mean(arr, axis=1)
  rms = float(np.sqrt(np.mean(arr**2) + 1e-12))
  target = 0.08
  if rms > 1e-6:
    arr = arr * (target / rms)
  arr = np.clip(arr, -1.0, 1.0)
  return {"array": arr.astype(np.float32), "sampling_rate": sr}


def load_wav_chunks_adaptive(wav_path: str, max_chunks: int = 28) -> list:
  """
  Overlapping chunks with duration-dependent window/stride (smarter coverage than fixed 8s/4s).
  """
  try:
    import numpy as np
    import soundfile as sf
  except ImportError:
    raise AudioLoadError("soundfile and numpy are required for chunked audio loading")

  data, sr = sf.read(wav_path, dtype="float32")
  if sr != REQUIRED_SAMPLE_RATE:
    raise AudioLoadError(f"Expected {REQUIRED_SAMPLE_RATE} Hz WAV; got {sr} Hz")
  if data.ndim > 1:
    data = data.mean(axis=1)

  nsamples = len(data)
  dur = nsamples / float(sr) if sr else 0.0
  if dur <= 0:
    return [{"array": data, "sampling_rate": sr}]

  if dur < 8.0:
    chunk_seconds = max(dur * 0.9, 1.2)
    stride_seconds = max(chunk_seconds * 0.45, 0.5)
  elif dur < 36.0:
    chunk_seconds, stride_seconds = 5.0, 2.5
  else:
    chunk_seconds, stride_seconds = 8.0, 4.0

  chunk_samples = int(chunk_seconds * sr)
  stride_samples = int(stride_seconds * sr)
  chunk_samples = max(chunk_samples, int(0.5 * sr))
  stride_samples = max(min(stride_samples, chunk_samples - int(0.1 * sr)), int(0.25 * sr))

  if nsamples <= chunk_samples:
    return [{"array": data.astype(np.float32), "sampling_rate": sr}]

  chunks = []
  start = 0
  while start + chunk_samples <= nsamples and len(chunks) < max_chunks:
    chunk = data[start : start + chunk_samples]
    chunks.append({"array": chunk.astype(np.float32), "sampling_rate": sr})
    start += stride_samples

  if not chunks:
    chunks = [{"array": data[:chunk_samples].astype(np.float32), "sampling_rate": sr}]

  logger.info(
    "Adaptive audio chunks: n=%s dur=%.2fs chunk=%.2fs stride=%.2fs",
    len(chunks),
    dur,
    chunk_seconds,
    stride_seconds,
  )
  return chunks


def get_audio_duration(file_path: str) -> float:
    """
    Get the duration of an audio file in seconds.
    
    Args:
        file_path: Path to the audio file
        
    Returns:
        Duration in seconds, or 0 if cannot be determined
    """
    try:
        result = subprocess.run(
            [
                'ffprobe', '-v', 'error', '-show_entries',
                'format=duration', '-of', 'default=noprint_wrappers=1:nokey=1',
                file_path
            ],
            capture_output=True,
            text=True,
            timeout=10
        )
        if result.returncode == 0 and result.stdout.strip():
            return float(result.stdout.strip())
    except Exception as e:
        logger.warning(f"Could not get audio duration: {e}")
    
    return 0.0
