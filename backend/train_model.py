"""
Mathematical training pipeline for the deepfake detection model.
Uses CrossEntropyLoss, Adam optimizer, StepLR scheduler, and early stopping.
Saves trained weights compatible with existing load_model() inference.
"""

import argparse
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import torch
import torch.nn as nn
import torch.optim as optim

from model_utils import Model
from dataset_loader import get_dataloaders


# ---------------------------------------------------------------------------
# Device
# ---------------------------------------------------------------------------
def get_device() -> str:
    """Automatically detect device (GPU or CPU)."""
    return "cuda" if torch.cuda.is_available() else "cpu"


# ---------------------------------------------------------------------------
# Training loop
# ---------------------------------------------------------------------------
def train_one_epoch(
    model: nn.Module,
    train_loader,
    criterion: nn.Module,
    optimizer: optim.Optimizer,
    device: str,
) -> float:
    """One epoch: forward, loss, backward, step. Returns average training loss."""
    model.train()
    total_loss = 0.0
    n_batches = 0
    for inputs, labels in train_loader:
        inputs = inputs.to(device)
        labels = labels.to(device)
        optimizer.zero_grad()
        _, logits = model(inputs)
        loss = criterion(logits, labels)
        loss.backward()
        optimizer.step()
        total_loss += loss.item()
        n_batches += 1
    return total_loss / max(n_batches, 1)


@torch.no_grad()
def validate(model: nn.Module, val_loader, criterion: nn.Module, device: str) -> float:
    """Compute average validation loss."""
    model.eval()
    total_loss = 0.0
    n_batches = 0
    for inputs, labels in val_loader:
        inputs = inputs.to(device)
        labels = labels.to(device)
        _, logits = model(inputs)
        loss = criterion(logits, labels)
        total_loss += loss.item()
        n_batches += 1
    return total_loss / max(n_batches, 1)


def compute_accuracy(model: nn.Module, data_loader, device: str) -> float:
    """Compute classification accuracy (0-100)."""
    model.eval()
    correct = 0
    total = 0
    with torch.no_grad():
        for inputs, labels in data_loader:
            inputs = inputs.to(device)
            labels = labels.to(device)
            _, logits = model(inputs)
            _, preds = torch.max(logits, 1)
            total += labels.size(0)
            correct += (preds == labels).sum().item()
    return 100.0 * correct / total if total else 0.0


# ---------------------------------------------------------------------------
# Early stopping
# ---------------------------------------------------------------------------
class EarlyStopping:
    def __init__(self, patience: int = 5, min_delta: float = 1e-4):
        self.patience = patience
        self.min_delta = min_delta
        self.counter = 0
        self.best_loss = None

    def __call__(self, val_loss: float) -> bool:
        """Returns True if training should stop."""
        if self.best_loss is None:
            self.best_loss = val_loss
            return False
        if val_loss >= self.best_loss - self.min_delta:
            self.counter += 1
            if self.counter >= self.patience:
                return True
        else:
            self.best_loss = val_loss
            self.counter = 0
        return False


# ---------------------------------------------------------------------------
# Loss visualization
# ---------------------------------------------------------------------------
def plot_loss_curves(
    train_losses: list,
    val_losses: list,
    save_path: str = "training_loss.png",
) -> None:
    """Plot training and validation loss curves and save to file."""
    plt.figure(figsize=(8, 5))
    epochs = range(1, len(train_losses) + 1)
    plt.plot(epochs, train_losses, "b-", label="Training loss")
    plt.plot(epochs, val_losses, "r-", label="Validation loss")
    plt.xlabel("Epoch")
    plt.ylabel("Loss")
    plt.title("Training and Validation Loss")
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig(save_path, dpi=150)
    plt.close()
    print(f"Loss plot saved to {save_path}")


# ---------------------------------------------------------------------------
# Main training
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="Train deepfake detection model")
    parser.add_argument(
        "--data_root",
        type=str,
        default="data",
        help="Root directory containing real/ and fake/ (or similar) video subdirs",
    )
    parser.add_argument("--sequence_length", type=int, default=20, help="Frames per video (e.g. 10, 20, 40, 60, 80, 100)")
    parser.add_argument("--batch_size", type=int, default=4, help="Training batch size")
    parser.add_argument("--epochs", type=int, default=50, help="Max training epochs")
    parser.add_argument("--lr", type=float, default=0.0001, help="Adam learning rate")
    parser.add_argument("--val_ratio", type=float, default=0.2, help="Fraction of data for validation")
    parser.add_argument("--patience", type=int, default=5, help="Early stopping patience (epochs)")
    parser.add_argument("--models_dir", type=str, default="models", help="Directory to save .pt weights")
    parser.add_argument("--plot_path", type=str, default="training_loss.png", help="Path for loss plot")
    parser.add_argument("--num_workers", type=int, default=0, help="DataLoader workers")
    args = parser.parse_args()

    device = get_device()
    print(f"Using device: {device}")

    # Data
    try:
        train_loader, val_loader, num_classes = get_dataloaders(
            data_root=args.data_root,
            sequence_length=args.sequence_length,
            batch_size=args.batch_size,
            val_ratio=args.val_ratio,
            num_workers=args.num_workers,
        )
    except FileNotFoundError as e:
        print(str(e))
        print("Training requires a dataset. Create directories e.g. data/real/ and data/fake/ with video files.")
        sys.exit(1)

    # Model (same architecture as inference)
    model = Model(num_classes=num_classes)
    model = model.to(device)

    # Loss and optimizer
    criterion = nn.CrossEntropyLoss()
    optimizer = optim.Adam(model.parameters(), lr=args.lr)
    scheduler = optim.lr_scheduler.StepLR(optimizer, step_size=5, gamma=0.1)

    early_stopping = EarlyStopping(patience=args.patience)
    train_losses = []
    val_losses = []

    os.makedirs(args.models_dir, exist_ok=True)

    for epoch in range(1, args.epochs + 1):
        train_loss = train_one_epoch(model, train_loader, criterion, optimizer, device)
        val_loss = validate(model, val_loader, criterion, device)
        scheduler.step()
        train_losses.append(train_loss)
        val_losses.append(val_loss)

        train_acc = compute_accuracy(model, train_loader, device)
        val_acc = compute_accuracy(model, val_loader, device)

        print(
            f"Epoch {epoch:3d} | train_loss={train_loss:.4f} val_loss={val_loss:.4f} | "
            f"train_acc={train_acc:.1f}% val_acc={val_acc:.1f}%"
        )

        if early_stopping(val_loss):
            print(f"Early stopping at epoch {epoch}")
            break

    # Final accuracy for save filename (validation accuracy)
    final_val_acc = compute_accuracy(model, val_loader, device)
    acc_str = f"{int(round(final_val_acc))}"
    save_name = f"model_{acc_str}_acc_{args.sequence_length}_frames.pt"
    save_path = os.path.join(args.models_dir, save_name)
    torch.save(model.state_dict(), save_path)
    print(f"Model saved to {save_path} (compatible with load_model())")

    plot_loss_curves(train_losses, val_losses, save_path=args.plot_path)


if __name__ == "__main__":
    main()
