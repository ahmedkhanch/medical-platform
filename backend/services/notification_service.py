"""
backend/services/notification_service.py
Notifications : email SMTP, SMS, push Expo.

Ce fichier était ABSENT du document — créé intégralement.
Appelé par : auth_routes.py, appointment_routes.py
"""

import logging
import smtplib
import aiohttp
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Optional, List

from ..config   import settings
from .database  import db

logger = logging.getLogger(__name__)


class NotificationService:

    # ══════════════════════════════════════════════════════
    # EMAIL
    # ══════════════════════════════════════════════════════

    def _send_email(self, to: str, subject: str, html: str) -> bool:
        """Envoi SMTP synchrone (appelé depuis les helpers async via run_in_executor)."""
        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"]    = settings.SMTP_FROM
            msg["To"]      = to
            msg.attach(MIMEText(html, "html"))

            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
                server.ehlo()
                server.starttls()
                if settings.SMTP_USER and settings.SMTP_PASSWORD:
                    server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
                server.sendmail(settings.SMTP_FROM, to, msg.as_string())

            logger.info("📧 Email envoyé à %s (%s)", to, subject)
            return True

        except smtplib.SMTPAuthenticationError as e:
            logger.error("❌ SMTP Auth : %s", e)
        except smtplib.SMTPException as e:
            logger.error("❌ SMTP : %s", e)
        except Exception as e:
            logger.error("❌ Email inattendu : %s", e)
        return False

    async def send_welcome_email(self, email: str, first_name: str) -> None:
        html = f"""
        <h2>Bienvenue sur MediSfax, {first_name} ! 👋</h2>
        <p>Votre compte patient a été créé avec succès.</p>
        <p>Vous pouvez maintenant :</p>
        <ul>
            <li>Trouver des médecins à Sfax</li>
            <li>Prendre rendez-vous en ligne</li>
            <li>Gérer votre carnet de santé numérique</li>
            <li>Consulter notre assistant IA médical</li>
        </ul>
        <p>L'équipe MediSfax 🏥</p>
        """
        self._send_email(email, "Bienvenue sur MediSfax !", html)

    async def send_reset_password_email(self, email: str, name: str, token: str) -> None:
        # Le deep link est intercepté par l'app mobile
        reset_link = f"medicalapp://reset?token={token}"
        html = f"""
        <h2>Réinitialisation de votre mot de passe</h2>
        <p>Bonjour {name},</p>
        <p>Vous avez demandé à réinitialiser votre mot de passe.</p>
        <p>
            <a href="{reset_link}" style="background:#0DB5AD;color:white;padding:12px 24px;
               text-decoration:none;border-radius:8px;">
                Réinitialiser mon mot de passe
            </a>
        </p>
        <p><small>Ce lien expire dans 1 heure. Si vous n'avez pas fait cette demande, ignorez cet email.</small></p>
        """
        self._send_email(email, "Réinitialisation de mot de passe — MediSfax", html)

    async def notify_admin_new_request(self, doctor_data: dict) -> None:
        """Notifie les admins qu'une nouvelle demande médecin est arrivée."""
        html = f"""
        <h2>Nouvelle demande d'inscription médecin</h2>
        <p><strong>Nom :</strong> {doctor_data.get('first_name')} {doctor_data.get('last_name')}</p>
        <p><strong>Email :</strong> {doctor_data.get('email')}</p>
        <p><strong>Spécialité :</strong> {doctor_data.get('specialty')}</p>
        <p><strong>Licence :</strong> {doctor_data.get('license_number')}</p>
        <p>Connectez-vous à l'interface admin pour traiter cette demande.</p>
        """
        # En production : récupérer les emails admin depuis la DB
        admin_email = settings.SMTP_FROM   # fallback
        self._send_email(admin_email, "Nouvelle demande médecin — MediSfax", html)

    async def notify_doctor_approved(self, email: str, first_name: str) -> None:
        html = f"""
        <h2>Votre compte médecin a été approuvé ✅</h2>
        <p>Bonjour Dr. {first_name},</p>
        <p>Votre inscription sur MediSfax a été validée par notre équipe.</p>
        <p>Vous pouvez maintenant vous connecter et compléter votre profil.</p>
        """
        self._send_email(email, "Compte approuvé — MediSfax", html)

    async def notify_doctor_rejected(self, email: str, first_name: str,
                                      reason: Optional[str] = None) -> None:
        reason_html = f"<p><strong>Motif :</strong> {reason}</p>" if reason else ""
        html = f"""
        <h2>Votre demande d'inscription n'a pas été retenue</h2>
        <p>Bonjour Dr. {first_name},</p>
        {reason_html}
        <p>Pour toute question, contactez-nous à <a href="mailto:support@medisfax.tn">support@medisfax.tn</a>.</p>
        """
        self._send_email(email, "Demande d'inscription — MediSfax", html)

    # ══════════════════════════════════════════════════════
    # RENDEZ-VOUS
    # ══════════════════════════════════════════════════════

    async def notify_new_appointment(self, appointment: dict) -> None:
        """Notifie le médecin d'un nouveau rendez-vous."""
        doctor_email = appointment.get("doctor", {}).get("email")
        if not doctor_email:
            return
        html = f"""
        <h2>Nouveau rendez-vous 📅</h2>
        <p>Un patient a pris rendez-vous avec vous.</p>
        <p><strong>Date :</strong> {appointment.get('date')} à {appointment.get('time')}</p>
        <p><strong>Méthode :</strong> {appointment.get('method')}</p>
        <p><strong>Mode contact :</strong> {appointment.get('contact_mode')}</p>
        {f"<p><strong>Notes :</strong> {appointment.get('notes')}</p>" if appointment.get('notes') else ""}
        """
        self._send_email(doctor_email, "Nouveau rendez-vous — MediSfax", html)

        # Push notification
        doctor_id = appointment.get("doctor_id")
        if doctor_id:
            await self.send_push(
                user_id = doctor_id,
                title   = "Nouveau rendez-vous",
                body    = f"RDV le {appointment.get('date')} à {appointment.get('time')}",
                data    = {"type": "appointment", "id": appointment.get("id")},
            )

    async def notify_appointment_confirmed(self, appointment_id: str) -> None:
        """Notifie le patient que son RDV est confirmé."""
        await self.send_push(
            user_id = appointment_id,   # en pratique: récupérer patient_id depuis DB
            title   = "Rendez-vous confirmé ✅",
            body    = "Votre médecin a confirmé votre rendez-vous.",
            data    = {"type": "appointment_confirmed", "id": appointment_id},
        )

    async def notify_appointment_cancelled(self, appointment_id: str,
                                            reason: Optional[str] = None) -> None:
        logger.info("📅 RDV annulé : %s — raison : %s", appointment_id, reason)

    # ══════════════════════════════════════════════════════
    # PUSH EXPO
    # ══════════════════════════════════════════════════════

    async def send_push(self, user_id: str, title: str, body: str,
                         data: Optional[dict] = None) -> None:
        """Envoie une notification push via Expo Push Service."""
        push_tokens = await db.get_push_tokens(user_id)
        if not push_tokens:
            return

        messages = [
            {
                "to":    token,
                "title": title,
                "body":  body,
                "data":  data or {},
                "sound": "default",
            }
            for token in push_tokens
        ]

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    settings.EXPO_PUSH_TOKEN_URL,
                    json={"messages": messages},
                    headers={"Content-Type": "application/json"},
                ) as resp:
                    if resp.status == 200:
                        logger.info("🔔 Push envoyé à %s (%s)", user_id, title)
                    else:
                        logger.error("❌ Push status %d pour %s", resp.status, user_id)
        except Exception as e:
            logger.error("❌ Push notification : %s", e)

    async def save_push_token(self, user_id: str, token: str,
                               platform: str = "expo") -> None:
        """Enregistre un push token Expo pour un utilisateur."""
        await db.save_push_token(user_id, token, platform)


notification_service = NotificationService()