import cv2
import numpy as np

def overlay_heatmap(image, heatmap, alpha=0.4):
    """
    Overlay a heatmap on an image using weighted blending.
    
    Args:
        image: Original image (BGR format from OpenCV)
        heatmap: Heatmap array (values 0-1)
        alpha: Blending weight for heatmap (0-1 range)
               If > 1, assumes percentage and converts to 0-1 range
    
    Returns:
        Blended image
    """
    # Handle percentage values (0-100) by converting to decimal (0-1)
    if alpha > 1:
        alpha = alpha / 100.0
    
    # Ensure alpha is within valid range
    alpha = max(0.0, min(1.0, alpha))
    
    heatmap = np.uint8(255 * heatmap)
    heatmap = cv2.applyColorMap(heatmap, cv2.COLORMAP_JET)

    overlayed = cv2.addWeighted(image, 1 - alpha,
                                 heatmap, alpha, 0)
    return overlayed
