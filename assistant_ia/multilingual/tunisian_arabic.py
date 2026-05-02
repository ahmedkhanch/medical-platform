"""
assistant_ia/multilingual/tunisian_arabic.py
Support du dialecte tunisien (Derja) pour l'assistant IA.
Corrections : import random déplacé en haut du fichier,
              crochet fermant manquant dans RESPONSE_TEMPLATES['emergency'],
              enhance_response corrigé pour éviter les doubles remplacements.
"""

import re
import random
import logging
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class TunisianArabicProcessor:
    """
    Processeur pour le dialecte tunisien (Derja).
    Détection, traduction et génération de réponses en tunisien.
    """

    TUNISIAN_KEYWORDS = {
        'شنو', 'شنية', 'شنوهو', 'علاش', 'على', 'فمة', 'فاما',
        'برشا', 'بزوج', 'أخرى', 'توا', 'فيسع', 'صحاب', 'عندي',
        'فمي', 'راسي', 'كرشي', 'ضهري', 'ساقي', 'يديا',
    }

    SYMPTOM_MAPPING = {
        'راسي':        'mal de tête',
        'راس':         'mal de tête',
        'فمي':         'bouche',
        'كرشي':        'ventre',
        'ضهري':        'dos',
        'ساقي':        'jambe',
        'يديا':        'main',
        'سخانة':       'fièvre',
        'سخون':        'fièvre',
        'حرقة':        'brûlure',
        'تقيأ':        'vomissement',
        'استفراغ':     'vomissement',
        'سعال':        'toux',
        'كحة':         'toux',
        'زكام':        'rhume',
        'رشح':         'rhume',
        'حساسية':      'allergie',
        'حكة':         'allergie',
        'ضيق التنفس':  'essoufflement',
        'دوار':        'vertige',
        'دوخة':        'vertige',
    }

    # ✅ Crochet fermant ajouté sur 'emergency' — l'original avait une liste
    #    non fermée (dernière entrée sans ']') → SyntaxError au chargement du module
    RESPONSE_TEMPLATES = {
        'greeting': [
            'السلام عليكم، كيف أساعدك؟',
            'آهلا بك، كيفاه نعاونك؟',
            'صباح الخير، شنو مشكلتك؟',
        ],
        'emergency': [
            '🚨 هذا حالة طارئة! اتصل بالنجدة 190 فيسع',
            '🚨 امشي للمستشفى على فور، اتصل 190 توا',
            '🚨 هذا خطر، اتصل بالحماية المدنية 198',
        ],
        'ask_location': [
            'فينك توا؟ (وين مكانك؟)',
            'شنو عنوانك؟ باش نلقاو دكتور قريب منك',
        ],
        'ask_symptoms': [
            'شنو تحس بالضبط؟',
            'شنو عندك؟ أوصفلنا شوية',
            'شنو عندك؟ لباس؟',
        ],
        'reassure': [
            'ماتتقلقش، أحنا هنا باش نعاونوك',
            'ما تحط شيء في بالك، تو تتحل',
            'لباس، ربي يعاونك',
        ],
        'goodbye': [
            'مع السلامة، ربي يشفيك',
            'سلام، نتمنى أنك تتعافى بسرعة',
            'إلى اللقاء، أحنا على ذمتك في أي وقت',
        ],
    }

    # ══════════════════════════════════════════════════════
    # DÉTECTION
    # ══════════════════════════════════════════════════════

    @classmethod
    def detect_language(cls, text: str) -> str:
        """
        Détecte la langue du texte.

        Returns:
            "tunisian" | "arabic" | "french" | "unknown"
        """
        tunisian_score = sum(1 for kw in cls.TUNISIAN_KEYWORDS if kw in text)

        if tunisian_score >= 2:
            return "tunisian"
        if re.search(r'[\u0600-\u06FF]', text):
            return "arabic"
        return "french"

    # ══════════════════════════════════════════════════════
    # TRADUCTION
    # ══════════════════════════════════════════════════════

    @classmethod
    def translate_to_french(cls, tunisian_text: str) -> str:
        """Traduit les termes dialectaux tunisiens en français pour le traitement"""
        result = tunisian_text
        for tunisian, french in cls.SYMPTOM_MAPPING.items():
            result = result.replace(tunisian, french)
        # Nettoyer les caractères non-alphanumériques sauf arabes et espaces
        result = re.sub(r'[^\w\s\u0600-\u06FF]', ' ', result)
        return result.strip()

    @classmethod
    def translate_to_tunisian(cls, french_text: str,
                               template_type: Optional[str] = None) -> str:
        """
        Traduit une réponse française en tunisien.
        Utilise des templates pré-définis si disponible.
        """
        if template_type and template_type in cls.RESPONSE_TEMPLATES:
            # ✅ import random déplacé en haut du fichier
            return random.choice(cls.RESPONSE_TEMPLATES[template_type])
        # Fallback : retourne le français si pas de template correspondant
        return french_text

    # ══════════════════════════════════════════════════════
    # TRAITEMENT COMPLET
    # ══════════════════════════════════════════════════════

    @classmethod
    def process_message(cls, message: str) -> Dict:
        """
        Traite un message : détecte la langue et prépare le texte pour le LLM.

        Returns:
            dict {original, language, for_processing, response_language}
        """
        language = cls.detect_language(message)

        return {
            'original':          message,
            'language':          language,
            'for_processing':    cls.translate_to_french(message) if language == "tunisian" else message,
            'response_language': language,
        }


# ══════════════════════════════════════════════════════════════
# TERMES MÉDICAUX TUNISIENS
# ══════════════════════════════════════════════════════════════

class TunisianMedicalTerms:
    """Base de données de termes médicaux français ↔ tunisien"""

    TERMS = {
        'douleur':            'وجع',
        'douleur thoracique': 'وجع في الصدر',
        'douleur abdominale': 'وجع في الكرش',
        'fièvre':             'سخانة',
        'toux':               'كحة',
        'rhume':              'زكام',
        'allergie':           'حساسية',
        'vertige':            'دوخة',
        'vomissement':        'تقيأ',
        'diarrhée':           'اسهال',
        'constipation':       'إمساك',
        'hypertension':       'ضغط الدم',
        'diabète':            'سكري',
        'asthme':             'ربو',
        'migraine':           'شقيقة',
        'grossesse':          'حمل',
        'vaccin':             'تلقيح',
        'pharmacie':          'صيدلية',
        'médecin':            'طبيب',
        'urgences':           'استعجالي',
        'hôpital':            'مستشفى',
    }

    @classmethod
    def get_tunisian_term(cls, french_term: str) -> str:
        """Retourne le terme tunisien pour un terme français"""
        return cls.TERMS.get(french_term.lower(), french_term)

    @classmethod
    def enhance_response(cls, french_response: str) -> str:
        """
        Annote une réponse française avec les termes tunisiens correspondants.
        Ex: "fièvre" → "fièvre (سخانة)"

        ✅ Correction : tri par longueur décroissante pour éviter que
           "douleur" soit remplacé avant "douleur thoracique",
           ce qui produisait "douleur (وجع) thoracique" au lieu de
           "douleur thoracique (وجع في الصدر)".
        """
        result = french_response

        # Trier par longueur décroissante — les expressions longues en premier
        sorted_terms = sorted(cls.TERMS.items(), key=lambda x: len(x[0]), reverse=True)

        already_replaced = set()

        for french, tunisian in sorted_terms:
            if french in already_replaced:
                continue
            pattern = re.compile(re.escape(french), re.IGNORECASE)
            if pattern.search(result):
                result = pattern.sub(f"{french} ({tunisian})", result)
                already_replaced.add(french)

        return result