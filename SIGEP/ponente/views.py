from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, models, transaction
from django.db.models import Avg, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import get_template
from django.utils import timezone
from xhtml2pdf import pisa

from administrador.models import Evento
from administrador.utils_auditoria import registrar_auditoria
from coordinador.models import Inscripcion
from evaluador.models import EvaluacionAsignacion, EvaluacionEntrega
from principal.cupo import CupoLleno, reservar_lugar

from .forms import (
    GestionParticipacionForm,
    PonenciaForm,
    SeleccionEventoForm,
    PonenteCuentaForm,
    PonentePerfilForm,
)
from .models import Ponencia, PerfilPonente


def _errores_texto(form) -> str:
    return " ".join(str(error) for errores in form.errors.values() for error in errores)


def _generar_folio_constancia(ponencia: Ponencia) -> str:
    fecha = timezone.localdate().strftime("%Y%m%d")
    return f"CONST-PON-{fecha}-{ponencia.id:06d}"


def _resolve_ponente_profile(user):
    """
    Obtiene o crea un perfil persistente del ponente sin depender de un
    nombre de relación externo al módulo.
    """
    perfil, created = PerfilPonente.objects.get_or_create(usuario=user)

    if created:
        seeded = False
        for attr in ["institucion", "especialidad", "telefono", "bio"]:
            value = getattr(user, attr, "")
            if value:
                setattr(perfil, attr, value)
                seeded = True

        avatar = getattr(user, "avatar", None)
        if avatar:
            perfil.avatar = avatar
            seeded = True

        cv = getattr(user, "cv", None)
        if cv:
            perfil.cv = cv
            seeded = True

        if seeded:
            perfil.save()

    return perfil


def _resumen_evaluacion_ponencia(ponencia: Ponencia | None) -> dict:
    resumen = {
        "promedio_general": Decimal("0.0"),
        "total_evaluaciones": 0,
        "evaluaciones_asignadas": 0,
        "avance_porcentaje": 0,
        "estado_resultado": "Sin evaluación",
        "comentarios": [],
        "evaluadores_estado": [],
        "evaluacion_completa": False,
    }

    if not ponencia or not ponencia.evaluacion_proyecto:
        return resumen

    proyecto = ponencia.evaluacion_proyecto

    asignaciones_qs = (
        EvaluacionAsignacion.objects
        .select_related("evaluador")
        .filter(proyecto=proyecto)
        .order_by("evaluador__first_name", "evaluador__last_name", "evaluador__email", "id")
    )

    entregas_qs = (
        EvaluacionEntrega.objects
        .select_related("asignacion", "asignacion__evaluador")
        .filter(asignacion__proyecto=proyecto)
        .order_by("asignacion_id", "-fecha_envio", "-actualizado_en", "-id")
    )

    entregas_map = {}
    for entrega in entregas_qs:
        entregas_map.setdefault(entrega.asignacion_id, entrega)

    entregas_enviadas = [
        entrega
        for entrega in entregas_map.values()
        if entrega.estado == EvaluacionEntrega.ESTADO_ENVIADA
    ]

    resumen["evaluaciones_asignadas"] = asignaciones_qs.count()
    resumen["total_evaluaciones"] = len(entregas_enviadas)

    if resumen["evaluaciones_asignadas"] > 0:
        resumen["avance_porcentaje"] = int(
            (resumen["total_evaluaciones"] / resumen["evaluaciones_asignadas"]) * 100
        )

    if entregas_enviadas:
        promedio_db = (
            EvaluacionEntrega.objects
            .filter(pk__in=[ent.pk for ent in entregas_enviadas])
            .aggregate(promedio=Avg("calificacion"))["promedio"]
        )
        if promedio_db is not None:
            resumen["promedio_general"] = Decimal(str(promedio_db)).quantize(Decimal("0.1"))

    if resumen["evaluaciones_asignadas"] == 0:
        resumen["estado_resultado"] = "Pendiente de asignación"
    elif resumen["total_evaluaciones"] == 0:
        resumen["estado_resultado"] = "Evaluación no iniciada"
    elif resumen["total_evaluaciones"] < resumen["evaluaciones_asignadas"]:
        resumen["estado_resultado"] = "Evaluación en progreso"
    else:
        resumen["estado_resultado"] = "Evaluación finalizada"
        resumen["evaluacion_completa"] = True

    comentarios = []
    for entrega in entregas_enviadas:
        if not (entrega.observaciones_generales or "").strip():
            continue
        evaluador = entrega.asignacion.evaluador
        comentarios.append({
            "evaluador": f"{evaluador.first_name} {evaluador.last_name}".strip() or evaluador.username,
            "rol": "Evaluador",
            "comentario": entrega.observaciones_generales,
            "calificacion": entrega.calificacion,
            "fecha": entrega.fecha_envio or entrega.actualizado_en,
        })
    resumen["comentarios"] = comentarios

    evaluadores_estado = []
    for asignacion in asignaciones_qs:
        evaluador = asignacion.evaluador
        entrega = entregas_map.get(asignacion.id)
        evaluadores_estado.append({
            "nombre": f"{evaluador.first_name} {evaluador.last_name}".strip() or evaluador.username,
            "estado": (
                "Enviada"
                if entrega and entrega.estado == EvaluacionEntrega.ESTADO_ENVIADA
                else "Pendiente"
            ),
            "calificacion": (
                entrega.calificacion
                if entrega and entrega.estado == EvaluacionEntrega.ESTADO_ENVIADA
                else None
            ),
        })
    resumen["evaluadores_estado"] = evaluadores_estado
    return resumen


def _constancia_disponible_para_ponencia(ponencia: Ponencia | None, resumen: dict | None = None) -> bool:
    if not ponencia:
        return False
    if ponencia.estado_programacion == Ponencia.PROG_CANCELADO:
        return False
    if ponencia.estado == Ponencia.ESTADO_RECHAZADA:
        return False
    resumen = resumen or _resumen_evaluacion_ponencia(ponencia)
    return bool(resumen.get("evaluacion_completa"))


def _nombre_evento_seguro(evento) -> str:
    if not evento:
        return "Evento"
    return getattr(evento, "nombre", "") or getattr(evento, "titulo", "") or "Evento"


def _formatear_hora_segura(valor) -> str:
    if not valor:
        return "Por definir"
    try:
        return valor.strftime("%H:%M")
    except Exception:
        return str(valor)


def _formatear_rango_horario(inicio, fin) -> str:
    if inicio and fin:
        return f"{_formatear_hora_segura(inicio)} - {_formatear_hora_segura(fin)}"
    if inicio:
        return _formatear_hora_segura(inicio)
    return "Por definir"


def _decorar_ponencia_horario(item: Ponencia) -> Ponencia:
    item.rango_horario = _formatear_rango_horario(item.hora_inicio, item.hora_fin)
    item.evento_display = _nombre_evento_seguro(item.evento)
    item.espacio_display = item.espacio_asignado or "Por definir"
    return item




def _build_constancia_state_ponencia(request_user, ponencia: Ponencia | None) -> dict:
    resumen = _resumen_evaluacion_ponencia(ponencia)
    evento = getattr(ponencia, "evento", None) if ponencia else None
    evento_nombre = _nombre_evento_seguro(evento) if evento else "Evento"
    fecha_evento = getattr(evento, "fecha", None) if evento else None
    nombre_ponente = (
        request_user.get_full_name().strip()
        if hasattr(request_user, "get_full_name")
        else ""
    ) or getattr(request_user, "username", "") or "Ponente"

    if ponencia:
        try:
            tipo_ponencia = ponencia.get_tipo_display()
        except Exception:
            tipo_ponencia = getattr(ponencia, "tipo", "") or "Ponencia"
    else:
        tipo_ponencia = "Ponencia"

    return {
        "ponencia": ponencia,
        "nombre_ponente": nombre_ponente,
        "correo_contacto": getattr(request_user, "email", "") or "",
        "evento_nombre": evento_nombre,
        "fecha_evento": fecha_evento,
        "promedio": resumen.get("promedio_general"),
        "total_evaluadores": resumen.get("evaluaciones_asignadas", 0),
        "evaluaciones_enviadas": resumen.get("total_evaluaciones", 0),
        "evaluacion_concluida": resumen.get("evaluacion_completa", False),
        "porcentaje_evaluacion": resumen.get("avance_porcentaje", 0),
        "titulo_ponencia": getattr(ponencia, "titulo", "") if ponencia else "",
        "tipo_ponencia": tipo_ponencia,
        "area_tematica": getattr(ponencia, "area_tematica", "") if ponencia else "",
        "autores": getattr(ponencia, "autores", "") if ponencia else "",
        "resumen_ponencia": getattr(ponencia, "resumen", "") if ponencia else "",
        "fecha_programada": getattr(ponencia, "fecha_programada", None) if ponencia else None,
        "hora_inicio": getattr(ponencia, "hora_inicio", None) if ponencia else None,
        "hora_fin": getattr(ponencia, "hora_fin", None) if ponencia else None,
        "espacio_asignado": getattr(ponencia, "espacio_asignado", "") if ponencia else "",
        "folio_constancia": getattr(ponencia, "folio_constancia", "") if ponencia else "",
        "constancia_emitida": bool((getattr(ponencia, "folio_constancia", "") or "").strip()) if ponencia else False,
        "estado_resultado": resumen.get("estado_resultado", "Sin evaluación"),
    }

def _asegurar_inscripcion_ponente(evento: Evento, usuario) -> Inscripcion:
    """
    Garantiza que el usuario quede inscrito en el evento como PONENTE
    cuando registra o actualiza una ponencia.
    """
    reservar_lugar(evento, usuario)
    inscripcion, _ = Inscripcion.objects.get_or_create(
        evento=evento,
        usuario=usuario,
        defaults={"rol": Inscripcion.ROL_PONENTE},
    )
    if inscripcion.rol != Inscripcion.ROL_PONENTE:
        inscripcion.rol = Inscripcion.ROL_PONENTE
        inscripcion.save(update_fields=["rol", "actualizado_en"])
    return inscripcion


def _limpiar_inscripcion_ponente_si_corresponde(evento: Evento, usuario) -> None:
    """
    Si el usuario ya no tiene ponencias en el evento, elimina su inscripción
    de ponente para no dejar basura operativa.
    """
    tiene_ponencias = Ponencia.objects.filter(evento=evento, ponente=usuario).exists()
    if tiene_ponencias:
        return

    Inscripcion.objects.filter(
        evento=evento,
        usuario=usuario,
        rol=Inscripcion.ROL_PONENTE,
    ).delete()



def _validar_datos_basicos_ponencia(post_data) -> list[str]:
    """
    Valida los datos académicos mínimos del registro inicial de ponencia.
    Los archivos y la presentación se cargan después en Gestión de Participación.
    """
    campos = {
        "titulo": "Título",
        "tipo": "Tipo",
        "area_tematica": "Área temática",
        "resumen": "Resumen",
        "autores": "Autores",
    }
    errores = []
    for campo, etiqueta in campos.items():
        if not (post_data.get(campo) or "").strip():
            errores.append(f"{etiqueta} es obligatorio.")
    return errores


def _validar_documentacion_participacion(ponencia: Ponencia, post_data, files) -> list[str]:
    """
    Valida que la gestión de participación cuente con la documentación mínima
    requerida antes de permitir guardar cambios.
    """
    errores = []

    tiene_cv = bool(files.get("cv_documento") or getattr(ponencia, "cv_documento", None))
    tiene_resena = bool(files.get("resena_biografica") or getattr(ponencia, "resena_biografica", None))
    tiene_diapositivas = bool(files.get("diapositivas_presentacion") or getattr(ponencia, "diapositivas_presentacion", None))
    req_tecnicos = (post_data.get("requerimientos_tecnicos") or "").strip()

    if not tiene_cv:
        errores.append("Debes cargar el Curriculum Vitae en formato PDF.")
    if not tiene_resena:
        errores.append("Debes cargar la reseña biográfica en formato PDF.")
    if not tiene_diapositivas:
        errores.append("Debes cargar las diapositivas o presentación en formato PDF, PPT o PPTX.")
    if not req_tecnicos:
        errores.append("Debes capturar los requerimientos técnicos de la presentación.")

    return errores



def _get_ponencia_propietaria_or_redirect(request, ponencia_id, redirect_name: str = "ponente:dashboard"):
    """
    Resuelve una ponencia verificando que pertenezca al usuario autenticado.
    Si el ID no existe o pertenece a otro ponente, no expone información técnica:
    muestra un mensaje por modal y redirige de forma controlada.
    """
    try:
        ponencia_id_int = int(ponencia_id)
    except (TypeError, ValueError):
        messages.error(request, "La ponencia solicitada no es válida.")
        return None, redirect(redirect_name)

    ponencia = (
        Ponencia.objects
        .select_related("evento", "evaluacion_proyecto")
        .filter(pk=ponencia_id_int, ponente=request.user)
        .first()
    )

    if ponencia is None:
        messages.error(request, "No tienes permisos para acceder a esta ponencia o el registro no existe.")
        return None, redirect(redirect_name)

    return ponencia, None


@login_required
def panel(request):
    qs = Ponencia.objects.select_related("evento", "evaluacion_proyecto").filter(ponente=request.user)

    kpi_ponencias_activas = qs.exclude(estado=Ponencia.ESTADO_RECHAZADA).count()

    kpi_archivos_pendientes = qs.filter(
        models.Q(cv_documento__isnull=True) | models.Q(cv_documento="") |
        models.Q(resena_biografica__isnull=True) | models.Q(resena_biografica="") |
        models.Q(diapositivas_presentacion__isnull=True) | models.Q(diapositivas_presentacion="") |
        models.Q(requerimientos_tecnicos__isnull=True) | models.Q(requerimientos_tecnicos="")
    ).count()

    proximo = (
        qs.filter(
            fecha_programada__isnull=False,
            hora_inicio__isnull=False,
            hora_fin__isnull=False,
        )
        .exclude(estado_programacion=Ponencia.PROG_CANCELADO)
        .order_by("fecha_programada", "hora_inicio", "id")
        .first()
    ) or qs.exclude(estado=Ponencia.ESTADO_RECHAZADA).order_by("-actualizado_en").first()

    estado_label_map = {
        Ponencia.ESTADO_REGISTRADA: "Registrado",
        Ponencia.ESTADO_EN_REVISION: "En revisión",
        Ponencia.ESTADO_ACEPTADA: "Aceptado",
        Ponencia.ESTADO_RECHAZADA: "Rechazado",
    }

    recientes = []
    for p in qs.order_by("-actualizado_en")[:3]:
        recientes.append({
            "id": p.id,
            "titulo": p.titulo,
            "tipo": p.tipo or "Ponencia",
            "fecha": timezone.localtime(p.actualizado_en).strftime("%d/%m/%Y %H:%M"),
            "estado": p.estado,
            "estado_label": estado_label_map.get(p.estado, p.estado),
            "evento_id": p.evento_id,
            "evento_nombre": p.nombre_evento(),
        })

    hoy = timezone.localdate()
    dias = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
    meses = [
        "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
        "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"
    ]
    fecha_larga = f"{dias[hoy.weekday()]}, {hoy.day} de {meses[hoy.month - 1]}, {hoy.year}"

    return render(request, "ponente/dashboard/panel.html", {
        "active": "panel",
        "fecha_larga": fecha_larga,
        "kpi_ponencias_activas": kpi_ponencias_activas,
        "kpi_archivos_pendientes": kpi_archivos_pendientes,
        "kpi_delta": "+0 esta semana",
        "proximo": proximo,
        "recientes": recientes,
    })


@login_required
def inscripcion(request):
    eventos = Evento.objects.filter(estado="PUBLICADO").order_by("-fecha", "-id")

    evento_id = request.GET.get("evento")
    evento_sel = None

    if evento_id:
        try:
            evento_sel = eventos.get(pk=int(evento_id))
        except (ValueError, Evento.DoesNotExist):
            evento_sel = None
            messages.error(request, "El evento seleccionado no es válido o ya no está disponible.")

    if request.method == "POST":
        action = (request.POST.get("action") or "").strip()

        if action == "select_event":
            form_sel = SeleccionEventoForm(request.POST)
            if form_sel.is_valid():
                eid = form_sel.cleaned_data["evento_id"]
                if eventos.filter(pk=eid).exists():
                    return redirect(f"{request.path}?evento={eid}")
            messages.error(request, "Selecciona un evento válido.")
            return redirect(request.path)

        if action == "registrar":
            if not evento_sel:
                messages.error(request, "Debes seleccionar un evento antes de registrar tu ponencia.")
                return redirect(request.path)
            if Ponencia.objects.filter(evento=evento_sel, ponente=request.user).exists():
                messages.error(request, "Solo puedes registrar una ponencia por evento.")
                return redirect(f"{request.path}?evento={evento_sel.id}")

            errores_basicos = _validar_datos_basicos_ponencia(request.POST)
            form = PonenciaForm(request.POST, evento=evento_sel, usuario=request.user)

            if errores_basicos:
                for error in errores_basicos:
                    messages.error(request, error)

                ponencias = Ponencia.objects.filter(
                    evento=evento_sel,
                    ponente=request.user
                ).order_by("-actualizado_en")

                return render(request, "ponente/inscripcion/inscripcion.html", {
                    "active": "inscripcion",
                    "eventos": eventos,
                    "evento_sel": evento_sel,
                    "ponencias": ponencias,
                    "puede_registrar": True,
                    "form_registrar": form,
                    "abrir_modal_registro": True,
                    "errores_registro": errores_basicos,
                })

            if form.is_valid():
                ponencia = form.save(commit=False)
                ponencia.evento = evento_sel
                ponencia.ponente = request.user
                ponencia.estado = Ponencia.ESTADO_REGISTRADA

                # Los documentos y la presentación se cargan después en Gestión de Participación.
                ponencia.archivo_resumen = None
                ponencia.presentacion = None

                try:
                    with transaction.atomic():
                        ponencia.save()
                        _asegurar_inscripcion_ponente(evento_sel, request.user)

                    registrar_auditoria(
                        request=request,
                        accion=f"PONENCIAS | CREAR | {ponencia.titulo}",
                        modulo="PONENCIAS",
                        accion_tipo="CREAR",
                        entidad="Ponencia",
                        objeto_id=ponencia.pk,
                        resultado="EXITOSO",
                        detalles={"evento_id": evento_sel.id, "evento": evento_sel.titulo},
                    )
                    messages.success(
                        request,
                        "La ponencia fue registrada correctamente. Ahora puedes completar la documentación desde Gestión de Participación.",
                    )
                except IntegrityError:
                    messages.error(request, "Ya tienes una ponencia registrada en este evento.")
                except CupoLleno as exc:
                    messages.error(request, str(exc))

                return redirect(f"{request.path}?evento={evento_sel.id}")

            messages.error(request, "No fue posible registrar la ponencia. " + _errores_texto(form))

            ponencias = Ponencia.objects.filter(
                evento=evento_sel,
                ponente=request.user
            ).order_by("-actualizado_en")

            return render(request, "ponente/inscripcion/inscripcion.html", {
                "active": "inscripcion",
                "eventos": eventos,
                "evento_sel": evento_sel,
                "ponencias": ponencias,
                "puede_registrar": True,
                "form_registrar": form,
                "abrir_modal_registro": True,
                "errores_registro": [],
            })

        if action == "editar":
            if not evento_sel:
                messages.error(request, "Debes seleccionar un evento válido.")
                return redirect(request.path)

            ponencia_id = request.POST.get("ponencia_id")
            ponencia, redir = _get_ponencia_propietaria_or_redirect(request, ponencia_id, "ponente:inscripcion")
            if redir:
                return redir
            if ponencia.evento_id != evento_sel.id:
                messages.error(request, "La ponencia seleccionada no pertenece al evento activo.")
                return redirect(f"{request.path}?evento={evento_sel.id}")

            if not ponencia.puede_editar():
                messages.error(request, "Esta ponencia ya no permite edición.")
                return redirect(f"{request.path}?evento={evento_sel.id}")

            form = PonenciaForm(request.POST, instance=ponencia, evento=evento_sel, usuario=request.user)
            if form.is_valid():
                try:
                    with transaction.atomic():
                        form.save()
                        _asegurar_inscripcion_ponente(evento_sel, request.user)

                    registrar_auditoria(
                        request=request,
                        accion=f"PONENCIAS | EDITAR | {ponencia.titulo}",
                        modulo="PONENCIAS",
                        accion_tipo="EDITAR",
                        entidad="Ponencia",
                        objeto_id=ponencia.pk,
                        resultado="EXITOSO",
                        detalles={"evento_id": evento_sel.id, "evento": evento_sel.titulo},
                    )
                    messages.success(request, "La ponencia fue actualizada correctamente.")
                except IntegrityError:
                    messages.error(request, "Ya tienes una ponencia registrada en este evento.")
                except CupoLleno as exc:
                    messages.error(request, str(exc))
            else:
                messages.error(request, "No fue posible actualizar la ponencia. " + _errores_texto(form))

            return redirect(f"{request.path}?evento={evento_sel.id}")

        if action == "eliminar":
            if not evento_sel:
                messages.error(request, "Debes seleccionar un evento válido.")
                return redirect(request.path)

            ponencia_id = request.POST.get("ponencia_id")
            ponencia, redir = _get_ponencia_propietaria_or_redirect(request, ponencia_id, "ponente:inscripcion")
            if redir:
                return redir
            if ponencia.evento_id != evento_sel.id:
                messages.error(request, "La ponencia seleccionada no pertenece al evento activo.")
                return redirect(f"{request.path}?evento={evento_sel.id}")

            if not ponencia.puede_editar():
                messages.error(request, "Esta ponencia ya no permite eliminación.")
                return redirect(f"{request.path}?evento={evento_sel.id}")

            ponencia_id_deleted = ponencia.pk
            ponencia_titulo = ponencia.titulo
            with transaction.atomic():
                ponencia.delete()
                _limpiar_inscripcion_ponente_si_corresponde(evento_sel, request.user)

            registrar_auditoria(
                request=request,
                accion=f"PONENCIAS | ELIMINAR | {ponencia_titulo}",
                modulo="PONENCIAS",
                accion_tipo="ELIMINAR",
                entidad="Ponencia",
                objeto_id=ponencia_id_deleted,
                resultado="EXITOSO",
                detalles={"evento_id": evento_sel.id, "evento": evento_sel.titulo},
            )
            messages.success(request, "La ponencia fue eliminada correctamente.")
            return redirect(f"{request.path}?evento={evento_sel.id}")

    ponencias = Ponencia.objects.none()
    if evento_sel:
        ponencias = Ponencia.objects.filter(
            evento=evento_sel,
            ponente=request.user
        ).order_by("-actualizado_en")

    cupo_lleno = bool(evento_sel) and evento_sel.lleno_para(request.user)
    puede_registrar = bool(evento_sel) and not ponencias.exists() and not cupo_lleno

    return render(request, "ponente/inscripcion/inscripcion.html", {
        "active": "inscripcion",
        "eventos": eventos,
        "evento_sel": evento_sel,
        "ponencias": ponencias,
        "puede_registrar": puede_registrar,
        "cupo_lleno": cupo_lleno and not ponencias.exists(),
        "form_registrar": PonenciaForm(),
    })


@login_required
def gestionar_participacion(request):
    ponencia_id = request.GET.get("ponencia")
    ponencias = Ponencia.objects.filter(ponente=request.user).select_related("evento").order_by("-actualizado_en")

    ponencia_sel = None
    if ponencia_id:
        ponencia_sel, redir = _get_ponencia_propietaria_or_redirect(request, ponencia_id, "ponente:participacion")
        if redir:
            return redir
    else:
        ponencia_sel = ponencias.first()

    if request.method == "POST":
        if not ponencia_sel:
            messages.error(request, "No se encontró una ponencia válida para gestionar.")
            return redirect("ponente:inscripcion")

        form = GestionParticipacionForm(request.POST, request.FILES, instance=ponencia_sel)
        errores_documentacion = _validar_documentacion_participacion(ponencia_sel, request.POST, request.FILES)

        if errores_documentacion:
            for error in errores_documentacion:
                messages.error(request, error)

            return render(request, "ponente/participacion/gestionar.html", {
                "active": "participacion",
                "ponencias": ponencias,
                "ponencia_sel": ponencia_sel,
                "form": form,
                "errores_documentacion": errores_documentacion,
            })

        if form.is_valid():
            registro = form.save(commit=False)

            if request.FILES.get("cv_documento"):
                registro.cv_estado = Ponencia.DOC_EN_REVISION

            if request.FILES.get("resena_biografica"):
                registro.resena_estado = Ponencia.DOC_EN_REVISION

            if request.FILES.get("diapositivas_presentacion"):
                registro.diapositivas_estado = Ponencia.DOC_EN_REVISION

            registro.save()
            registrar_auditoria(
                request=request,
                accion=f"PONENCIAS | ACTUALIZAR_DOCUMENTACION | {registro.titulo}",
                modulo="PONENCIAS",
                accion_tipo="ACTUALIZAR_DOCUMENTACION",
                entidad="Ponencia",
                objeto_id=registro.pk,
                resultado="EXITOSO",
                detalles={"evento_id": registro.evento_id, "evento": registro.nombre_evento()},
            )
            messages.success(request, "La documentación de participación fue actualizada correctamente.")
            return redirect(f"{request.path}?ponencia={registro.id}")

        messages.error(request, "No fue posible guardar la documentación. " + _errores_texto(form))

    form = GestionParticipacionForm(instance=ponencia_sel) if ponencia_sel else GestionParticipacionForm()

    return render(request, "ponente/participacion/gestionar.html", {
        "active": "participacion",
        "ponencias": ponencias,
        "ponencia_sel": ponencia_sel,
        "form": form,
    })


@login_required
def mi_horario(request):
    horarios = (
        Ponencia.objects.select_related("evento")
        .filter(
            ponente=request.user,
            fecha_programada__isnull=False,
            hora_inicio__isnull=False,
            hora_fin__isnull=False,
        )
        .exclude(estado_programacion=Ponencia.PROG_CANCELADO)
        .order_by("fecha_programada", "hora_inicio", "id")
    )

    return render(request, "ponente/horario/horario.html", {
        "active": "horario",
        "horarios": horarios,
        "total_horarios": horarios.count(),
    })


@login_required
def mis_resultados(request):
    ponencias = (
        Ponencia.objects.select_related("evento", "evaluacion_proyecto")
        .filter(ponente=request.user)
        .order_by("-actualizado_en")
    )

    ponencia_id = request.GET.get("ponencia")
    if ponencia_id:
        ponencia_sel, redir = _get_ponencia_propietaria_or_redirect(request, ponencia_id, "ponente:resultados")
        if redir:
            return redir
    else:
        ponencia_sel = ponencias.first()

    resumen = _resumen_evaluacion_ponencia(ponencia_sel)

    return render(request, "ponente/resultados/resultados.html", {
        "active": "resultados",
        "ponencias": ponencias,
        "ponencia_sel": ponencia_sel,
        "promedio_general": resumen["promedio_general"],
        "total_evaluaciones": resumen["total_evaluaciones"],
        "evaluaciones_asignadas": resumen["evaluaciones_asignadas"],
        "avance_porcentaje": resumen["avance_porcentaje"],
        "estado_resultado": resumen["estado_resultado"],
        "comentarios": resumen["comentarios"][:10],
        "evaluadores_estado": resumen["evaluadores_estado"],
        "documentacion_porcentaje": ponencia_sel.porcentaje_documentacion() if ponencia_sel else 0,
        "estado_ponencia_label": ponencia_sel.get_estado_display() if ponencia_sel else "",
        "estado_programacion_label": ponencia_sel.get_estado_programacion_display() if ponencia_sel else "",
        "constancia_disponible": _constancia_disponible_para_ponencia(ponencia_sel, resumen),
    })


@login_required
def historial(request):
    items = (
        Ponencia.objects.select_related("evento", "evaluacion_proyecto")
        .filter(ponente=request.user)
        .order_by("-fecha_programada", "-hora_inicio", "-id")
    )

    for item in items:
        resumen = _resumen_evaluacion_ponencia(item)
        if item.estado_programacion == Ponencia.PROG_CANCELADO:
            item.historial_estado = "Cancelado"
            item.historial_badge = "bg-red-50 text-red-700 border-red-100"
        elif not item.fecha_programada:
            item.historial_estado = "Pendiente"
            item.historial_badge = "bg-slate-100 text-slate-700 border-slate-200"
        elif item.participacion_finalizada():
            item.historial_estado = "Participó"
            item.historial_badge = "bg-green-50 text-green-700 border-green-100"
        else:
            item.historial_estado = "Próximo"
            item.historial_badge = "bg-blue-50 text-blue-700 border-blue-100"

        item.constancia_disponible = _constancia_disponible_para_ponencia(item, resumen)

    return render(request, "ponente/historial/historial.html", {
        "active": "historial",
        "items": items,
        "total_items": items.count(),
    })


@login_required
def generar_constancia(request):
    q = (request.GET.get("q") or "").strip().lower()

    ponencias_qs = (
        Ponencia.objects.select_related("evento", "evaluacion_proyecto")
        .filter(ponente=request.user)
        .exclude(estado_programacion=Ponencia.PROG_CANCELADO)
        .order_by("-fecha_programada", "-id")
    )

    ponencias_disponibles = []
    for ponencia in ponencias_qs:
        resumen = _resumen_evaluacion_ponencia(ponencia)
        ponencia.evaluaciones_asignadas = resumen["evaluaciones_asignadas"]
        ponencia.evaluaciones_enviadas = resumen["total_evaluaciones"]
        ponencia.promedio_general = resumen["promedio_general"]
        ponencia.constancia_emitida = bool((ponencia.folio_constancia or "").strip())
        ponencia.constancia_disponible = _constancia_disponible_para_ponencia(ponencia, resumen)
        if not ponencia.constancia_disponible:
            continue
        ponencias_disponibles.append(ponencia)

    if q:
        ponencias_disponibles = [
            p for p in ponencias_disponibles
            if q in p.nombre_evento().lower()
            or q in (p.titulo or "").lower()
            or q in (p.tipo or "").lower()
        ]

    ponencia_id = request.GET.get("ponencia")
    ponencia_sel = None

    if ponencia_id:
        ponencia_sel, redir = _get_ponencia_propietaria_or_redirect(request, ponencia_id, "ponente:constancia")
        if redir:
            return redir
        resumen_sel = _resumen_evaluacion_ponencia(ponencia_sel)
        ponencia_sel.evaluaciones_asignadas = resumen_sel["evaluaciones_asignadas"]
        ponencia_sel.evaluaciones_enviadas = resumen_sel["total_evaluaciones"]
        ponencia_sel.promedio_general = resumen_sel["promedio_general"]
        ponencia_sel.constancia_emitida = bool((ponencia_sel.folio_constancia or "").strip())
        if not _constancia_disponible_para_ponencia(ponencia_sel, resumen_sel):
            messages.error(request, "Esta constancia aún no está disponible. Deben concluirse todas las evaluaciones asignadas.")
            return redirect("ponente:constancia")
    elif ponencias_disponibles:
        ponencia_sel = ponencias_disponibles[0]

    contexto_constancia = _build_constancia_state_ponencia(request.user, ponencia_sel)
    contexto_constancia.update({
        "active": "constancia",
        "ponencias_disponibles": ponencias_disponibles,
        "ponencia_sel": ponencia_sel,
        "fecha_emision": timezone.localdate(),
        "search_q": request.GET.get("q", ""),
    })
    return render(request, "ponente/constancia/constancia.html", contexto_constancia)


@login_required
def descargar_constancia_pdf(request, ponencia_id):
    ponencia, redir = _get_ponencia_propietaria_or_redirect(request, ponencia_id, "ponente:constancia")
    if redir:
        return redir

    resumen = _resumen_evaluacion_ponencia(ponencia)
    if not _constancia_disponible_para_ponencia(ponencia, resumen):
        messages.error(request, "La constancia no está habilitada para esta participación.")
        return redirect("ponente:constancia")

    if (ponencia.folio_constancia or "").strip():
        messages.error(request, "La constancia ya fue emitida y solo puede descargarse una vez.")
        return redirect(f"/ponente/constancia/?ponencia={ponencia.id}")

    ponencia.folio_constancia = _generar_folio_constancia(ponencia)
    ponencia.constancia_generada_en = timezone.now()
    ponencia.constancia_habilitada = True
    ponencia.save(update_fields=["folio_constancia", "constancia_generada_en", "constancia_habilitada"])

    template = get_template("ponente/constancia/constancia_pdf.html")
    contexto_pdf = _build_constancia_state_ponencia(request.user, ponencia)
    contexto_pdf.update({
        "usuario": request.user,
        "fecha_emision": timezone.localdate(),
    })
    html = template.render(contexto_pdf, request)

    response = HttpResponse(content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="constancia_ponente_{ponencia.id}.pdf"'

    pisa_status = pisa.CreatePDF(src=html, dest=response, encoding="utf-8")

    if pisa_status.err:
        ponencia.folio_constancia = ""
        ponencia.constancia_generada_en = None
        ponencia.constancia_habilitada = False
        ponencia.save(update_fields=["folio_constancia", "constancia_generada_en", "constancia_habilitada"])
        return HttpResponse("No fue posible generar la constancia PDF.", status=500)

    return response


@login_required
def configuracion(request):
    user = request.user
    perfil = _resolve_ponente_profile(user)

    if request.method == "POST":
        cuenta_form = PonenteCuentaForm(request.POST, user=user)
        perfil_form = PonentePerfilForm(request.POST, request.FILES, user=user, profile=perfil)

        if cuenta_form.is_valid() and perfil_form.is_valid():
            usuario_actualizado = cuenta_form.save()
            perfil_form.save()

            if cuenta_form.password_changed:
                update_session_auth_hash(request, usuario_actualizado)

            registrar_auditoria(
                request=request,
                accion="PONENCIAS | CONFIGURACION | Actualización de cuenta/perfil",
                modulo="PONENCIAS",
                accion_tipo="CONFIGURACION",
                entidad="PerfilPonente",
                objeto_id=request.user.pk,
                resultado="EXITOSO",
            )
            messages.success(request, "La configuración del ponente fue actualizada correctamente.")
            return redirect("ponente:configuracion")

        messages.error(request, "No fue posible actualizar la configuración. Verifica los datos capturados.")
    else:
        cuenta_form = PonenteCuentaForm(user=user)
        perfil_form = PonentePerfilForm(user=user, profile=perfil)

    return render(request, "ponente/configuracion/configuracion.html", {
        "active": "configuracion",
        "cuenta_form": cuenta_form,
        "perfil_form": perfil_form,
        "perfil": perfil,
    })