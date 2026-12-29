"""Reglas compartidas entre proyectos y ponencias."""
from __future__ import annotations

from django.apps import apps


def titulo_en_uso(evento, titulo: str, usuario) -> bool:
    """
    Coordinación y evaluación enlazan los trabajos por su título. Si dos personas
    usan el mismo en un evento, una sobrescribe el registro de la otra.
    """
    titulo = (titulo or "").strip()
    if not titulo or evento is None:
        return False
    Ponencia = apps.get_model("ponente", "Ponencia")
    Proyecto = apps.get_model("participante", "ProyectoParticipante")
    return (
        Ponencia.objects.filter(evento=evento, titulo__iexact=titulo).exclude(ponente=usuario).exists()
        or Proyecto.objects.filter(evento=evento, nombre_proyecto__iexact=titulo)
        .exclude(participante=usuario).exists()
    )
