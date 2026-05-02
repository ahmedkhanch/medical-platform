"""
assistant_ia/protocols/medical_protocols.py
Protocoles médicaux validés pour la Tunisie.
Sources : Ministère de la Santé, OMS, Société Tunisienne de Médecine.
Corrections : import datetime inutilisé supprimé,
              format_for_patient retourne None (pas str) si non trouvé
              pour cohérence avec les routes qui testent `if not protocol`.
"""

import json
import logging
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


class MedicalProtocols:
    """
    Base de protocoles médicaux validés pour la Tunisie.
    Exposée via /api/assistant/protocols/<name> (assistant routes).
    """

    PROTOCOLS: Dict[str, Dict] = {
        'fievre_enfant': {
            'title':          "Prise en charge de la fièvre chez l'enfant",
            'source':         'Société Tunisienne de Pédiatrie',
            'validated_date': '2025-01-15',
            'version':        '2.1',
            'algorithm': [
                {
                    'step':      1,
                    'condition': 'Température < 38.5°C',
                    'action':    'Traitement symptomatique à domicile',
                    'details':   'Hydratation, surveillance, pas de médicaments systématiques',
                },
                {
                    'step':      2,
                    'condition': '38.5°C ≤ température < 39°C',
                    'action':    'Paracétamol 15 mg/kg toutes les 6h',
                    'details':   'Ne pas dépasser 4 doses par jour',
                },
                {
                    'step':      3,
                    'condition': 'Température ≥ 39°C ou enfant < 3 mois',
                    'action':    'CONSULTATION MÉDICALE URGENTE',
                    'details':   'Risque de convulsions fébriles',
                },
            ],
            'warning_signs': [
                'Raideur de nuque',
                'Troubles de conscience',
                'Purpura',
                'Convulsions',
                'Refus de boire',
            ],
        },

        'hypertension_urgence': {
            'title':          'Conduite à tenir devant une poussée hypertensive',
            'source':         'Société Tunisienne de Cardiologie',
            'validated_date': '2024-11-20',
            'version':        '3.0',
            'definition':     'PAS > 180 mmHg et/ou PAD > 110 mmHg',
            'symptoms': [
                'Céphalées intenses',
                'Vertiges',
                'Troubles visuels',
                'Douleur thoracique',
                'Dyspnée',
            ],
            'action': [
                'Allonger le patient',
                'Mesurer la tension aux deux bras',
                'Appeler le SAMU (190) si signes de gravité',
                'Ne pas baisser la tension trop rapidement',
                'Traitement per os si prescrit',
            ],
        },

        'diabete_urgence': {
            'title':          "Urgences diabétiques",
            'source':         "Société Tunisienne d'Endocrinologie",
            'validated_date': '2025-02-10',
            'version':        '2.2',
            'hypoglycemie': {
                'definition': 'Glycémie < 0.70 g/L',
                'symptoms': [
                    'Sueurs froides', 'Palpitations', 'Tremblements',
                    'Confusion', 'Coma',
                ],
                'action': [
                    'Si conscient : resucrage oral (3 morceaux de sucre)',
                    'Si inconscient : ne pas faire boire, appeler le 190',
                ],
            },
            'hyperglycemie': {
                'definition': 'Glycémie > 2.50 g/L',
                'symptoms': [
                    'Soif intense', 'Urines abondantes', 'Fatigue',
                    'Respiration rapide', 'Odeur acétonique',
                ],
                'action': [
                    'Réhydratation',
                    'Injection insuline si prescrite',
                    'Consultation urgente',
                ],
            },
        },

        'avc_alerte': {
            'title':          "Reconnaissance et prise en charge de l'AVC",
            'source':         'Société Tunisienne de Neurologie',
            'validated_date': '2025-01-05',
            'version':        '2.0',
            'test_FAST': {
                'F': 'Face (visage) asymétrique',
                'A': "Arm (bras) faible d'un côté",
                'S': 'Speech (parole) difficile',
                'T': 'Time (temps) — appel immédiat 190',
            },
            'action': [
                'Appeler immédiatement le 190',
                "Noter l'heure des premiers symptômes",
                'Ne pas donner à manger/boire',
                'Mettre en position latérale de sécurité si inconscient',
            ],
        },
    }

    # ══════════════════════════════════════════════════════
    # ACCÈS
    # ══════════════════════════════════════════════════════

    @classmethod
    def get_protocol(cls, name: str) -> Optional[Dict]:
        """Récupère un protocole par son nom (None si inexistant)"""
        return cls.PROTOCOLS.get(name)

    @classmethod
    def search_protocols(cls, keyword: str) -> List[Dict]:
        """Recherche des protocoles contenant un mot-clé (titre ou nom)"""
        if not keyword or not keyword.strip():
            return []

        kw = keyword.lower().strip()
        return [
            {'name': name, 'title': p['title'], 'source': p['source']}
            for name, p in cls.PROTOCOLS.items()
            if kw in name.lower() or kw in p['title'].lower()
        ]

    @classmethod
    def get_emergency_protocols(cls) -> List[Dict]:
        """Protocoles d'urgence (AVC, HTA, diabète)"""
        keys = ['avc_alerte', 'hypertension_urgence', 'diabete_urgence']
        return [cls.PROTOCOLS[k] for k in keys if k in cls.PROTOCOLS]

    # ══════════════════════════════════════════════════════
    # FORMATAGE
    # ══════════════════════════════════════════════════════

    @classmethod
    def format_for_patient(cls, protocol_name: str) -> Optional[str]:
        """
        Formate un protocole en texte simple pour le patient.

        ✅ Retourne None si le protocole n'existe pas (au lieu de la string
           "Protocole non trouvé") — cohérent avec les routes FastAPI/Flask
           qui testent `if not protocol` pour retourner un 404.

        Returns:
            texte formaté ou None
        """
        protocol = cls.get_protocol(protocol_name)
        if not protocol:
            logger.warning(f"⚠️ Protocole non trouvé : {protocol_name}")
            return None

        lines = [
            f"## {protocol['title']}",
            f"*Source : {protocol['source']} — v{protocol.get('version', '?')}*",
            "",
        ]

        # Algorithme pas-à-pas
        if 'algorithm' in protocol:
            lines.append("**Conduite à tenir :**")
            for step in protocol['algorithm']:
                lines.append(f"• {step['condition']} → {step['action']}")
                if step.get('details'):
                    lines.append(f"  _{step['details']}_")
            lines.append("")

        # Signes d'alerte
        if 'warning_signs' in protocol:
            lines.append("**Signes d'alerte :**")
            for sign in protocol['warning_signs']:
                lines.append(f"⚠️ {sign}")
            lines.append("")

        # Actions directes
        if 'action' in protocol:
            lines.append("**Actions :**")
            for action in protocol['action']:
                lines.append(f"• {action}")
            lines.append("")

        # Test FAST (AVC)
        if 'test_FAST' in protocol:
            lines.append("**Test FAST :**")
            for letter, meaning in protocol['test_FAST'].items():
                lines.append(f"**{letter}** — {meaning}")
            lines.append("")

        # Hypo/Hyperglycémie
        for sub in ('hypoglycemie', 'hyperglycemie'):
            if sub in protocol:
                data  = protocol[sub]
                label = 'Hypoglycémie' if sub == 'hypoglycemie' else 'Hyperglycémie'
                lines.append(f"**{label}** ({data.get('definition', '')})")
                for action in data.get('action', []):
                    lines.append(f"• {action}")
                lines.append("")

        lines.append("⏰ **Consultez un médecin si les symptômes persistent.**")
        lines.append("⚠️ *Ce protocole est fourni à titre informatif. "
                     "Seul un médecin peut poser un diagnostic.*")

        return "\n".join(lines)

    @classmethod
    def list_all(cls) -> List[Dict]:
        """Liste tous les protocoles disponibles (nom + titre + source)"""
        return [
            {
                'name':    name,
                'title':   p['title'],
                'source':  p['source'],
                'version': p.get('version', '?'),
            }
            for name, p in cls.PROTOCOLS.items()
        ]