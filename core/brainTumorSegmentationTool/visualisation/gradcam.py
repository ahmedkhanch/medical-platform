# gradcam.py

import torch
import torch.nn.functional as F


class GradCAM:
    def __init__(self, model, target_layer):
        """
        model: trained CNN model
        target_layer: last convolution layer (e.g. model.layer4[-1])
        """
        self.model = model
        self.target_layer = target_layer

        self.gradients = None
        self.activations = None

        self._register_hooks()

    def _register_hooks(self):
        # Save feature maps (forward pass)
        def forward_hook(module, input, output):
            self.activations = output

        # Save gradients (backward pass)
        def backward_hook(module, grad_input, grad_output):
            self.gradients = grad_output[0]

        self.target_layer.register_forward_hook(forward_hook)
        self.target_layer.register_backward_hook(backward_hook)

    def generate(self, input_tensor, class_index=None):
        """
        input_tensor: image tensor (1, C, H, W)
        returns: heatmap (H', W')
        """
        self.model.eval()

        # Forward pass
        output = self.model(input_tensor)

        # Choose predicted class if none provided
        if class_index is None:
            class_index = torch.argmax(output, dim=1).item()

        # Backpropagate class score
        self.model.zero_grad()
        output[0, class_index].backward()

        gradients = self.gradients[0]     # (C, H, W)
        activations = self.activations[0] # (C, H, W)

        # Channel importance weights
        weights = torch.mean(gradients, dim=(1, 2))

        # Weighted combination
        cam = torch.zeros(activations.shape[1:], device=activations.device)
        for i, w in enumerate(weights):
            cam += w * activations[i]

        # Keep positive influence only
        cam = F.relu(cam)

        # Normalize to [0,1]
        cam -= cam.min()
        cam /= cam.max() + 1e-8

        return cam.detach().cpu().numpy()
