"""
assistant_ia/integration/directory_integration.py
Intégration de l'assistant IA avec l'annuaire médical Sfax.
Corrections : imports manquants (datetime, Coordinates),
              search_with_filters → search_professionals (méthode réelle),
              ProfessionalFilter supprimé (n'existe pas dans SfaxDirectoryAgent).
"""

import datetime
import logging
from typing import Dict, List, Optional

# ✅ Coordinates importé depuis le module réel
from agents.sfaxDirectoryAgent.main import Coordinates

logger = logging.getLogger(__name__)


class DirectoryIntegration:
    """
    Permet à l'assistant IA d'interroger l'annuaire médical.
    Wraps SfaxDirectoryAgent pour exposer des méthodes
    orientées conversation (retours formatés pour le chatbot).
    """

    def __init__(self, directory_agent):
        self.directory = directory_agent

    # ══════════════════════════════════════════════════════
    # RECHERCHE
    # ══════════════════════════════════════════════════════

    def find_doctor_by_specialty(self,
                                  specialty: str,
                                  location: Optional[Dict] = None,
                                  limit: int = 5) -> List[Dict]:
        """
        Trouve des médecins par spécialité, optionnellement filtrés par position.

        Args:
            specialty: spécialité médicale (ex: 'cardiologie')
            location:  dict {'lat': float, 'lng': float} (optionnel)
            limit:     nombre max de résultats

        Returns:
            liste de dicts médecins
        """
        # ✅ search_professionals() au lieu de search_with_filters()
        #    ProfessionalFilter n'existe pas dans SfaxDirectoryAgent
        coords = None
        if location:
            try:
                coords = Coordinates(
                    lat=float(location['lat']),
                    lng=float(location['lng']),
                )
            except (KeyError, ValueError, TypeError) as e:
                logger.warning(f"⚠️ Coordonnées invalides : {e}")

        results = self.directory.search_professionals(
            specialty=specialty,
            location=coords,
            radius_km=5.0,
            limit=limit,
        )
        return results[:limit]

    def find_emergency_pharmacy(self, location: Dict) -> List[Dict]:
        """
        Trouve les pharmacies de garde à proximité.

        Args:
            location: dict {'lat': float, 'lng': float}

        Returns:
            liste des 3 pharmacies de garde les plus proches
        """
        # ✅ datetime importé en haut du fichier
        try:
            coords = Coordinates(
                lat=float(location['lat']),
                lng=float(location['lng']),
            )
        except (KeyError, ValueError, TypeError) as e:
            logger.error(f"❌ Coordonnées pharmacie invalides : {e}")
            return []

        pharmacies = self.directory.get_pharmacies_garde(
            date=datetime.datetime.now().strftime("%Y-%m-%d"),
            location=coords,
        )
        return pharmacies[:3]

    def find_nearby_all(self, location: Dict, radius_km: float = 5.0) -> Dict:
        """
        Retourne tous les points de santé à proximité.
        Utilisé par l'assistant pour répondre à "autour de moi".
        """
        try:
            return self.directory.get_nearby_healthcare(
                latitude=float(location['lat']),
                longitude=float(location['lng']),
                radius_km=radius_km,
            )
        except (KeyError, ValueError, TypeError) as e:
            logger.error(f"❌ Erreur find_nearby_all : {e}")
            return {'professionals': [], 'facilities': [], 'pharmacies': []}

    # ══════════════════════════════════════════════════════
    # FORMATAGE POUR LE CHATBOT
    # ══════════════════════════════════════════════════════

    def format_doctor_response(self, doctors: List[Dict],
                                language: str = "fr") -> str:
        """
        Formate la liste des médecins pour une réponse naturelle du chatbot.

        Args:
            doctors:  liste de dicts médecins
            language: 'fr' | 'ar' | 'tn'
        """
        if not doctors:
            messages = {
                'fr': "Je n'ai pas trouvé de médecin correspondant à vos critères.",
                'ar': "لم أجد طبيباً يطابق معاييرك.",
                'tn': "ما لقيت طبيب يناسب ما تحتاج.",
            }
            return messages.get(language, messages['fr'])

        if language == 'ar':
            lines = ["إليك بعض الأطباء القريبين منك :\n"]
            for i, doc in enumerate(doctors[:3], 1):
                lines.append(f"{i}. د. {doc.get('name', '؟')}")
                lines.append(f"   التخصص : {doc.get('specialty', 'طب عام')}")
                lines.append(f"   📞 {doc.get('phone', 'غير متوفر')}")
                if doc.get('distance_km'):
                    lines.append(f"   📍 {doc['distance_km']} كم")
                lines.append("")
            lines.append("هل تريد حجز موعد مع أحدهم؟")

        elif language == 'tn':
            lines = ["شوف، لقيت بعض الدكاترة قريبين منك :\n"]
            for i, doc in enumerate(doctors[:3], 1):
                lines.append(f"{i}. دكتور {doc.get('name', '؟')}")
                lines.append(f"   التخصص : {doc.get('specialty', 'طب عام')}")
                lines.append(f"   📞 {doc.get('phone', 'ما عندوش نمرة')}")
                if doc.get('distance_km'):
                    lines.append(f"   📍 {doc['distance_km']} كم")
                lines.append("")
            lines.append("تحب تاخذ موعد مع واحد منهم؟")

        else:  # français (défaut)
            lines = ["Voici quelques médecins près de chez vous :\n"]
            for i, doc in enumerate(doctors[:3], 1):
                lines.append(f"{i}. Dr. {doc.get('name', '?')}")
                lines.append(f"   Spécialité : {doc.get('specialty', 'Généraliste')}")
                lines.append(f"   📞 {doc.get('phone', 'Non renseigné')}")
                if doc.get('distance_km'):
                    lines.append(f"   📍 à {doc['distance_km']} km")
                lines.append("")
            lines.append("Souhaitez-vous prendre rendez-vous avec l'un d'eux ?")

        return "\n".join(lines)

    def format_pharmacy_response(self, pharmacies: List[Dict],
                                  language: str = "fr") -> str:
        """Formate la liste des pharmacies de garde pour le chatbot"""
        if not pharmacies:
            messages = {
                'fr': "Aucune pharmacie de garde trouvée à proximité.",
                'ar': "لم أجد صيدلية مناوبة قريبة منك.",
                'tn': "ما لقيت صيدلية ڤارد قريبة.",
            }
            return messages.get(language, messages['fr'])

        lines = {
            'fr': ["Pharmacies de garde près de vous :\n"],
            'ar': ["الصيدليات المناوبة القريبة منك :\n"],
            'tn': ["الصيدليات الڤارد القريبة منك :\n"],
        }.get(language, ["Pharmacies de garde :\n"])

        for i, pharm in enumerate(pharmacies, 1):
            name  = pharm.get('name', '?')
            phone = pharm.get('phone', 'Non renseigné')
            dist  = pharm.get('distance_km')
            lines.append(f"{i}. {name}")
            lines.append(f"   📞 {phone}")
            if dist:
                lines.append(f"   📍 {dist} km")
            lines.append("")

        return "\n".join(lines)