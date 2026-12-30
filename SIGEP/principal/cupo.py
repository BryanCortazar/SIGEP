"""Cupo de los eventos: lo define quien da de alta el evento y aquí se hace cumplir."""
from __future__ import annotations

from administrador.models import Evento


class CupoLleno(Exception):
    """El evento ya no tiene lugares disponibles."""


def reservar_lugar(evento, usuario=None) -> None:
    """
    Comprueba que haya lugar antes de inscribir. Debe llamarse dentro de una
    transacción: bloquea el evento para que dos personas no tomen el último lugar.
    Quien ya ocupa un lugar siempre pasa.
    """
    evento = Evento.objects.select_for_update().get(pk=evento.pk)
    if evento.lleno_para(usuario):
        raise CupoLleno(f"El evento «{evento.titulo}» ya no tiene lugares disponibles (cupo: {evento.cupo}).")


def error_de_cupo(evento, cupo_nuevo: int) -> str:
    """Mensaje si el cupo nuevo dejaría fuera a personas ya inscritas."""
    ocupados = evento.lugares_ocupados
    if cupo_nuevo and cupo_nuevo < ocupados:
        return f"El cupo no puede ser menor a las {ocupados} personas ya inscritas. Usa 0 para no limitarlo."
    return ""
