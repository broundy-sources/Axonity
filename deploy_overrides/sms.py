"""Service SMS : notifications de rendez-vous, avec clé API Twilio restreinte.
Sans identifiants complets, les SMS restent simulés. Aucun secret dans le code.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass

from flask import current_app

from .models import (
    APPOINTMENT_ACCEPTED,
    APPOINTMENT_MODIFIED,
    APPOINTMENT_REFUSED,
    format_slot_fr,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SmsResult:
    ok: bool
    detail: str
    simulated: bool = False

    @property
    def flash_category(self) -> str:
        return "success" if self.ok else "error"

    @property
    def flash_message(self) -> str:
        if self.simulated:
            return f"SMS non envoyé — {self.detail}"
        return "SMS envoyé au client." if self.ok else f"Échec de l'envoi du SMS — {self.detail}"


def to_e164(phone: str | None, default_country: str = "+33") -> str | None:
    if not phone:
        return None
    compact = re.sub(r"[\s.()\-/]", "", str(phone).strip())
    if compact.startswith("00"):
        compact = "+" + compact[2:]
    if compact.startswith("+"):
        digits = compact[1:]
        return compact if 8 <= len(digits) <= 15 and digits.isdigit() else None
    if compact.startswith("0") and len(compact) == 10 and compact.isdigit():
        return default_country + compact[1:]
    if compact.isdigit() and 8 <= len(compact) <= 15:
        return "+" + compact
    return None


def send_sms(to: str | None, message: str) -> SmsResult:
    """Ne lève pas d'exception Twilio : une décision de rendez-vous reste enregistrée."""
    number = to_e164(to)
    if number is None:
        logger.warning("SMS non envoyé : numéro inexploitable")
        return SmsResult(False, "numéro de téléphone inexploitable")

    config = current_app.config
    account_sid = (config.get("TWILIO_ACCOUNT_SID") or "").strip()
    auth_token = (config.get("TWILIO_AUTH_TOKEN") or "").strip()
    sender = (config.get("TWILIO_SMS_FROM") or "").strip()
    api_key = (config.get("TWILIO_API_KEY_SID") or os.getenv("TWILIO_API_KEY_SID") or "").strip()
    api_secret = (config.get("TWILIO_API_KEY_SECRET") or os.getenv("TWILIO_API_KEY_SECRET") or "").strip()

    # Ne pas revenir au jeton principal si une clé restreinte est partiellement configurée.
    use_api_key = bool(api_key or api_secret)
    credentials_ready = bool(api_key and api_secret) if use_api_key else bool(auth_token)
    if not (account_sid and sender and credentials_ready):
        logger.info("SMS simulé : configuration Twilio incomplète")
        return SmsResult(True, "Twilio n'est pas configuré, le message a été journalisé", simulated=True)

    try:
        from twilio.rest import Client
    except ImportError:
        logger.error("SMS non envoyé : le paquet « twilio » n'est pas installé")
        return SmsResult(False, "le paquet « twilio » n'est pas installé")

    try:
        client = Client(api_key, api_secret, account_sid) if use_api_key else Client(account_sid, auth_token)
        sent = client.messages.create(to=number, from_=sender, body=message)
        logger.info("SMS accepté par Twilio (sid=%s)", getattr(sent, "sid", "?"))
        return SmsResult(True, "message accepté par Twilio")
    except Exception as exc:
        # Ne pas journaliser l'exception intégrale : elle peut contenir des données client.
        logger.warning("Échec SMS Twilio : %s (code=%s)", type(exc).__name__, getattr(exc, "code", None))
        return SmsResult(False, type(exc).__name__)


def build_appointment_sms(kind: str, garage_name: str, slot=None) -> str:
    if kind == APPOINTMENT_ACCEPTED:
        return (
            f"Bonjour, votre rendez-vous au {garage_name} est confirmé pour le "
            f"{format_slot_fr(slot)}. À bientôt."
        )
    if kind == APPOINTMENT_MODIFIED:
        return (
            f"Bonjour, votre rendez-vous au {garage_name} a été déplacé au "
            f"{format_slot_fr(slot)}. À bientôt."
        )
    if kind == APPOINTMENT_REFUSED:
        return (
            f"Bonjour, votre demande de rendez-vous au {garage_name} n'a malheureusement pas pu "
            "être acceptée. Nous vous invitons à contacter le garage pour convenir d'un autre créneau."
        )
    raise ValueError(f"type de notification inconnu : {kind}")
