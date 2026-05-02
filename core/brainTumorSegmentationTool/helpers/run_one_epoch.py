import os
import sys
# ensure project root is on sys.path so imports like 'tools.*' work when running script
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import torch
import torch.nn as nn
import torch.optim as optim
from torch.utils.data import DataLoader
from collections import Counter

from cnn_model import get_model
from dataPreprocessing.dataset import MedicalDataset
from trainer import train_one_epoch, evaluate


def print_label_distribution(dataset, name):
    cnt = Counter()
    for _, label in dataset:
        cnt[int(label.item() if hasattr(label, 'item') else label)] += 1
    print(f"{name} label distribution: {dict(cnt)}")


if __name__ == '__main__':
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Using device: {device}")

    train_dataset = MedicalDataset(
        images_dir=os.path.join("tools","DB_img","train","images"),
        annotation_file=os.path.join("tools","DB_img","train","_annotations.coco.json")
    )

    val_dataset = MedicalDataset(
        images_dir=os.path.join("tools","DB_img","valid","images"),
        annotation_file=os.path.join("tools","DB_img","valid","_annotations.coco.json")
    )

    test_dataset = MedicalDataset(
        images_dir=os.path.join("tools","DB_img","test","images"),
        annotation_file=os.path.join("tools","DB_img","test","_annotations.coco.json")
    )

    print_label_distribution(train_dataset, "Train")
    print_label_distribution(val_dataset, "Val")
    print_label_distribution(test_dataset, "Test")

    train_loader = DataLoader(train_dataset, batch_size=16, shuffle=True, num_workers=0)
    val_loader = DataLoader(val_dataset, batch_size=32, shuffle=False, num_workers=0)
    test_loader = DataLoader(test_dataset, batch_size=32, shuffle=False, num_workers=0)

    model = get_model(num_classes=2)
    model.to(device)

    criterion = nn.CrossEntropyLoss()
    optimizer = optim.Adam(model.parameters(), lr=1e-4)

    print('\nRunning 1 training epoch...')
    train_loss, train_acc = train_one_epoch(model, train_loader, criterion, optimizer, device)

    val_loss, val_acc, val_prec, val_rec, val_f1, val_cm = evaluate(model, val_loader, criterion, device)

    print(f"Epoch [1/1]")
    print(f"  Train Loss: {train_loss:.4f} | Train Acc: {train_acc:.4f}")
    print(f"  Val   Loss: {val_loss:.4f} | Val   Acc: {val_acc:.4f} | Val   Prec: {val_prec:.4f} | Val   Rec: {val_rec:.4f} | Val   F1: {val_f1:.4f}")
    print("  Val Confusion Matrix:")
    print(val_cm)

    test_loss, test_acc, test_prec, test_rec, test_f1, test_cm = evaluate(model, test_loader, criterion, device)
    print('\nTest Results')
    print(f"  Test Loss: {test_loss:.4f}")
    print(f"  Test Acc : {test_acc:.4f}")
    print(f"  Test Prec: {test_prec:.4f}")
    print(f"  Test Rec : {test_rec:.4f}")
    print(f"  Test F1  : {test_f1:.4f}")
    print('  Test Confusion Matrix:')
    print(test_cm)
