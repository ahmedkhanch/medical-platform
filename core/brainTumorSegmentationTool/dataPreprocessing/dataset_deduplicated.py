import os
import json
import csv
from collections import defaultdict
from PIL import Image

import torch
from torch.utils.data import Dataset
import numpy as np
import albumentations as A
from albumentations.pytorch import ToTensorV2


class MedicalAugmentation:
    """Pipeline d'augmentation spécialisé pour les images médicales"""
    
    @staticmethod
    def get_train_transforms():
        """Transformations pour l'entraînement (avec augmentation)"""
        return A.Compose([
            # Rotations et flips (les tumeurs peuvent être orientées différemment)
            A.RandomRotate90(p=0.5),
            A.HorizontalFlip(p=0.3),
            A.Transpose(p=0.2),
            
            # Variations de luminosité/contraste (simule différentes machines IRM)
            A.RandomBrightnessContrast(
                brightness_limit=0.2,
                contrast_limit=0.2,
                p=0.5
            ),
            
            # Bruit gaussien (simule des artefacts)
            A.GaussNoise(var_limit=(10.0, 30.0), p=0.3),
            
            # Léger flou (simule des images moins nettes)
            A.GaussianBlur(blur_limit=(3, 5), p=0.2),
            
            # Normalisation (valeurs standards pour les modèles pré-entraînés)
            A.Normalize(
                mean=[0.485, 0.456, 0.406],
                std=[0.229, 0.224, 0.225]
            ),
            
            # Conversion en tenseur PyTorch
            ToTensorV2()
        ])
    
    @staticmethod
    def get_valid_transforms():
        """Transformations pour la validation (sans augmentation)"""
        return A.Compose([
            A.Normalize(
                mean=[0.485, 0.456, 0.406],
                std=[0.229, 0.224, 0.225]
            ),
            ToTensorV2()
        ])


class DeduplicatedMedicalDataset(Dataset):
    """
    Medical dataset loader that removes duplicate/near-duplicate images.
    
    For each cluster in similar_train.csv, keeps only one image (the first one).
    Applies augmentation to increase diversity.
    
    Logs statistics about the new dataset size.
    """

    def __init__(
        self,
        images_dir,
        annotation_file,
        similarity_csv=None,
        augmentation=True,
        verbose=True,
    ):
        """
        Args:
            images_dir: path to images folder
            annotation_file: path to annotations.coco.json
            similarity_csv: path to similar_train.csv (groups similar images)
            augmentation: if True, apply augmentation to increase diversity
            verbose: if True, print statistics
        """

        self.images_dir = images_dir
        self.verbose = verbose

        # Choisir les transformations selon le mode
        if augmentation:
            self.transform = MedicalAugmentation.get_train_transforms()
        else:
            self.transform = MedicalAugmentation.get_valid_transforms()

        # Load COCO annotation file
        with open(annotation_file, "r", encoding="utf-8") as f:
            coco = json.load(f)

        self.images = coco.get("images", [])
        self.annotations = coco.get("annotations", [])
        self.categories = coco.get("categories", [])

        # Category mapping
        self.catid_to_label = {}
        for c in self.categories:
            cid = int(c.get("id"))
            name = c.get("name", "")
            try:
                lab = int(name)
            except Exception:
                lab = 1 if "tumor" in name.lower() else 0
            self.catid_to_label[cid] = lab

        # Initialize labels
        self.image_labels = {int(img["id"]): 0 for img in self.images}
        for ann in self.annotations:
            image_id = int(ann["image_id"])
            category_id = int(ann["category_id"])
            label = self.catid_to_label.get(category_id, 1)
            self.image_labels[image_id] = max(self.image_labels.get(image_id, 0), label)

        # Sanity check
        img_ids = {int(img["id"]) for img in self.images}
        ann_image_ids = {int(ann["image_id"]) for ann in self.annotations}
        missing = ann_image_ids - img_ids
        if missing:
            raise ValueError(f"Annotations reference missing image_ids: {list(missing)[:10]}")

        # Load whitelist from similarity CSV
        self.whitelist = self._build_whitelist(similarity_csv)

        # Filter images: keep only whitelisted ones
        self.original_count = len(self.images)
        self.images = [img for img in self.images if img["file_name"] in self.whitelist]
        self.final_count = len(self.images)

        if self.verbose:
            self._print_stats()

    def _build_whitelist(self, similarity_csv):
        """
        Build whitelist of images to keep (one per cluster).
        If similarity_csv is None, keep all images (no deduplication).
        """
        whitelist = set()

        if similarity_csv is None:
            # No similarity data: keep all images
            for img in self.images:
                whitelist.add(img["file_name"])
            return whitelist

        # Read similarity CSV and group by cluster ID
        cluster_to_files = defaultdict(list)

        try:
            with open(similarity_csv, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    group_id = row["group_id"]
                    image_path = row["image_path"]
                    # Extract filename from full path
                    filename = os.path.basename(image_path)
                    cluster_to_files[group_id].append(filename)
        except Exception as e:
            if self.verbose:
                print(f"Warning: could not load similarity CSV: {e}")
            # Fallback: keep all
            for img in self.images:
                whitelist.add(img["file_name"])
            return whitelist

        # For each cluster, keep only the first file
        for group_id, filenames in cluster_to_files.items():
            if filenames:
                whitelist.add(filenames[0])

        # Also add images that are NOT in any cluster (unique images)
        all_clustered = set()
        for filenames in cluster_to_files.values():
            all_clustered.update(filenames)

        for img in self.images:
            if img["file_name"] not in all_clustered:
                whitelist.add(img["file_name"])

        return whitelist

    def _print_stats(self):
        """Print dataset statistics."""
        print("\n" + "=" * 70)
        print("DEDUPLICATION STATISTICS")
        print("=" * 70)
        print(f"Original dataset size:    {self.original_count} images")
        print(f"Final dataset size:       {self.final_count} images")
        print(f"Removed (duplicates):     {self.original_count - self.final_count} images")
        print(f"Reduction:                {100 * (1 - self.final_count / self.original_count):.1f}%")
        print(f"Augmentation enabled:     {'Yes' if self.transform else 'No'}")
        
        # Class balance
        label_counts = defaultdict(int)
        for img in self.images:
            image_id = int(img["id"])
            label = self.image_labels.get(image_id, 0)
            label_counts[label] += 1
        
        print("\nClass distribution:")
        for label in sorted(label_counts.keys()):
            count = label_counts[label]
            pct = 100 * count / len(self.images)
            print(f"  Label {label}: {count} images ({pct:.1f}%)")
        print("=" * 70 + "\n")

    def __len__(self):
        return len(self.images)

    def __getitem__(self, idx):
        img_info = self.images[idx]
        img_path = os.path.join(self.images_dir, img_info["file_name"])

        if not os.path.exists(img_path):
            raise FileNotFoundError(f"Image not found: {img_path}")

        # Load image
        image = Image.open(img_path).convert("RGB")
        
        # Convert PIL to numpy array for Albumentations
        image_np = np.array(image)
        
        image_id = int(img_info["id"])
        label = self.image_labels.get(image_id, 0)

        # Apply transformations
        if self.transform:
            augmented = self.transform(image=image_np)
            image_tensor = augmented['image']
        else:
            # Fallback: simple ToTensor
            from torchvision import transforms
            image_tensor = transforms.ToTensor()(image)

        return image_tensor, torch.tensor(label, dtype=torch.long)


# Helper function to create deduped datasets
def create_deduped_datasets(
    db_img_root=os.path.join("app", "tools", "brainTumorSegmentationTool", "dataset"),
    similarity_csv="tools/similar_train.csv",
    batch_size=32,
    augmentation=True,
):
    """
    Create train/test/valid dataloaders with deduplication applied.
    
    Args:
        db_img_root: root directory of DB_img
        similarity_csv: path to similar_train.csv
        batch_size: batch size for dataloaders
        augmentation: apply augmentation (only to train)
    
    Returns:
        dict with 'train', 'test', 'valid' DataLoaders and 'datasets' dict
    """
    from torch.utils.data import DataLoader

    splits = {
        "train": (
            os.path.join(db_img_root, "train"),
            os.path.join(db_img_root, "train", "_annotations.coco.json"),
        ),
        "test": (
            os.path.join(db_img_root, "test"),
            os.path.join(db_img_root, "test", "_annotations.coco.json"),
        ),
        "valid": (
            os.path.join(db_img_root, "valid"),
            os.path.join(db_img_root, "valid", "_annotations.coco.json"),
        ),
    }

    datasets = {}
    loaders = {}

    for split_name, (img_dir, anno_file) in splits.items():
        # Only apply similarity CSV to train; test/valid use standard loading
        sim_csv = similarity_csv if split_name == "train" else None
        aug = augmentation if split_name == "train" else False

        print(f"\n📁 Chargement du dataset {split_name}...")
        datasets[split_name] = DeduplicatedMedicalDataset(
            images_dir=img_dir,
            annotation_file=anno_file,
            similarity_csv=sim_csv,
            augmentation=aug,
            verbose=True,
        )

        loaders[split_name] = DataLoader(
            datasets[split_name],
            batch_size=batch_size,
            shuffle=(split_name == "train"),
            num_workers=4,
            pin_memory=True,  # Accélère le transfert vers GPU
        )

    return {"loaders": loaders, "datasets": datasets}


if __name__ == "__main__":
    # Quick test
    data = create_deduped_datasets(
        db_img_root=os.path.join("app", "tools", "brainTumorSegmentationTool", "dataset"),
        similarity_csv="tools/similar_train.csv",
        batch_size=16,
        augmentation=True,
    )

    print("\n✅ DataLoaders created successfully!")
    print(f"Train batches: {len(data['loaders']['train'])}")
    print(f"Test batches: {len(data['loaders']['test'])}")
    print(f"Valid batches: {len(data['loaders']['valid'])}")

