"""Utilidades de red compartidas."""
from __future__ import annotations

from ipaddress import ip_address

from django.conf import settings


def ip_cliente(request) -> str | None:
    """
    IP real del cliente.

    X-Forwarded-For lo puede escribir cualquiera, así que solo se toma en cuenta
    cuando DETRAS_DE_PROXY=True, y únicamente el último valor: el que agrega
    nuestro propio proxy.
    """
    if request is None:
        return None

    valor = request.META.get("REMOTE_ADDR") or ""
    if getattr(settings, "DETRAS_DE_PROXY", False):
        reenviadas = request.META.get("HTTP_X_FORWARDED_FOR") or ""
        valor = reenviadas.split(",")[-1].strip() or valor

    try:
        return str(ip_address(valor))
    except ValueError:
        return None
