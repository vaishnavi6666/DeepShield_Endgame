from __future__ import annotations

import base64
import logging
import os
from typing import Generator, List, Optional, Tuple

import cv2
import numpy as np
import torch
from torch.utils.data import Dataset
from torchvision import transforms

logger = logging.getLogger(__name__)

# Image preprocessing parameters
IM_SIZE = 112
MEAN = [0.485, 0.456, 0.406]
STD = [0.229, 0.224, 0.225]

# Transform pipeline for video frames
train_transforms = transforms.Compose(
  [
    transforms.ToPILImage(),
    transforms.Resize((IM_SIZE, IM_SIZE)),
    transforms.ToTensor(),
    transforms.Normalize(MEAN, STD),
  ]
)

_face_detector = None


def get_face_detector():
  """Lazy-init Haar cascade (always available in OpenCV)."""
  global _face_detector
  if _face_detector is None:
    cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    _face_detector = cv2.CascadeClassifier(cascade_path)
  return _face_detector


def _clahe_gray(gray: np.ndarray) -> np.ndarray:
  """Apply CLAHE on grayscale to stabilize face detection under uneven lighting."""
  clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
  return clahe.apply(gray)


def _clahe_rgb_lighting(rgb: np.ndarray) -> np.ndarray:
  """LAB L-channel CLAHE for appearance normalization before the CNN."""
  lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
  l, a, b = cv2.split(lab)
  clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
  l2 = clahe.apply(l)
  return cv2.cvtColor(cv2.merge((l2, a, b)), cv2.COLOR_LAB2RGB)


def detect_faces_opencv(frame: np.ndarray) -> List[Tuple[int, int, int, int]]:
  """
  Detect faces using Haar cascade on CLAHE-enhanced grayscale (more robust than raw gray).
  Returns (top, right, bottom, left) in pixel coords.
  """
  detector = get_face_detector()
  gray = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
  gray = _clahe_gray(gray)
  faces = detector.detectMultiScale(
    gray,
    scaleFactor=1.05,
    minNeighbors=4,
    minSize=(40, 40),
    flags=cv2.CASCADE_SCALE_IMAGE,
  )
  face_locations = []
  for (x, y, w, h) in faces:
    top, right, bottom, left = y, x + w, y + h, x
    face_locations.append((top, right, bottom, left))
  return face_locations


def compute_uniform_frame_indices(total_frames: int, sequence_length: int) -> np.ndarray:
  """Evenly spaced indices across the clip (temporal diversity vs. first-N frames only)."""
  if total_frames <= 0:
    return np.zeros(sequence_length, dtype=np.int64)
  if total_frames == 1:
    return np.zeros(sequence_length, dtype=np.int64)
  return np.linspace(0, total_frames - 1, sequence_length, dtype=np.int64)


class ValidationDataset(Dataset):
  """Dataset for processing a single video file (legacy / training helpers)."""

  def __init__(self, video_path: str, sequence_length: int = 60, transform=None):
    self.video_path = video_path
    self.transform = transform if transform else train_transforms
    self.sequence_length = sequence_length

  def __len__(self):
    return 1

  def __getitem__(self, idx):
    frames = []
    for i, frame in enumerate(self.frame_extract(self.video_path)):
      rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
      faces = detect_faces_opencv(rgb_frame)
      try:
        top, right, bottom, left = faces[0]
        frame_crop = rgb_frame[top:bottom, left:right, :]
      except (IndexError, ValueError):
        frame_crop = rgb_frame
      frame_crop = _clahe_rgb_lighting(frame_crop)
      frames.append(self.transform(frame_crop))
      if len(frames) == self.sequence_length:
        break
    if len(frames) < self.sequence_length:
      last_frame = frames[-1] if frames else torch.zeros(3, IM_SIZE, IM_SIZE)
      while len(frames) < self.sequence_length:
        frames.append(last_frame)
    frames = torch.stack(frames)
    frames = frames[: self.sequence_length]
    return frames.unsqueeze(0)

  def frame_extract(self, path: str) -> Generator[np.ndarray, None, None]:
    vid_obj = cv2.VideoCapture(path)
    success = True
    while success:
      success, image = vid_obj.read()
      if success:
        yield image
    vid_obj.release()


def preprocess_video(
  video_path: str,
  sequence_length: int,
  save_preprocessed: bool = False,
  output_dir: str = "temp_frames",
  face_focus: bool = True,
) -> tuple:
  """
  Preprocess video for model prediction.

  Improvements:
  - Uniform temporal sampling across the whole clip
  - CLAHE before Haar for faces; LAB lighting normalization on crops
  - Optional full-frame path when face_focus is False
  """
  preprocessed_images: List[str] = []
  face_cropped_images: List[str] = []

  if save_preprocessed and not os.path.exists(output_dir):
    os.makedirs(output_dir)

  cap = cv2.VideoCapture(video_path)
  if not cap.isOpened():
    raise ValueError("Could not open video file")

  total_reported = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
  width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) or 1
  height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) or 1

  frames_buffer: List[np.ndarray] = []
  if total_reported <= 0:
    while True:
      ret, frame = cap.read()
      if not ret:
        break
      frames_buffer.append(frame)
    cap.release()
    cap = None
    total_frames = len(frames_buffer)
    logger.info("[video] frame_count from sequential read: %s", total_frames)
  else:
    total_frames = total_reported
    logger.info("[video] reported frame_count=%s size=%sx%s", total_frames, width, height)

  if total_frames == 0:
    if cap is not None and cap.isOpened():
      cap.release()
    raise ValueError("Video contains no frames")

  indices = compute_uniform_frame_indices(total_frames, sequence_length)
  logger.info(
    "[video] uniform sample indices min=%s max=%s k=%s",
    int(indices.min()),
    int(indices.max()),
    len(indices),
  )

  padding = 40
  faces_found = 0
  processed_frames: List[torch.Tensor] = []

  def read_frame_at(index: int) -> Optional[np.ndarray]:
    if frames_buffer:
      idx = min(max(index, 0), len(frames_buffer) - 1)
      return frames_buffer[idx]
    if cap is None:
      return None
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(index))
    ret, frame = cap.read()
    if not ret:
      cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
      ret, frame = cap.read()
    return frame if ret else None

  for i, frame_idx in enumerate(indices):
    frame = read_frame_at(int(frame_idx))
    if frame is None:
      continue

    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

    if save_preprocessed:
      preprocessed_path = os.path.join(output_dir, f"frame_{i + 1}.png")
      cv2.imwrite(preprocessed_path, cv2.cvtColor(rgb_frame, cv2.COLOR_RGB2BGR))
      preprocessed_images.append(preprocessed_path)

    if face_focus:
      scale_factor = 0.5
      small_frame = cv2.resize(rgb_frame, (0, 0), fx=scale_factor, fy=scale_factor)
      face_locations_small = detect_faces_opencv(small_frame)
      if len(face_locations_small) > 0:
        top_s, right_s, bottom_s, left_s = face_locations_small[0]
        top = int(top_s / scale_factor)
        right = int(right_s / scale_factor)
        bottom = int(bottom_s / scale_factor)
        left = int(left_s / scale_factor)
        top = max(0, top - padding)
        bottom = min(rgb_frame.shape[0], bottom + padding)
        left = max(0, left - padding)
        right = min(rgb_frame.shape[1], right + padding)
        frame_face = rgb_frame[top:bottom, left:right]
        if save_preprocessed:
          face_path = os.path.join(output_dir, f"face_{i + 1}.png")
          cv2.imwrite(face_path, cv2.cvtColor(frame_face, cv2.COLOR_RGB2BGR))
          face_cropped_images.append(face_path)
        display_face = cv2.resize(frame_face, (224, 224))
        _, buffer = cv2.imencode(
          ".jpg",
          cv2.cvtColor(display_face, cv2.COLOR_RGB2BGR),
          [cv2.IMWRITE_JPEG_QUALITY, 85],
        )
        face_cropped_images.append(f"data:image/jpeg;base64,{base64.b64encode(buffer).decode('utf-8')}")
        faces_found += 1
        processed_frame = frame_face
      else:
        processed_frame = rgb_frame
        display_frame = cv2.resize(rgb_frame, (224, 224))
        _, buffer = cv2.imencode(
          ".jpg",
          cv2.cvtColor(display_frame, cv2.COLOR_RGB2BGR),
          [cv2.IMWRITE_JPEG_QUALITY, 85],
        )
        face_cropped_images.append(f"data:image/jpeg;base64,{base64.b64encode(buffer).decode('utf-8')}")
    else:
      processed_frame = rgb_frame
      display_frame = cv2.resize(rgb_frame, (224, 224))
      _, buffer = cv2.imencode(
        ".jpg",
        cv2.cvtColor(display_frame, cv2.COLOR_RGB2BGR),
        [cv2.IMWRITE_JPEG_QUALITY, 85],
      )
      face_cropped_images.append(f"data:image/jpeg;base64,{base64.b64encode(buffer).decode('utf-8')}")

    processed_frame = _clahe_rgb_lighting(processed_frame)
    transformed_frame = train_transforms(processed_frame)
    processed_frames.append(transformed_frame)

  if cap is not None and cap.isOpened():
    cap.release()

  if len(processed_frames) < sequence_length:
    last_frame = processed_frames[-1] if processed_frames else torch.zeros(3, IM_SIZE, IM_SIZE)
    while len(processed_frames) < sequence_length:
      processed_frames.append(last_frame)

  frames_tensor = torch.stack(processed_frames[:sequence_length])
  frames_tensor = frames_tensor.unsqueeze(0)

  logger.info("[video] faces_found=%s/%s face_focus=%s", faces_found, sequence_length, face_focus)
  return frames_tensor, preprocessed_images, face_cropped_images, faces_found


def predict(
  model,
  img_tensor: torch.Tensor,
  device: str = "cpu",
  *,
  use_tta: bool = True,
  temperature: Optional[float] = None,
) -> Tuple[int, float]:
  """
  Prediction with optional test-time augmentation and logit temperature scaling.

  TTA: horizontal flip + mild brightness on normalized tensors; logits averaged before softmax.
  Set env VIDEO_DISABLE_TTA=1 to skip (faster). VIDEO_LOGIT_TEMPERATURE overrides default ~1.18.
  """
  if temperature is None:
    temperature = float(os.getenv("VIDEO_LOGIT_TEMPERATURE", "1.18"))
  tta_off = os.getenv("VIDEO_DISABLE_TTA", "").lower() in ("1", "true", "yes")
  if not use_tta or tta_off:
    variants = [img_tensor]
  else:
    variants = [
      img_tensor,
      torch.flip(img_tensor, dims=[-1]),
      torch.clamp(img_tensor * 0.93, -4.0, 4.0),
      torch.clamp(img_tensor * 1.07, -4.0, 4.0),
    ]

  batch = torch.cat(variants, dim=0)
  if device == "cuda" and torch.cuda.is_available():
    batch = batch.cuda()
  else:
    batch = batch.cpu()

  with torch.no_grad():
    _, logits = model(batch)
    logits = logits / max(temperature, 1e-6)
    probs = torch.softmax(logits, dim=1)
    mean_probs = probs.mean(dim=0)

  pred = int(torch.argmax(mean_probs).item())
  confidence = float(mean_probs[pred].item() * 100.0)
  logger.info(
    "[video] predict TTA_views=%s temp=%.3f mean_probs=[%.4f, %.4f] pred=%s conf=%.2f",
    batch.shape[0],
    temperature,
    float(mean_probs[0].item()),
    float(mean_probs[1].item()),
    pred,
    confidence,
  )
  return pred, confidence
