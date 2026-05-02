"""
assistant_ia/specialized_assistants/symptom_checker.py
Analyse préliminaire des symptômes (sans diagnostic).
Ce fichier était propre — aucun bug critique.
Amélioration : support tunisien/arabe dans l'analyse,
               urgency retourne le numéro 190 directement.
"""

import re
from typing import Dict, List, Optional


class SymptomChecker:
    """
    Analyse les symptômes et oriente vers la bonne spécialité.
    Ne pose jamais de diagnostic.
    """

    # Mapping symptôme → spécialité
    SYMPTOM_SPECIALTY_MAP = {
        'maux de tête':       'neurologie',      'vertiges':          'neurologie',
        'douleur thoracique': 'cardiologie',      'palpitations':      'cardiologie',
        'toux':               'pneumologie',      'essoufflement':     'pneumologie',
        'douleur abdominale': 'gastro-entérologie','nausées':          'gastro-entérologie',
        'douleur articulaire':'rhumatologie',     'mal de dos':        'rhumatologie',
        'éruption cutanée':   'dermatologie',     'démangeaisons':     'dermatologie',
        'brûlures urinaires': 'urologie',         'difficultés urinaires':'urologie',
        'fièvre':             'médecine générale', 'fatigue':          'médecine générale',
        # Tunisien
        'سخانة':             'médecine générale', 'وجع في الصدر':     'cardiologie',
        'كحة':               'pneumologie',       'دوخة':              'neurologie',
        'وجع في الكرش':      'gastro-entérologie','وجع في الظهر':     'rhumatologie',
    }

    URGENCY_KEYWORDS = [
        # Français
        'douleur intense', 'impossible de respirer', 'perte de connaissance',
        'paralysie', 'confusion', 'saignement abondant', 'brûlure grave',
        'traumatisme', 'accident',
        # Arabe / Tunisien
        'وجع شديد', 'صعوبة في التنفس', 'فقدان الوعي', 'نزيف',
    ]

    @classmethod
    def analyze(cls, symptoms: str, age: Optional[int] = None) -> Dict:
        """
        Analyse les symptômes et retourne recommandations + spécialités.

        Args:
            symptoms: description textuelle des symptômes
            age:      âge du patient (optionnel — influence les recommandations)

        Returns:
            dict {urgency, message?, action?, specialties, follow_up,
                  recommendations, disclaimer}
        """
        symptoms_lower = symptoms.lower()

        # 1. Urgence
        for keyword in cls.URGENCY_KEYWORDS:
            if keyword in symptoms_lower or keyword in symptoms:
                return {
                    'urgency':    True,
                    'message':    "⚠️ Ces symptômes peuvent indiquer une urgence médicale.",
                    'action':     "Appelez immédiatement le 190",
                    'number':     '190',
                    'disclaimer': "Ceci n'est pas un diagnostic. Consultez un médecin en urgence.",
                }

        # 2. Spécialités potentielles
        specialties = {
            specialty
            for symptom, specialty in cls.SYMPTOM_SPECIALTY_MAP.items()
            if symptom in symptoms_lower or symptom in symptoms
        }

        # 3. Ajustements selon l'âge
        recommendations = [
            "Reposez-vous et buvez de l'eau",
            "Surveillez l'évolution des symptômes",
            "Consultez si les symptômes persistent plus de 48h",
            "Évitez l'automédication",
        ]
        if age is not None and age < 3:
            recommendations.insert(0, "⚠️ Pour un enfant de moins de 3 ans, consultez un médecin rapidement.")
        elif age is not None and age > 65:
            recommendations.insert(0, "⚠️ Pour une personne âgée, ne tardez pas à consulter.")

        return {
            'urgency':         False,
            'specialties':     list(specialties),
            'follow_up':       cls._generate_follow_up(symptoms),
            'recommendations': recommendations,
            'disclaimer':      "⚠️ Cette analyse est préliminaire et ne remplace pas un avis médical.",
        }

    @classmethod
    def _generate_follow_up(cls, symptoms: str) -> List[str]:
        """Génère des questions de suivi contextuelles"""
        questions = [
            "Depuis combien de temps avez-vous ces symptômes ?",
            "Sur une échelle de 1 à 10, quelle est l'intensité ?",
        ]
        checks = [
            ('fièvre',   "Avez-vous pris votre température ?"),
            ('سخانة',    "كم درجة حرارتك؟"),
            ('douleur',  "La douleur est-elle constante ou par crises ?"),
            ('وجع',      "هل الوجع مستمر أو يجي ويروح؟"),
            ('toux',     "Toussez-vous du sang ?"),
            ('كحة',      "عندك دم في الكحة؟"),
            ('vertige',  "Les vertiges surviennent-ils au lever ?"),
        ]
        for keyword, question in checks:
            if keyword in symptoms.lower() or keyword in symptoms:
                questions.append(question)
        return questions