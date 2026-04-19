import logging
import os
import tempfile
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse

from .embed import embed_watermark_file_to_wav_bytes
from .extract import extract_watermark_text_from_file
from .common import WatermarkParams
from .normalize import normalize_audio_to_pcm16_wav, resolve_audio_path_for_extract

logger = logging.getLogger(__name__)

router = APIRouter()

# Reject obvious non-audio uploads; everything else is tried via librosa/soundfile.
_DENY_EXT = frozenset(
  {
    ".pdf",
    ".exe",
    ".zip",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".html",
    ".htm",
    ".txt",
    ".doc",
    ".docx",
  }
)

_MAX_UPLOAD_BYTES = 50 * 1024 * 1024


def _validate_audio_upload_loose(file: UploadFile) -> None:
  """
  Do not require WAV/PCM at upload time — librosa/soundfile normalize later.
  Block only clearly non-audio extensions; unknown types are attempted at decode.
  """
  fn = (file.filename or "").lower()
  ext = os.path.splitext(fn)[1]
  if ext in _DENY_EXT:
    raise HTTPException(status_code=400, detail="This file type is not accepted as audio")


async def _save_upload_to_temp(file: UploadFile) -> str:
  """Write upload body to a tempfile; returns path. Caller deletes."""
  suffix = ".wav"
  if file.filename:
    suffix = os.path.splitext(file.filename)[1].lower() or ".wav"
  content = await file.read()
  if len(content) > _MAX_UPLOAD_BYTES:
    raise HTTPException(status_code=400, detail="Audio file too large (max 50MB)")
  if len(content) == 0:
    raise HTTPException(status_code=400, detail="Empty file")

  with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
    tmp.write(content)
    path = tmp.name
  logger.info(
    "[watermark] saved upload: path=%s suffix=%s bytes=%s content_type=%s",
    path,
    suffix,
    len(content),
    file.content_type,
  )
  return path


@router.post("/api/watermark/embed")
async def embed_watermark_endpoint(
  file: UploadFile = File(...),
  watermark: str = Form(...),
):
  """
  Embed watermark into an audio file.

  Expects multipart/form-data:
    - file: audio upload
    - watermark: watermark text

  Returns:
    WAV (PCM 16-bit) as a download stream.
  """
  if not file:
    raise HTTPException(status_code=400, detail="File is required")

  watermark = (watermark or "").strip()
  if not watermark:
    raise HTTPException(status_code=400, detail="Watermark text is required")

  _validate_audio_upload_loose(file)

  temp_path: Optional[str] = None
  normalized_path: Optional[str] = None
  try:
    temp_path = await _save_upload_to_temp(file)

    # Always normalize before LSB embed so any format becomes mono PCM16 at native SR.
    normalized_path = normalize_audio_to_pcm16_wav(temp_path, file.content_type)

    out_wav_bytes = embed_watermark_file_to_wav_bytes(
      normalized_path,
      watermark,
      params=WatermarkParams(),
    )

    out_filename = f"watermarked_{os.path.basename(file.filename or 'audio')}".rsplit(".", 1)[0] + ".wav"

    return StreamingResponse(
      iter([out_wav_bytes]),
      media_type="audio/wav",
      headers={"Content-Disposition": f'attachment; filename="{out_filename}"'},
    )
  except ValueError as e:
    raise HTTPException(status_code=400, detail=str(e)) from e
  except HTTPException:
    raise
  except Exception as e:
    raise HTTPException(status_code=500, detail=f"Watermark embed failed: {str(e)}") from e
  finally:
    for p in (normalized_path, temp_path):
      if p and os.path.exists(p):
        try:
          os.unlink(p)
          logger.debug("[watermark] embed cleanup removed %s", p)
        except OSError:
          pass


@router.post("/api/watermark/extract")
async def extract_watermark_endpoint(
  file: UploadFile = File(...),
):
  """
  Extract watermark text from a watermarked audio file.
  Returns:
    { "watermark": "<extracted text>" }
  """
  if not file:
    raise HTTPException(status_code=400, detail="File is required")

  _validate_audio_upload_loose(file)

  temp_path: Optional[str] = None
  converted_path: Optional[str] = None
  delete_converted = False
  try:
    temp_path = await _save_upload_to_temp(file)

    # Use lossless passthrough for native PCM16 WAV so LSBs survive download/re-upload.
    extract_path, delete_converted = resolve_audio_path_for_extract(temp_path, file.content_type)
    converted_path = extract_path if delete_converted else None

    watermark_text = extract_watermark_text_from_file(
      extract_path,
      params=WatermarkParams(),
    )
    return JSONResponse(content={"watermark": watermark_text})
  except ValueError as e:
    raise HTTPException(status_code=400, detail=str(e)) from e
  except HTTPException:
    raise
  except Exception as e:
    raise HTTPException(status_code=500, detail=f"Watermark extract failed: {str(e)}") from e
  finally:
    if delete_converted and converted_path and os.path.exists(converted_path):
      try:
        os.unlink(converted_path)
        logger.debug("[watermark] extract cleanup removed converted %s", converted_path)
      except OSError:
        pass
    if temp_path and os.path.exists(temp_path):
      try:
        os.unlink(temp_path)
        logger.debug("[watermark] extract cleanup removed upload %s", temp_path)
      except OSError:
        pass
