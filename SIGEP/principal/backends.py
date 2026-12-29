"""Autenticación por usuario o correo, con bloqueo ante intentos repetidos."""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from .red import ip_cliente


def _entero_config(clave: str, defecto: int) -> int:
    from administrador.models import ConfiguracionSistema

    valor = ConfiguracionSistema.objects.filter(clave=clave).values_list("valor", flat=True).first()
    try:
        return max(1, int(valor))
    except (TypeError, ValueError):
        return defecto


def minutos_de_bloqueo() -> int:
    return _entero_config("seguridad_bloqueo_minutos", 15)


def esta_bloqueado(request, username: str) -> bool:
    """
    Decide con la bitácora si hay demasiados fallos recientes. Usa los valores de
    Administrador > Configuración. Hay tres topes:
      - misma cuenta desde la misma IP: el máximo configurado
      - misma cuenta desde cualquier IP: x10 (ataque distribuido)
      - misma IP contra cualquier cuenta: x10 (deja margen a redes compartidas)
    """
    from administrador.models import AuditoriaLog

    maximo = _entero_config("seguridad_max_intentos_login", 5)
    desde = timezone.now() - timedelta(minutes=minutos_de_bloqueo())
    fallos = AuditoriaLog.objects.filter(accion_tipo="LOGIN_FALLIDO", fecha__gte=desde)
    ip = ip_cliente(request)

    if ip and fallos.filter(ip_origen=ip).count() >= maximo * 10:
        return True

    # Un acceso correcto reinicia la cuenta de fallos de ese usuario.
    ultimo_acceso = (
        AuditoriaLog.objects.filter(
            accion_tipo="LOGIN", usuario__username__iexact=username, fecha__gte=desde
        )
        .order_by("-fecha")
        .values_list("fecha", flat=True)
        .first()
    )
    if ultimo_acceso:
        fallos = fallos.filter(fecha__gt=ultimo_acceso)

    de_la_cuenta = fallos.filter(objeto_id=clave_identidad(username))
    return (
        de_la_cuenta.filter(ip_origen=ip).count() >= maximo
        or de_la_cuenta.count() >= maximo * 10
    )


def clave_identidad(username) -> str:
    """Identificador estable y corto (cabe en AuditoriaLog.objeto_id)."""
    return str(username or "").strip().lower()[:60]


class SigepBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None or password is None:
            return None

        if "@" in username:
            real = (
                get_user_model().objects.filter(email__iexact=username.strip())
                .values_list("username", flat=True)
                .first()
            )
            username = real or username

        if request is not None and esta_bloqueado(request, username):
            request.login_bloqueado = True
            raise PermissionDenied("Demasiados intentos fallidos.")

        usuario = super().authenticate(request, username=username, password=password, **kwargs)
        if usuario is None and request is not None:
            request.login_identidad = username
        return usuario
