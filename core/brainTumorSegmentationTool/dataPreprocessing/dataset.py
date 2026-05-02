import os
import json
from PIL import Image

import torch
from torch.utils.data import Dataset
from torchvision import transforms

class MedicalDataset(Dataset):
    def __init__(self, images_dir, annotation_file, transform=None):
        """
        images_dir: path to images folder
        annotation_file: path to annotations.coco.json
        transform: image transformations
        """
        
        self.images_dir = images_dir
        # Ensure ToTensor is always applied
        def _build_transform(transform):
            if transform is None:
                return transforms.Compose([transforms.ToTensor()])
            if isinstance(transform, transforms.Compose):
                tlist = list(transform.transforms)
            else:
                tlist = [transform]
            # add ToTensor if not present
            if not any(t.__class__.__name__ == "ToTensor" for t in tlist):
                tlist.append(transforms.ToTensor())
            return transforms.Compose(tlist)

        self.transform = _build_transform(transform)

        # Load COCO annotation file
        with open(annotation_file, "r", encoding="utf-8") as f:
            coco = json.load(f)

        # Store images/annotations/categories
        self.images = coco.get("images", [])
        self.annotations = coco.get("annotations", [])
        self.categories = coco.get("categories", [])

        # Build category_id -> label mapping (try to parse category name as int)
        # e.g. name '0' -> label 0, name '1' -> label 1; fallback: 'tumor' -> 1
        self.catid_to_label = {}
        for c in self.categories:
            cid = int(c.get("id"))
            name = c.get("name", "")
            try:
                lab = int(name)
            except Exception:
                lab = 1 if "tumor" in name.lower() else 0
            self.catid_to_label[cid] = lab

        # Initialize all images as negative (0)
        self.image_labels = {int(img["id"]): 0 for img in self.images}

        # Set image label to the max label across its annotations
        for ann in self.annotations:
            image_id = int(ann["image_id"])
            category_id = int(ann["category_id"])
            label = self.catid_to_label.get(category_id, 1)
            self.image_labels[image_id] = max(self.image_labels.get(image_id, 0), label)

        # Sanity check: annotations referencing missing images
        img_ids = {int(img["id"]) for img in self.images}
        ann_image_ids = {int(ann["image_id"]) for ann in self.annotations}
        missing = ann_image_ids - img_ids
        if missing:
            raise ValueError(f"Annotations reference missing image_ids: {list(missing)[:10]}")

    def __len__(self):
        return len(self.images)
    def __getitem__(self, idx):
        # Get image info
        img_info = self.images[idx]
        img_path = os.path.join(self.images_dir, img_info["file_name"])

        if not os.path.exists(img_path):
            raise FileNotFoundError(f"Image not found: {img_path}")

        # Load image
        image = Image.open(img_path).convert("RGB")

        # Get label
        image_id = int(img_info["id"])
        label = self.image_labels.get(image_id, 0)

        # Apply transformations
        if self.transform:
            image = self.transform(image)

        return image, torch.tensor(label, dtype=torch.long)
