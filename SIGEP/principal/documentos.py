"""Documentos de un proyecto o ponencia que puede consultar su evaluador asignado."""
from __future__ import annotations

import os

from django.apps import apps

# (app, modelo) -> [(campo, etiqueta)]. El CV del ponente no se incluye: contiene
# datos personales y no forma parte de lo que se evalúa.
DOCUMENTOS_EVALUABLES = {
    ("participante", "ProyectoParticipante"): [
        ("presentacion", "Presentación"),
        ("informe", "Informe"),
    ],
    ("ponente", "Ponencia"): [
        ("archivo_resumen", "Resumen"),
        ("presentacion", "Presentación"),
        ("diapositivas_presentacion", "Diapositivas"),
        ("resena_biografica", "Reseña biográfica"),
    ],
}


def documentos_por_proyecto(proyecto_ids) -> dict[int, list[dict]]:
    """Documentos cargados, por id de EvaluacionProyecto del evaluador."""
    documentos: dict[int, list[dict]] = {}
    for (app, modelo), campos in DOCUMENTOS_EVALUABLES.items():
        for registro in apps.get_model(app, modelo).objects.filter(evaluacion_proyecto_id__in=proyecto_ids):
            for campo, etiqueta in campos:
                archivo = getattr(registro, campo)
                if archivo:
                    extension = os.path.splitext(archivo.name)[1].lstrip(".").lower()
                    documentos.setdefault(registro.evaluacion_proyecto_id, []).append({
                        "etiqueta": etiqueta,
                        "url": archivo.url,
                        "tipo": extension.upper(),
                        "se_ve_en_navegador": extension == "pdf",
                    })
    return documentos
