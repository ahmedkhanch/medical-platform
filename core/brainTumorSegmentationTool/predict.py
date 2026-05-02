import os
import sys
import argparse
import cv2
import numpy as np
from PIL import Image
import logging
from datetime import datetime

import torch
from torchvision import transforms

from cnn_model import get_model
from visualisation.gradcam import GradCAM
from visualisation.overlay import overlay_heatmap


# Configuration du logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    filename='medical_predictions.log'
)
logger = logging.getLogger(__name__)


class MRIPredictor:
    def __init__(self, model_path, device=None):
        """
        Initialize predictor with trained model.
        
        Args:
            model_path: path to model checkpoint (.pth)
            device: 'cuda' or 'cpu'
        """
        self.model_path = model_path
        self.device = device or ('cuda' if torch.cuda.is_available() else 'cpu')
        
        try:
            # Vérifier que le fichier modèle existe
            if not os.path.exists(model_path):
                raise FileNotFoundError(f"Modèle non trouvé: {model_path}")
            
            # Charger le modèle
            self.model = get_model(num_classes=2)
            state_dict = torch.load(model_path, map_location=self.device)
            self.model.load_state_dict(state_dict)
            self.model.to(self.device)
            self.model.eval()
            
            # Setup Grad-CAM on last conv layer (ResNet18 wrapped in CNNModel)
            self.grad_cam = GradCAM(self.model, self.model.model.layer4[-1])
            
            # Preprocessing
            self.transform = transforms.Compose([
                transforms.ToTensor(),
            ])
            
            # Class labels
            self.class_names = {0: 'Normal', 1: 'Tumor'}
            
            logger.info(f"✅ Modèle chargé depuis {model_path}")
            logger.info(f"📱 Appareil: {self.device}")
            print(f"✅ Modèle chargé depuis {model_path}")
            print(f"📱 Appareil: {self.device}")
            
        except FileNotFoundError as e:
            logger.error(f"Fichier modèle manquant: {e}")
            print(f"❌ Erreur: {e}")
            raise
        except Exception as e:
            logger.exception(f"Erreur lors du chargement du modèle: {e}")
            print(f"❌ Erreur lors du chargement du modèle: {e}")
            raise

    def _validate_image(self, image_path):
        """
        Valide que l'image est utilisable.
        
        Returns:
            (bool, str, PIL.Image or None): (succès, message, image)
        """
        try:
            # Vérifier que le fichier existe
            if not os.path.exists(image_path):
                return False, f"Fichier non trouvé: {image_path}", None
            
            # Vérifier que le fichier n'est pas vide
            if os.path.getsize(image_path) == 0:
                return False, "Fichier vide", None
            
            # Essayer d'ouvrir l'image
            image = Image.open(image_path)
            
            # Convertir en RGB si nécessaire
            if image.mode != 'RGB':
                image = image.convert('RGB')
            
            # Vérifier les dimensions
            if image.width < 50 or image.height < 50:
                return False, "Image trop petite (< 50 pixels)", None
            
            if image.width > 5000 or image.height > 5000:
                return False, "Image trop grande (> 5000 pixels)", None
            
            return True, "Image valide", image
            
        except Exception as e:
            return False, f"Image invalide: {str(e)}", None

    def predict(self, image_path):
        """
        Make prediction on a single image with error handling.
        
        Args:
            image_path: path to MRI image
            
        Returns:
            dict with prediction, confidence, class name or error info
        """
        # Journaliser la tentative
        logger.info(f"Prédiction demandée pour: {image_path}")
        
        try:
            # Valider l'image
            is_valid, message, image = self._validate_image(image_path)
            if not is_valid:
                error_result = {
                    'success': False,
                    'error': message,
                    'image_path': image_path,
                    'predicted_class': -1,
                    'class_name': 'ERREUR',
                    'confidence': 0.0,
                    'probabilities': {'Normal': 0.0, 'Tumor': 0.0},
                    'timestamp': datetime.now().isoformat()
                }
                logger.warning(f"Image invalide: {message}")
                return error_result
            
            # Prétraiter l'image
            image_tensor = self.transform(image).unsqueeze(0).to(self.device)
            
            # Faire la prédiction
            with torch.no_grad():
                output = self.model(image_tensor)
                probabilities = torch.softmax(output, dim=1)[0]
                predicted_class = torch.argmax(output, dim=1).item()
                confidence = probabilities[predicted_class].item()
            
            # Vérifier que la confiance est valide
            if confidence < 0 or confidence > 1:
                logger.warning(f"Confiance anormale: {confidence}")
                confidence = max(0, min(1, confidence))
            
            result = {
                'success': True,
                'image_path': image_path,
                'predicted_class': predicted_class,
                'class_name': self.class_names[predicted_class],
                'confidence': confidence,
                'probabilities': {
                    'Normal': probabilities[0].item(),
                    'Tumor': probabilities[1].item()
                },
                'timestamp': datetime.now().isoformat()
            }
            
            # Journaliser le succès
            logger.info(f"✅ Prédiction réussie: {result['class_name']} (confiance: {confidence:.2%})")
            
            return result
            
        except Exception as e:
            logger.exception(f"Erreur inattendue lors de la prédiction: {e}")
            
            # Retourner une erreur formatée
            return {
                'success': False,
                'error': f"Erreur interne: {str(e)}",
                'image_path': image_path,
                'predicted_class': -1,
                'class_name': 'ERREUR',
                'confidence': 0.0,
                'probabilities': {'Normal': 0.0, 'Tumor': 0.0},
                'timestamp': datetime.now().isoformat()
            }

    def generate_gradcam(self, image_path):
        """
        Generate Grad-CAM heatmap for visualization.
        
        Args:
            image_path: path to MRI image
            
        Returns:
            heatmap (normalized to [0,1]) or None if error
        """
        try:
            is_valid, _, image = self._validate_image(image_path)
            if not is_valid:
                return None
            
            image_tensor = self.transform(image).unsqueeze(0).to(self.device)
            heatmap = self.grad_cam.generate(image_tensor)
            return heatmap
            
        except Exception as e:
            logger.error(f"Erreur Grad-CAM: {e}")
            return None

    def predict_with_gradcam(self, image_path, output_path=None, alpha=0.4):
        """
        Perform prediction and generate Grad-CAM overlay.
        
        Args:
            image_path: path to MRI image
            output_path: where to save overlayed image (optional)
            alpha: transparency of heatmap overlay
                   - Accepts 0-1 range (decimal): 0.4 = 40% opacity
                   - Accepts 0-100 range (percentage): 40 = 40% opacity
                   - Function auto-converts percentage to decimal
            
        Returns:
            dict with prediction, heatmap, and overlayed image
        """
        # Faire la prédiction (avec gestion d'erreurs)
        result = self.predict(image_path)
        
        # Si erreur, retourner directement
        if not result.get('success', False):
            return result
        
        try:
            # Générer Grad-CAM
            heatmap = self.generate_gradcam(image_path)
            
            if heatmap is not None:
                # Charger l'image originale pour l'overlay
                _, _, image = self._validate_image(image_path)
                
                if image is not None:
                    # Convertir PIL en OpenCV
                    original_image = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)
                    
                    # Redimensionner heatmap
                    h, w = original_image.shape[:2]
                    heatmap_resized = cv2.resize(heatmap, (w, h))
                    
                    # Créer overlay
                    overlayed = overlay_heatmap(original_image, heatmap_resized, alpha=alpha)
                    
                    # Sauvegarder si demandé
                    if output_path:
                        os.makedirs(os.path.dirname(output_path) or '.', exist_ok=True)
                        cv2.imwrite(output_path, overlayed)
                        print(f"✅ Overlay sauvegardé: {output_path}")
                    
                    result['heatmap'] = heatmap.tolist()  # Pour JSON
                    result['overlay_saved'] = output_path if output_path else None
            
        except Exception as e:
            logger.error(f"Erreur lors de la génération de l'overlay: {e}")
            result['gradcam_error'] = str(e)
        
        return result


def print_result(result):
    """Pretty print prediction result."""
    if not result.get('success', False):
        print("\n" + "=" * 70)
        print("❌ ERREUR")
        print("=" * 70)
        print(f"Image: {result.get('image_path', 'inconnue')}")
        print(f"Erreur: {result.get('error', 'Erreur inconnue')}")
        print("=" * 70 + "\n")
        return
    
    print("\n" + "=" * 70)
    print("✅ PRÉDICTION RÉUSSIE")
    print("=" * 70)
    print(f"Image: {result['image_path']}")
    print(f"Classe prédite: {result['class_name']}")
    print(f"Confiance: {result['confidence']:.4f} ({result['confidence']*100:.2f}%)")
    print(f"\nProbabilités par classe:")
    print(f"  Normal: {result['probabilities']['Normal']:.4f}")
    print(f"  Tumor:  {result['probabilities']['Tumor']:.4f}")
    print("=" * 70 + "\n")


def main():
    parser = argparse.ArgumentParser(description='Predict MRI tumor with Grad-CAM visualization')
    parser.add_argument('image', help='Path to MRI image')
    parser.add_argument('--model', default='resnet_tumor_classifier.pth', help='Path to model checkpoint')
    parser.add_argument('--output', default=None, help='Path to save overlay image')
    parser.add_argument('--alpha', type=float, default=0.4, help='Heatmap transparency (0-1)')
    parser.add_argument('--device', default=None, help='Device: cuda or cpu')
    
    args = parser.parse_args()
    
    try:
        # Initialiser le prédicteur
        predictor = MRIPredictor(args.model, device=args.device)
        
        # Faire la prédiction
        result = predictor.predict_with_gradcam(
            args.image,
            output_path=args.output,
            alpha=args.alpha
        )
        
        # Afficher les résultats
        print_result(result)
        
        # Quitter avec code d'erreur si échec
        if not result.get('success', False):
            sys.exit(1)
        
    except Exception as e:
        print(f"\n❌ Erreur fatale: {e}")
        sys.exit(1)
    
    return 0


if __name__ == '__main__':
    sys.exit(main())


#How to run predict.py ?
#python app\tools\brainTumorSegmentationTool\predict.py "Path_to_input_image.jpg" --output "path_where_to_save_output.jpg"
#Output is optional