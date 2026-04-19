"""
Dataset loader for deepfake video training.
Loads video dataset, extracts frames, maps labels, and provides PyTorch DataLoader.
Uses the same preprocessing pipeline as inference (preprocessing.py) for compatibility.
"""

import os
import glob
from typing import List, Tuple, Optional, Generator

import cv2
import numpy as np
import torch
from torch.utils.data import Dataset, DataLoader

# Reuse preprocessing pipeline for compatibility with inference
from preprocessing import (
    train_transforms,
    detect_faces_opencv,
    IM_SIZE,
)


def frame_extract(path: str) -> Generator[np.ndarray, None, None]:
    """Extract frames from a video file."""
    vid = cv2.VideoCapture(path)
    success = True
    while success:
        success, image = vid.read()
        if success:
            yield image
    vid.release()


def discover_videos(
    data_root: str,
    real_subdirs: Optional[List[str]] = None,
    fake_subdirs: Optional[List[str]] = None,
    extensions: Tuple[str, ...] = (".mp4", ".avi", ".mov", ".mkv"),
) -> List[Tuple[str, int]]:
    """
    Discover video paths and labels from directory structure.

    Expected layout (optional):
        data_root/
            real/   or  real_face/   -> label 1
            fake/   or  fake_face/   -> label 0

    Args:
        data_root: Root directory containing video files or subdirs.
        real_subdirs: Subdirectory names that indicate REAL (e.g. ["real", "real_face"]).
        fake_subdirs: Subdirectory names that indicate FAKE (e.g. ["fake", "fake_face"]).
        extensions: Video file extensions to include.

    Returns:
        List of (video_path, label) with label in {0, 1}.
    """
    if real_subdirs is None:
        real_subdirs = ["real", "real_face", "REAL", "Real"]
    if fake_subdirs is None:
        fake_subdirs = ["fake", "fake_face", "FAKE", "Fake"]

    pairs: List[Tuple[str, int]] = []

    for subdir in os.listdir(data_root):
        subpath = os.path.join(data_root, subdir)
        if not os.path.isdir(subpath):
            continue
        subdir_lower = subdir.lower()
        is_real = any(r.lower() in subdir_lower for r in real_subdirs)
        is_fake = any(f.lower() in subdir_lower for f in fake_subdirs)
        label = 1 if is_real else (0 if is_fake else -1)
        if label < 0:
            continue
        for ext in extensions:
            for path in glob.glob(os.path.join(subpath, "*" + ext)):
                pairs.append((os.path.abspath(path), label))

    return pairs


class VideoDeepfakeDataset(Dataset):
    """
    PyTorch Dataset for video deepfake classification.
    Loads videos, extracts frames with face cropping and normalization,
    and returns (frames_tensor, label) compatible with Model in model_utils.
    """

    def __init__(
        self,
        video_paths: List[str],
        labels: List[int],
        sequence_length: int = 20,
        transform=None,
    ):
        """
        Args:
            video_paths: List of paths to video files.
            labels: List of integer labels (0=FAKE, 1=REAL).
            sequence_length: Number of frames per sample (e.g. 10, 20, 40, 60, 80, 100).
            transform: Torchvision transform; defaults to train_transforms from preprocessing.
        """
        assert len(video_paths) == len(labels)
        self.video_paths = video_paths
        self.labels = labels
        self.sequence_length = sequence_length
        self.transform = transform if transform is not None else train_transforms

    def __len__(self) -> int:
        return len(self.video_paths)

    def _extract_frames_for_video(self, path: str) -> torch.Tensor:
        """Extract and preprocess frames from one video. Returns (sequence_length, 3, H, W)."""
        frames = []
        padding = 40
        for i, frame in enumerate(frame_extract(path)):
            if len(frames) >= self.sequence_length:
                break
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            scale_factor = 0.5
            small = cv2.resize(rgb, (0, 0), fx=scale_factor, fy=scale_factor)
            face_locs = detect_faces_opencv(small)
            if face_locs:
                t, r, b, l = face_locs[0]
                t = int(t / scale_factor)
                r = int(r / scale_factor)
                b = int(b / scale_factor)
                l = int(l / scale_factor)
                t = max(0, t - padding)
                b = min(rgb.shape[0], b + padding)
                l = max(0, l - padding)
                r = min(rgb.shape[1], r + padding)
                crop = rgb[t:b, l:r, :]
            else:
                crop = rgb
            frames.append(self.transform(crop))
        if len(frames) < self.sequence_length:
            last = frames[-1] if frames else torch.zeros(3, IM_SIZE, IM_SIZE)
            while len(frames) < self.sequence_length:
                frames.append(last)
        stacked = torch.stack(frames[: self.sequence_length])
        return stacked

    def __getitem__(self, idx: int) -> Tuple[torch.Tensor, torch.Tensor]:
        path = self.video_paths[idx]
        label = self.labels[idx]
        frames = self._extract_frames_for_video(path)
        # Model expects (batch, seq, C, H, W) -> add batch dim in collate
        return frames, torch.tensor(label, dtype=torch.long)


def get_dataloaders(
    data_root: str,
    sequence_length: int = 20,
    batch_size: int = 4,
    val_ratio: float = 0.2,
    num_workers: int = 0,
    real_subdirs: Optional[List[str]] = None,
    fake_subdirs: Optional[List[str]] = None,
) -> Tuple[DataLoader, DataLoader, int]:
    """
    Build train and validation DataLoaders from a root directory.

    Args:
        data_root: Root directory (subdirs like real/, fake/ or real_face/, fake_face/).
        sequence_length: Frames per video (must match model; e.g. 10, 20, 40, 60, 80, 100).
        batch_size: Batch size for training.
        val_ratio: Fraction of data to use for validation (0.0 to 1.0).
        num_workers: DataLoader workers (0 for main process only).
        real_subdirs: Subdir names for REAL class.
        fake_subdirs: Subdir names for FAKE class.

    Returns:
        (train_loader, val_loader, num_classes)
    """
    pairs = discover_videos(data_root, real_subdirs=real_subdirs, fake_subdirs=fake_subdirs)
    if not pairs:
        raise FileNotFoundError(
            f"No labeled videos found under {data_root}. "
            "Expected subdirs such as 'real' and 'fake' containing video files."
        )
    paths = [p for p, _ in pairs]
    labels = [l for _, l in pairs]

    # Shuffle and split
    indices = np.random.permutation(len(paths))
    n_val = max(1, int(len(paths) * val_ratio))
    val_idx = indices[:n_val]
    train_idx = indices[n_val:]

    train_paths = [paths[i] for i in train_idx]
    train_labels = [labels[i] for i in train_idx]
    val_paths = [paths[i] for i in val_idx]
    val_labels = [labels[i] for i in val_idx]

    train_ds = VideoDeepfakeDataset(train_paths, train_labels, sequence_length=sequence_length)
    val_ds = VideoDeepfakeDataset(val_paths, val_labels, sequence_length=sequence_length)

    train_loader = DataLoader(
        train_ds,
        batch_size=batch_size,
        shuffle=True,
        num_workers=num_workers,
        pin_memory=True,
        drop_last=True,
    )
    val_loader = DataLoader(
        val_ds,
        batch_size=batch_size,
        shuffle=False,
        num_workers=num_workers,
        pin_memory=True,
    )
    return train_loader, val_loader, 2


def get_dataloaders_from_lists(
    train_paths: List[str],
    train_labels: List[int],
    val_paths: List[str],
    val_labels: List[int],
    sequence_length: int = 20,
    batch_size: int = 4,
    num_workers: int = 0,
) -> Tuple[DataLoader, DataLoader]:
    """Build train and val DataLoaders from explicit path/label lists."""
    train_ds = VideoDeepfakeDataset(train_paths, train_labels, sequence_length=sequence_length)
    val_ds = VideoDeepfakeDataset(val_paths, val_labels, sequence_length=sequence_length)
    train_loader = DataLoader(
        train_ds,
        batch_size=batch_size,
        shuffle=True,
        num_workers=num_workers,
        pin_memory=True,
        drop_last=True,
    )
    val_loader = DataLoader(
        val_ds,
        batch_size=batch_size,
        shuffle=False,
        num_workers=num_workers,
        pin_memory=True,
    )
    return train_loader, val_loader
