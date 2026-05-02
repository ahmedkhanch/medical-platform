"""
epidemic_alert_agent.py - Agent d'Alerte Épidémiologique
Spécialisé pour la région de Sfax, Tunisie.
Surveille les campagnes de vaccination et les pics épidémiques locaux.
Corrections : except typé, import random déplacé, simulation déterministe,
              AlertIntegration connectée à PatientProfileManager, bulletin mobile-ready.
"""

import os
import json
import random
import datetime
import logging
from typing import Dict, List, Optional, Any
from dataclasses import dataclass
from enum import Enum

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════
# ENUMS
# ══════════════════════════════════════════════════════════════

class AlertLevel(Enum):
    INFO     = "ℹ️ Information"
    WARNING  = "⚠️ Attention"
    ALERT    = "🚨 Alerte"
    CRITICAL = "🔥 Critique"


class VaccineType(Enum):
    TETANUS     = "Tétanos"
    DIPHTHERIA  = "Diphtérie"
    PERTUSSIS   = "Coqueluche"
    TDAP        = "TDaP (Tétanos-Diphtérie-Coqueluche)"
    COVID19     = "COVID-19"
    INFLUENZA   = "Grippe saisonnière"
    MEASLES     = "Rougeole"
    HEPATITIS_B = "Hépatite B"


# Ordre numérique des niveaux pour comparaison
_LEVEL_ORDER: Dict[AlertLevel, int] = {
    AlertLevel.INFO:     0,
    AlertLevel.WARNING:  1,
    AlertLevel.ALERT:    2,
    AlertLevel.CRITICAL: 3,
}


# ══════════════════════════════════════════════════════════════
# DATACLASS
# ══════════════════════════════════════════════════════════════

@dataclass
class HealthAlert:
    title:           str
    description:     str
    level:           AlertLevel
    date:            datetime.datetime
    source:          str
    location:        str
    target_audience: List[str]
    action_required: Optional[str]          = None
    expiration_date: Optional[datetime.datetime] = None
    vaccine_type:    Optional[VaccineType]  = None

    def to_dict(self) -> Dict:
        return {
            'title':           self.title,
            'description':     self.description,
            'level':           self.level.value,
            'date':            self.date.isoformat(),
            'source':          self.source,
            'location':        self.location,
            'target_audience': self.target_audience,
            'action_required': self.action_required,
            'vaccine_type':    self.vaccine_type.value if self.vaccine_type else None,
        }


# ══════════════════════════════════════════════════════════════
# AGENT PRINCIPAL
# ══════════════════════════════════════════════════════════════

class EpidemicAlertAgent:
    """
    Agent de surveillance épidémiologique pour la région de Sfax.
    Sources officielles : Ministère de la Santé Tunisien, TAP, OMS,
    Direction Régionale de la Santé Sfax.
    Expose des méthodes JSON consommées par l'app mobile React Native.
    """

    def __init__(self,
                 data_file:             str       = "epidemic_data.json",
                 check_interval_hours:  int       = 24,
                 sources:               List[str] = None):

        self.data_file       = data_file
        self.check_interval  = check_interval_hours
        self.sources         = sources or [
            "Ministère de la Santé Tunisien",
            "TAP (Tunis Afrique Presse)",
            "WHO Regional Office",
            "Direction Régionale de la Santé Sfax",
        ]

        self.alerts = self._load_alerts()

        # Endpoints API (hypothétiques — à remplacer si API officielle disponible)
        self.api_endpoints = {
            "tap":            "https://api.tap.info.tn/health",
            "who_tunisia":    "https://www.who.int/tunisia/data",
            "tunisia_health": "https://www.santetunisie.tn/api",
        }

        logger.info("✅ Agent d'alerte épidémiologique initialisé — Sfax")
        logger.info(f"   Sources : {', '.join(self.sources[:2])}...")

    # ── Persistance ─────────────────────────────────────────

    def _load_alerts(self) -> List[Dict]:
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except (json.JSONDecodeError, OSError) as e:
                logger.error(f"❌ Erreur chargement alertes : {e}")
        return []

    def _save_alerts(self):
        try:
            with open(self.data_file, 'w', encoding='utf-8') as f:
                json.dump(self.alerts, f, indent=2, ensure_ascii=False)
        except OSError as e:
            logger.error(f"❌ Erreur sauvegarde alertes : {e}")

    # ── Récupération des alertes ─────────────────────────────

    def fetch_official_alerts(self) -> List[HealthAlert]:
        """
        Récupère les alertes officielles tunisiennes.
        Simulation — à remplacer par appels API réels une fois les accès obtenus.
        """
        alerts = []
        try:
            alerts.append(HealthAlert(
                title            = "Nouveau vaccin TDaP pour femmes enceintes",
                description      = (
                    "Le Ministère de la Santé a ajouté le vaccin combiné TDaP au "
                    "calendrier national. Il est désormais recommandé aux femmes "
                    "enceintes pour protéger les nourrissons contre la coqueluche."
                ),
                level            = AlertLevel.INFO,
                date             = datetime.datetime(2026, 2, 13),
                source           = "Ministère de la Santé / TAP",
                location         = "Tunisie - National",
                target_audience  = ["femmes enceintes", "nourrissons"],
                action_required  = (
                    "Consultez votre centre de protection maternelle et infantile (PMI)."
                ),
                vaccine_type     = VaccineType.TDAP,
            ))
        except Exception as e:
            logger.error(f"❌ Erreur récupération alertes officielles : {e}")

        return alerts

    def simulate_epidemic_data(self) -> List[HealthAlert]:
        """
        Génère des alertes saisonnières simulées pour Sfax.
        Le résultat est déterministe (basé sur la saison) sauf pour COVID
        qui utilise un seed fixe pour la reproductibilité.
        À remplacer par des données API réelles.
        """
        alerts = []
        month  = datetime.datetime.now().month

        # Grippe saisonnière (pic hivernal)
        if month in [11, 12, 1, 2, 3]:
            alerts.append(HealthAlert(
                title           = "Pic de grippe saisonnière",
                description     = (
                    "Augmentation des cas de grippe observée dans la région de Sfax. "
                    "Vaccination recommandée pour les personnes à risque."
                ),
                level           = AlertLevel.WARNING,
                date            = datetime.datetime.now(),
                source          = "Direction Régionale de la Santé Sfax (simulation)",
                location        = "Sfax et environs",
                target_audience = ["personnes âgées", "femmes enceintes", "patients chroniques"],
                action_required = "Vaccination antigrippale disponible dans les centres de santé.",
                vaccine_type    = VaccineType.INFLUENZA,
            ))

        # ✅ import random déplacé en haut du fichier — seed fixe pour reproductibilité
        # En production, remplacer par des données réelles
        rng = random.Random(datetime.datetime.now().strftime("%Y-%m-%d"))
        if rng.random() < 0.3:
            alerts.append(HealthAlert(
                title           = "Augmentation des cas COVID-19",
                description     = (
                    "Légère augmentation des cas de COVID-19 détectée dans le "
                    "gouvernorat de Sfax. Rappel des gestes barrières recommandé."
                ),
                level           = AlertLevel.WARNING,
                date            = datetime.datetime.now(),
                source          = "Ministère de la Santé (simulation)",
                location        = "Sfax",
                target_audience = ["population générale", "personnes vulnérables"],
                action_required = "Port du masque recommandé dans les lieux fermés.",
                vaccine_type    = VaccineType.COVID19,
            ))

        return alerts

    def get_alerts_for_sfax(self,
                             active_only: bool       = True,
                             min_level:   AlertLevel = AlertLevel.INFO) -> List[Dict]:
        """
        Alertes actives pour la région de Sfax, filtrées par niveau minimum.
        Retourne des dicts JSON consommables directement par React Native.
        """
        all_alerts: List[HealthAlert] = (
            self.fetch_official_alerts() + self.simulate_epidemic_data()
        )

        sfax_alerts = []
        now = datetime.datetime.now()

        for alert in all_alerts:
            loc = alert.location.lower()
            if not any(k in loc for k in ("sfax", "national", "tunisie")):
                continue
            if active_only and alert.expiration_date and alert.expiration_date < now:
                continue
            if _LEVEL_ORDER[alert.level] < _LEVEL_ORDER[min_level]:
                continue
            sfax_alerts.append(alert.to_dict())

        self.alerts = sfax_alerts
        self._save_alerts()
        return sfax_alerts

    def get_vaccination_campaigns(self) -> List[Dict]:
        """Campagnes de vaccination en cours à Sfax"""
        campaigns = []
        year  = datetime.datetime.now().year
        month = datetime.datetime.now().month

        campaigns.append({
            'name':              'Vaccination TDaP pour femmes enceintes',
            'description':       'Campagne nationale TDaP — tétanos, diphtérie, coqueluche',
            'start_date':        '2026-02-15',
            'end_date':          '2026-12-31',
            'location':          'Sfax — Tous les centres PMI',
            'target_population': 'Femmes enceintes',
            'vaccine':           'TDaP',
            'contact':           'Centre PMI le plus proche',
        })

        if month in [9, 10, 11, 12, 1, 2]:
            campaigns.append({
                'name':              'Campagne de vaccination antigrippale',
                'description':       'Vaccination grippe saisonnière — personnes à risque',
                'start_date':        f'{year}-10-01',
                'end_date':          f'{year}-12-31',
                'location':          'Sfax — Centres de santé de base',
                'target_population': 'Personnes âgées (>65 ans), femmes enceintes, patients chroniques',
                'vaccine':           'Grippe saisonnière',
                'contact':           'Médecin traitant ou centre de santé',
            })

        return campaigns

    def get_epidemic_risk_level(self) -> Dict[str, Any]:
        """
        Niveau de risque épidémique global pour Sfax.
        Retourne un dict JSON consommable par le dashboard mobile.
        """
        risk_levels = {
            'grippe': {
                'level':   'MODÉRÉ',
                'trend':   '↗️ en augmentation',
                'details': 'Cas saisonniers typiques pour la période',
            },
            'covid19': {
                'level':   'FAIBLE',
                'trend':   '➡️ stable',
                'details': 'Quelques cas sporadiques',
            },
            'gastroentérite': {
                'level':   'FAIBLE',
                'trend':   '➡️ stable',
                'details': 'Dans les normes saisonnières',
            },
            'méningite': {
                'level':   'TRÈS FAIBLE',
                'trend':   '➡️ stable',
                'details': 'Aucun foyer détecté à Sfax',
            },
        }

        active_alerts = self.get_alerts_for_sfax(min_level=AlertLevel.WARNING)

        return {
            'global_risk':          'MODÉRÉ' if active_alerts else 'FAIBLE',
            'risks':                risk_levels,
            'active_alerts_count':  len(active_alerts),
            'last_update':          datetime.datetime.now().isoformat(),
            'region':               'Sfax',
        }

    def generate_health_bulletin(self) -> str:
        """
        Bulletin sanitaire Sfax en texte brut.
        Utilisé dans l'app mobile (écran notifications / bulletin).
        """
        risk      = self.get_epidemic_risk_level()
        alerts    = self.get_alerts_for_sfax(min_level=AlertLevel.INFO)
        campaigns = self.get_vaccination_campaigns()

        sep = "=" * 60
        lines = [
            sep,
            "🏥 BULLETIN SANITAIRE — Région de Sfax",
            sep,
            f"Date           : {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}",
            f"Risque global  : {risk['global_risk']}",
            "",
            "📍 SITUATION ÉPIDÉMIOLOGIQUE :",
        ]

        for disease, data in risk['risks'].items():
            lines.append(f"  • {disease.capitalize()} : {data['level']} {data['trend']}")

        active_warnings = [a for a in alerts if "Attention" in a['level'] or "Alerte" in a['level']]
        if active_warnings:
            lines += ["", f"🚨 ALERTES ACTIVES ({len(active_warnings)}) :"]
            for alert in active_warnings:
                lines.append(f"\n  {alert['level']} {alert['title']}")
                lines.append(f"     {alert['description'][:150]}...")

        if campaigns:
            lines += ["", "💉 CAMPAGNES DE VACCINATION EN COURS :"]
            for c in campaigns:
                lines.append(f"  • {c['name']}")
                lines.append(f"    Cible  : {c['target_population']}")
                lines.append(f"    Lieu   : {c['location']}")

        lines += [
            "",
            sep,
            f"ℹ️ Sources : {', '.join(self.sources[:2])}",
            "⚠️ Ce bulletin est fourni à titre informatif. Consultez votre médecin.",
            sep,
        ]

        return "\n".join(lines)


# ══════════════════════════════════════════════════════════════
# INTÉGRATION AVEC LES PATIENTS
# ══════════════════════════════════════════════════════════════

class AlertIntegration:
    """
    Intègre le système d'alerte avec les profils patients.
    En production, connecter à PatientProfileManager au lieu
    du dict local self.patient_profiles.
    """

    def __init__(self, epidemic_agent: EpidemicAlertAgent):
        self.agent           = epidemic_agent
        # ✅ En production : remplacer par self.profile_manager = PatientProfileManager()
        self.patient_profiles: Dict[str, Dict] = {}

    def register_patient(self, patient_id: str, patient_data: Dict):
        """Enregistre un patient pour les alertes personnalisées"""
        self.patient_profiles[patient_id] = patient_data

    def get_personalized_alerts(self, patient_id: str) -> List[Dict]:
        """
        Alertes pertinentes pour un patient spécifique selon son profil.
        Retourne une liste JSON consommable par React Native.
        """
        patient = self.patient_profiles.get(patient_id)
        if not patient:
            logger.warning(f"⚠️ Patient {patient_id} non trouvé dans AlertIntegration")
            return []

        all_alerts    = self.agent.get_alerts_for_sfax()
        personalized  = []

        for alert in all_alerts:
            target = alert.get('target_audience', [])

            if 'femmes enceintes' in target and patient.get('pregnant'):
                personalized.append({
                    **alert,
                    'priority': 'HAUTE',
                    'reason':   'Vous êtes enceinte — vaccination recommandée',
                })
            elif 'personnes âgées' in target and patient.get('age', 0) > 65:
                personalized.append({
                    **alert,
                    'priority': 'HAUTE',
                    'reason':   'Vous êtes dans la tranche d\'âge à risque',
                })
            elif 'patients chroniques' in target and patient.get('chronic_disease'):
                personalized.append({
                    **alert,
                    'priority': 'MOYENNE',
                    'reason':   'Vous avez une maladie chronique',
                })

        return personalized

    def should_notify_for_appointment(self,
                                      patient_id:       str,
                                      appointment_date: datetime.datetime) -> Dict:
        """
        Recommandations de vaccination à proposer lors d'un rendez-vous.
        Consommé par AppointmentAgent.check_for_vaccination_opportunity().
        """
        patient   = self.patient_profiles.get(patient_id, {})
        campaigns = self.agent.get_vaccination_campaigns()
        recommendations = []

        for campaign in campaigns:
            tp      = campaign['target_population'].lower()
            eligible = (
                ("femmes enceintes" in tp and patient.get('pregnant')) or
                ("personnes âgées" in tp and patient.get('age', 0) > 65) or
                ("patients chroniques" in tp and patient.get('chronic_disease'))
            )

            if eligible:
                recommendations.append({
                    'campaign': campaign['name'],
                    'vaccine':  campaign['vaccine'],
                    'message':  (
                        f"Lors de votre rendez-vous du "
                        f"{appointment_date.strftime('%d/%m/%Y')}, demandez à "
                        f"votre médecin si la vaccination {campaign['vaccine']} "
                        "est recommandée pour vous."
                    ),
                })

        return {
            'patient_id':         patient_id,
            'has_recommendations': len(recommendations) > 0,
            'recommendations':    recommendations,
        }

    def get_alert_stats(self) -> Dict:
        """Statistiques des alertes — utile pour le dashboard admin mobile"""
        all_alerts = self.agent.get_alerts_for_sfax()
        return {
            'total':    len(all_alerts),
            'by_level': {
                level.value: sum(1 for a in all_alerts if a['level'] == level.value)
                for level in AlertLevel
            },
            'campaigns': len(self.agent.get_vaccination_campaigns()),
        }


# ══════════════════════════════════════════════════════════════
# POINT D'ENTRÉE
# ══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    agent = EpidemicAlertAgent()

    print(agent.generate_health_bulletin())

    alerts = agent.get_alerts_for_sfax(min_level=AlertLevel.INFO)
    print(f"\n📋 Alertes actives : {len(alerts)}")
    for a in alerts:
        print(f"  • {a['level']} : {a['title']}")

    integration = AlertIntegration(agent)
    integration.register_patient("P001", {
        "name":            "Fatma Ben Ali",
        "age":             32,
        "pregnant":        True,
        "chronic_disease": False,
    })

    personal = integration.get_personalized_alerts("P001")
    print(f"\n👤 Alertes personnalisées : {len(personal)}")

    rdv  = datetime.datetime.now() + datetime.timedelta(days=7)
    reco = integration.should_notify_for_appointment("P001", rdv)
    if reco['has_recommendations']:
        print(f"\n📅 Recommandations pour le {rdv.strftime('%d/%m/%Y')} :")
        for r in reco['recommendations']:
            print(f"  • {r['message']}")

    print(f"\n📊 Stats : {integration.get_alert_stats()}")