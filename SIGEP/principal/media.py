"""
Entrega de archivos subidos con control de acceso.

Un archivo solo se entrega si está registrado en la base de datos y quien lo pide
es su dueño, un administrador, el coordinador del evento o el evaluador asignado.
"""
from __future__ import annotations

import os

from django.apps import apps
from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.http import FileResponse, Http404

from .documentos import DOCUMENTOS_EVALUABLES
from .permisos import permisos_de

# (app, modelo, campos de archivo, atributo del dueño, ruta al evento, ruta al registro evaluable)
_ARCHIVOS = (
    ("principal", "Usuario", ("foto",), "self", None, None),
    ("coordinador", "PerfilUsuario", ("avatar", "cv"), "usuario_id", None, None),
    ("evaluador", "PerfilUsuario", ("avatar", "cv"), "usuario_id", None, None),
    ("ponente", "PerfilPonente", ("avatar", "cv"), "usuario_id", None, None),
    ("participante", "PerfilParticipante", ("avatar", "cv"), "usuario_id", None, None),
    ("participante", "ProyectoParticipante", ("presentacion", "informe"),
     "participante_id", "evento", "evaluacion_proyecto"),
    ("ponente", "Ponencia",
     ("archivo_resumen", "presentacion", "cv_documento", "resena_biografica", "diapositivas_presentacion"),
     "ponente_id", "evento", "evaluacion_proyecto"),
    ("coordinador", "RubricaAdjunto", ("archivo",), None, "rubrica.evento", None),
    ("evaluador", "RubricaAdjunto", ("archivo",), None, "rubrica.evento", None),
    ("coordinador", "Reporte", ("archivo",), None, "evento", None),
    ("evaluador", "Reporte", ("archivo",), None, "evento", None),
)

_VISIBLES_EN_NAVEGADOR = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}


def _atributo(objeto, ruta: str):
    for parte in ruta.split("."):
        objeto = getattr(objeto, parte, None)
    return objeto


def _registros_del_archivo(ruta: str):
    for app, modelo, campos, dueno, evento, evaluable in _ARCHIVOS:
        for campo in campos:
            for registro in apps.get_model(app, modelo).objects.filter(**{campo: ruta}):
                # El evaluador solo ve los campos que forman parte de lo que evalúa.
                visibles = {c for c, _ in DOCUMENTOS_EVALUABLES.get((app, modelo), ())}
                yield registro, dueno, evento, evaluable if campo in visibles else None


def _puede_ver(usuario, registro, dueno, evento, evaluable) -> bool:
    if usuario.is_superuser or usuario.rol == "ADMIN":
        return True

    if dueno:
        dueno_id = registro.pk if dueno == "self" else getattr(registro, dueno)
        if dueno_id == usuario.pk:
            return True

    if evento and usuario.rol == "COOR":
        if registro._meta.model_name == "reporte" and "coord_reports_view" not in permisos_de(usuario):
            return False
        from coordinador.views import _user_can_manage_evento

        if _user_can_manage_evento(usuario, _atributo(registro, evento)):
            return True

    if evaluable and usuario.rol == "EVAL" and "eval_projects_view" in permisos_de(usuario):
        proyecto = getattr(registro, evaluable)
        return proyecto is not None and proyecto.asignaciones.filter(evaluador=usuario).exists()

    return False


@login_required
def servir_media(request, ruta: str):
    # 404 en todos los casos: no se revela si el archivo existe.
    if not any(_puede_ver(request.user, *datos) for datos in _registros_del_archivo(ruta)):
        raise Http404("Archivo no disponible.")

    try:
        archivo = default_storage.open(ruta, "rb")
    except (OSError, ValueError):
        raise Http404("Archivo no disponible.")

    extension = os.path.splitext(ruta)[1].lower()
    respuesta = FileResponse(
        archivo,
        as_attachment=extension not in _VISIBLES_EN_NAVEGADOR,
        filename=os.path.basename(ruta),
    )
    respuesta["Cache-Control"] = "private, no-store"
    return respuesta
