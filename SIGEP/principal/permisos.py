"""
Roles y permisos de SIGEP: qué permisos existen y qué exige cada pantalla.

El administrador los asigna por rol en "Roles y permisos". Cada rol solo entra a su
propio módulo, así que únicamente puede recibir permisos de ese módulo. El rol
Administrador siempre tiene acceso total para que nadie quede fuera del sistema.
"""
from __future__ import annotations

from django.contrib.auth.models import Permission

# rol -> (módulo, [(código, nombre, descripción)])
CATALOGO = {
    "ADMIN": ("Administrador", [
        ("adm_dashboard_view", "Ver panel de control", "Consultar los indicadores generales."),
        ("adm_users_view", "Ver usuarios", "Consultar el listado de usuarios."),
        ("adm_users_create", "Crear usuarios", "Registrar cuentas nuevas."),
        ("adm_users_update", "Editar usuarios", "Actualizar datos, rol y estado de las cuentas."),
        ("adm_users_delete", "Eliminar usuarios", "Eliminar cuentas del sistema."),
        ("adm_roles_view", "Ver roles y permisos", "Consultar los permisos de cada rol."),
        ("adm_roles_manage", "Gestionar roles y permisos", "Asignar y retirar permisos a cada rol."),
        ("adm_events_view", "Ver eventos", "Consultar todos los eventos."),
        ("adm_events_manage", "Gestionar eventos", "Crear, editar, publicar y cerrar eventos."),
        ("adm_audit_view", "Ver auditoría", "Consultar la bitácora de movimientos."),
        ("adm_audit_export", "Exportar auditoría", "Descargar la bitácora."),
        ("adm_config_view", "Ver configuración", "Consultar la configuración del sistema."),
        ("adm_config_update", "Editar configuración", "Modificar seguridad, soporte y notificaciones."),
    ]),
    "COOR": ("Coordinador", [
        ("coord_events_view", "Ver eventos coordinados", "Consultar sus eventos y el detalle de cada uno."),
        ("coord_events_manage", "Gestionar eventos coordinados", "Crear, editar, publicar, cerrar y eliminar sus eventos, incluido el cupo."),
        ("coord_schedule_manage", "Gestionar cronograma", "Consultar, crear, editar y eliminar actividades."),
        ("coord_registrations_manage", "Gestionar inscripciones", "Consultar, inscribir, retirar y exportar personas del evento."),
        ("coord_evaluators_manage", "Gestionar evaluadores", "Asignar evaluadores a los trabajos."),
        ("coord_rubrics_manage", "Gestionar rúbricas", "Crear, editar y eliminar rúbricas y sus adjuntos."),
        ("coord_spaces_manage", "Gestionar espacios", "Asignar, editar y liberar espacios."),
        ("coord_reports_view", "Ver reportes", "Consultar y descargar los reportes generados."),
        ("coord_reports_manage", "Generar reportes", "Generar, editar y eliminar reportes."),
    ]),
    "EVAL": ("Evaluador", [
        ("eval_projects_view", "Ver proyectos asignados", "Consultar sus trabajos asignados, sus documentos, la rúbrica y el horario."),
        ("eval_projects_score", "Evaluar proyectos", "Calificar y enviar evaluaciones."),
        ("eval_reports_view", "Ver historial", "Consultar las evaluaciones que ya realizó."),
    ]),
    "PON": ("Ponente", [
        ("pon_events_view", "Ver eventos disponibles", "Consultar convocatorias y sus ponencias registradas."),
        ("pon_submissions_create", "Registrar ponencias", "Registrar una ponencia en un evento."),
        ("pon_submissions_update", "Editar ponencias", "Actualizar los datos de su ponencia."),
        ("pon_submissions_delete", "Eliminar ponencias", "Retirar su ponencia de un evento."),
        ("pon_materials_upload", "Cargar materiales", "Subir documentos y presentaciones."),
        ("pon_constancias_view", "Ver constancias", "Consultar y descargar sus constancias."),
    ]),
    "PART": ("Participante", [
        ("part_events_view", "Ver eventos disponibles", "Consultar eventos, programa y sus proyectos."),
        ("part_registrations_create", "Registrar proyectos", "Inscribirse a un evento con un proyecto."),
        ("part_registrations_update", "Editar proyectos", "Actualizar su proyecto y subir documentos."),
        ("part_registrations_delete", "Eliminar proyectos", "Retirar su proyecto de un evento."),
        ("part_constancias_view", "Ver constancias", "Consultar y descargar su constancia."),
    ]),
}

# Permisos que no sirven sin otro: al guardar se agrega también el requerido.
REQUIERE = {
    "coord_events_manage": "coord_events_view",
    "coord_reports_manage": "coord_reports_view",
    "eval_projects_score": "eval_projects_view",
    "pon_submissions_create": "pon_events_view",
    "pon_submissions_update": "pon_events_view",
    "pon_submissions_delete": "pon_events_view",
    "part_registrations_create": "part_events_view",
    "part_registrations_update": "part_events_view",
    "part_registrations_delete": "part_events_view",
}

LIBRE = ""  # Solo exige el rol del módulo: panel, cuenta propia y datos personales.

# Vista -> permiso. Una vista ausente se deniega. Si el permiso depende de la operación:
# "ver" para consultar, "modificar" para POST, o "acciones" según el campo "action".
_POR_PERMISO = {
    LIBRE: (
        "coordinador:dashboard", "coordinador:configuracion",
        "coordinador:evento_seleccionar", "coordinador:evento_seleccionar_directo",
        "evaluador:dashboard", "evaluador:panel", "evaluador:configuracion",
        "ponente:dashboard", "ponente:panel", "ponente:configuracion",
        "ponente:horario", "ponente:resultados", "ponente:historial",
        "participante:panel_participante", "participante:panel", "participante:configuracion",
        "participante:mi_pase", "participante:validar_pase_qr",
    ),
    "coord_events_view": ("coordinador:eventos", "coordinador:gestion_evento"),
    "coord_events_manage": (
        "coordinador:evento_guardar", "coordinador:evento_crear",
        "coordinador:evento_cambiar_estado", "coordinador:evento_eliminar",
    ),
    "coord_schedule_manage": (
        "coordinador:cronograma", "coordinador:cronograma_guardar", "coordinador:cronograma_eliminar",
    ),
    "coord_registrations_manage": (
        "coordinador:inscripciones", "coordinador:inscripcion_guardar",
        "coordinador:inscripcion_eliminar", "coordinador:inscripciones_exportar_csv",
    ),
    "coord_evaluators_manage": (
        "coordinador:evaluadores", "coordinador:eval_proyecto_guardar",
        "coordinador:eval_proyecto_eliminar", "coordinador:eval_gestionar_guardar",
    ),
    "coord_rubrics_manage": (
        "coordinador:rubricas", "coordinador:rubrica_guardar", "coordinador:rubrica_eliminar",
        "coordinador:rubrica_adjunto_descargar", "coordinador:rubrica_adjunto_eliminar",
    ),
    "coord_spaces_manage": (
        "coordinador:espacios", "coordinador:espacio_guardar", "coordinador:espacio_eliminar",
    ),
    "coord_reports_view": ("coordinador:reportes", "coordinador:reporte_descargar"),
    "coord_reports_manage": (
        "coordinador:reporte_generar", "coordinador:reporte_editar", "coordinador:reporte_eliminar",
    ),
    "eval_projects_view": ("evaluador:proyectos", "evaluador:documentos", "evaluador:horario"),
    "eval_reports_view": ("evaluador:historial",),
    "pon_materials_upload": ("ponente:participacion",),
    "pon_constancias_view": ("ponente:constancia", "ponente:descargar_constancia_pdf"),
    "part_events_view": ("participante:programa",),
    "part_registrations_update": ("participante:gestionar_participacion",),
    "part_registrations_delete": ("participante:eliminar_proyecto",),
    "part_constancias_view": (
        "participante:constancia", "participante:constancia_previa", "participante:descargar_constancia_pdf",
    ),
}
REGLAS = {vista: codigo for codigo, vistas in _POR_PERMISO.items() for vista in vistas}
REGLAS.update({
    "evaluador:formulario": {"ver": "eval_projects_view", "modificar": "eval_projects_score"},
    "ponente:inscripcion": {"ver": "pon_events_view", "acciones": {
        "registrar": "pon_submissions_create",
        "editar": "pon_submissions_update",
        "eliminar": "pon_submissions_delete",
    }},
    "participante:elegir_evento": {"ver": "part_events_view", "acciones": {
        "registrar": "part_registrations_create",
        "editar": "part_registrations_update",
    }},
})


def nombre_grupo(rol: str) -> str:
    return f"SIGEP_ROLE_{rol}"


def codigos_de_rol(rol: str) -> set[str]:
    """Permisos que se pueden asignar a un rol."""
    if rol == "ADMIN":
        return {codigo for _, permisos in CATALOGO.values() for codigo, _, _ in permisos}
    return {codigo for codigo, _, _ in CATALOGO[rol][1]} if rol in CATALOGO else set()


def con_requeridos(codigos: set[str]) -> set[str]:
    return codigos | {REQUIERE[c] for c in codigos if c in REQUIERE}


def permisos_de(usuario) -> set[str]:
    """
    Permisos vigentes. Se leen del rol en cada petición: un cambio del
    administrador aplica de inmediato, sin volver a iniciar sesión.
    """
    if not usuario.is_authenticated:
        return set()
    if not hasattr(usuario, "_permisos_sigep"):
        if usuario.is_superuser or usuario.rol == "ADMIN":
            permisos = codigos_de_rol("ADMIN")
        else:
            permisos = set(Permission.objects.filter(
                group__name=nombre_grupo(usuario.rol), codename__in=codigos_de_rol(usuario.rol)
            ).values_list("codename", flat=True))
        usuario._permisos_sigep = permisos
    return usuario._permisos_sigep


def puede_acceder(request) -> bool:
    regla = REGLAS.get(request.resolver_match.view_name)
    if isinstance(regla, dict):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            regla = regla["ver"]
        elif "acciones" in regla:
            accion = (request.POST.get("action") or "").strip()
            regla = regla["acciones"].get(accion, regla["ver"])
        else:
            regla = regla["modificar"]
    if regla is None:
        return False
    return regla == LIBRE or regla in permisos_de(request.user)


def contexto(request):
    """Deja `permisos` en las plantillas para ocultar lo que el usuario no puede usar."""
    usuario = getattr(request, "user", None)
    return {"permisos": permisos_de(usuario) if usuario is not None else set()}
