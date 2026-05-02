import os

import torch
import torch.nn as nn
import torch.optim as optim
from torch.utils.data import DataLoader
from collections import Counter

from cnn_model import get_model
from dataPreprocessing.dataset_deduplicated import create_deduped_datasets
from sklearn.metrics import confusion_matrix, precision_score, recall_score, f1_score


def calculate_class_weights(dataset):
    """
    Calcule les poids pour équilibrer les classes
    Les classes minoritaires auront un poids plus élevé
    """
    print("\n📊 Calcul des poids des classes...")
    
    # Récupérer tous les labels
    labels = []
    for _, label in dataset:
        if torch.is_tensor(label):
            labels.append(label.item())
        else:
            labels.append(label)
    
    # Compter les occurrences
    labels_tensor = torch.tensor(labels)
    class_counts = torch.bincount(labels_tensor)
    total = len(labels)
    
    # Formule : poids = total / (nombre_de_classes * count_classe)
    # Les classes rares reçoivent un poids > 1, les classes fréquentes < 1
    num_classes = len(class_counts)
    weights = total / (num_classes * class_counts.float())
    
    # Normaliser pour que la somme des poids = nombre_de_classes
    weights = weights / weights.sum() * num_classes
    
    print(f"   Distribution: {dict(zip(range(num_classes), class_counts.tolist()))}")
    print(f"   Poids calculés: {weights.tolist()}")
    
    return weights


def train_one_epoch(model, dataloader, criterion, optimizer, device):
    model.train()
    running_loss = 0.0
    correct = 0
    total = 0

    for images, labels in dataloader:
        images = images.to(device)
        labels = labels.to(device)

        optimizer.zero_grad()

        outputs = model(images)
        loss = criterion(outputs, labels)
        loss.backward()
        optimizer.step()

        running_loss += loss.item()

        _, predicted = torch.max(outputs, 1)
        total += labels.size(0)
        correct += (predicted == labels).sum().item()

    avg_loss = running_loss / len(dataloader)
    accuracy = correct / total

    return avg_loss, accuracy


def evaluate(model, dataloader, criterion, device):
    model.eval()
    running_loss = 0

    all_preds = []
    all_labels = []

    with torch.no_grad():
        for images, labels in dataloader:
            images, labels = images.to(device), labels.to(device)

            outputs = model(images)
            loss = criterion(outputs, labels)
            running_loss += loss.item()

            _, preds = torch.max(outputs, 1)

            all_preds.extend(preds.cpu().numpy())
            all_labels.extend(labels.cpu().numpy())

    acc = sum(p == l for p, l in zip(all_preds, all_labels)) / len(all_labels)

    precision = precision_score(all_labels, all_preds, zero_division=0)
    recall    = recall_score(all_labels, all_preds, zero_division=0)
    f1        = f1_score(all_labels, all_preds, zero_division=0)

    cm = confusion_matrix(all_labels, all_preds)

    return (
        running_loss / len(dataloader),
        acc,
        precision,
        recall,
        f1,
        cm
    )


def print_label_distribution(dataset, name):
    """Affiche la distribution des labels"""
    cnt = Counter()
    for _, label in dataset:
        if torch.is_tensor(label):
            cnt[int(label.item())] += 1
        else:
            cnt[int(label)] += 1
    print(f"{name} label distribution: {dict(cnt)}")


def main():
    # ----------------------------
    # Device
    # ----------------------------
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Using device: {device}")

    # ----------------------------
    # Datasets (with deduplication & augmentation)
    # ----------------------------
    data = create_deduped_datasets(
        db_img_root=os.path.join("app", "tools", "brainTumorSegmentationTool", "dataset"),
        similarity_csv="tools/similar_train.csv",
        batch_size=8,
        augmentation=True
    )
    
    train_dataset = data['datasets']['train']
    val_dataset = data['datasets']['valid']
    test_dataset = data['datasets']['test']
    
    train_loader = data['loaders']['train']
    val_loader = data['loaders']['valid']
    test_loader = data['loaders']['test']

    # ----------------------------
    # Afficher la distribution des classes
    # ----------------------------
    print("\n" + "="*50)
    print("DISTRIBUTION DES CLASSES")
    print("="*50)
    print_label_distribution(train_dataset, "Train")
    print_label_distribution(val_dataset,   "Val")
    print_label_distribution(test_dataset,  "Test")

    # ----------------------------
    # Calculer les poids pour équilibrer les classes
    # ----------------------------
    class_weights = calculate_class_weights(train_dataset).to(device)
    print(f"\n✅ Poids finaux: {class_weights.cpu().tolist()}")

    # ----------------------------
    # Model
    # ----------------------------
    model = get_model(num_classes=2)
    model.to(device)

    # ----------------------------
    # Loss avec poids (LA SOLUTION !)
    # ----------------------------
    criterion = nn.CrossEntropyLoss(weight=class_weights)  # ← LA SEULE LIGNE QUI CHANGE
    optimizer = optim.Adam(model.parameters(), lr=1e-4)

    # ----------------------------
    # Training
    # ----------------------------
    num_epochs = 10

    print("\n" + "="*50)
    print("DÉBUT DE L'ENTRAÎNEMENT")
    print("="*50)

    for epoch in range(num_epochs):
        train_loss, train_acc = train_one_epoch(
            model, train_loader, criterion, optimizer, device
        )

        val_loss, val_acc, val_prec, val_rec, val_f1, val_cm = evaluate(
            model, val_loader, criterion, device
        )

        print(f"\nEpoch [{epoch+1}/{num_epochs}]")
        print(f"  Train Loss: {train_loss:.4f} | Train Acc: {train_acc:.4f}")
        print(f"  Val   Loss: {val_loss:.4f} | Val   Acc: {val_acc:.4f}")
        print(f"  Val   Prec: {val_prec:.4f} | Rec: {val_rec:.4f} | F1: {val_f1:.4f}")
        print("  Val Confusion Matrix:")
        print(val_cm)

    # ----------------------------
    # Test evaluation
    # ----------------------------
    print("\n" + "="*50)
    print("ÉVALUATION FINALE SUR LE TEST")
    print("="*50)
    
    test_loss, test_acc, test_prec, test_rec, test_f1, test_cm = evaluate(
        model, test_loader, criterion, device
    )

    print(f"  Test Loss: {test_loss:.4f}")
    print(f"  Test Acc : {test_acc:.4f}")
    print(f"  Test Prec: {test_prec:.4f}")
    print(f"  Test Rec : {test_rec:.4f}")
    print(f"  Test F1  : {test_f1:.4f}")
    print("  Test Confusion Matrix:")
    print(test_cm)

    # ----------------------------
    # Save model
    # ----------------------------
    torch.save(model.state_dict(), "resnet_tumor_classifier.pth")
    print("\n✅ Modèle sauvegardé dans resnet_tumor_classifier.pth")


if __name__ == "__main__":
    main()
