"""Envío de enlaces para establecer o restablecer la contraseña."""
from __future__ import annotations

import logging

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

logger = logging.getLogger(__name__)


def enlace_password(request, usuario) -> str:
    ruta = reverse("principal:set_password", kwargs={
        "uidb64": urlsafe_base64_encode(force_bytes(usuario.pk)),
        "token": default_token_generator.make_token(usuario),
    })
    base = (getattr(settings, "SITE_URL", "") or "").rstrip("/")
    return f"{base}{ruta}" if base else request.build_absolute_uri(ruta)


def enviar_enlace_password(request, usuario, asunto: str, introduccion: str) -> bool:
    horas = settings.PASSWORD_RESET_TIMEOUT // 3600
    cuerpo = (
        f"Hola {usuario.get_full_name()},\n\n"
        f"{introduccion}\n\n"
        f"{enlace_password(request, usuario)}\n\n"
        f"El enlace vence en {horas} horas y solo puede usarse una vez.\n\n"
        f"— SIGEP"
    )
    try:
        send_mail(asunto, cuerpo, settings.DEFAULT_FROM_EMAIL, [usuario.email])
        return True
    except Exception:
        logger.exception("No se pudo enviar el enlace de contraseña (usuario id=%s)", usuario.pk)
        return False
