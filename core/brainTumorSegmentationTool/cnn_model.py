import torch
import torch.nn as nn
from torchvision import models


# -------------------------------------------------
# Device selection (CPU or GPU)
# -------------------------------------------------
device = torch.device("cuda" if torch.cuda.is_available() else "cpu")


# -------------------------------------------------
# CNN Model using ResNet
# -------------------------------------------------
class CNNModel(nn.Module):
    def __init__(self, num_classes):
        super(CNNModel, self).__init__()

        # Load pretrained ResNet18
        self.model = models.resnet18(pretrained=True)

        # Replace the final fully connected layer
        in_features = self.model.fc.in_features
        self.model.fc = nn.Linear(in_features, num_classes)

    def forward(self, x):
        return self.model(x)


# -------------------------------------------------
# Function to create and return the model
# -------------------------------------------------
def get_model(num_classes):
    model = CNNModel(num_classes)
    model = model.to(device)
    return model



