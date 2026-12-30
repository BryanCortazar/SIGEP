"""Pruebas de los flujos principales: cuentas, invitaciones, evaluación y constancias."""
import re
from datetime import date, time
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.core import mail
from django.test import TestCase
from django.urls import reverse

from administrador.models import Evento
from coordinador import models as coor
from evaluador import models as ev
from evaluador.views import _rubrica_para_proyecto
from participante.models import ProyectoParticipante
from ponente.models import Ponencia

User = get_user_model()
CLAVE = "Zanahoria-Lunar-58"
NUEVA = "Montaña-Verde-731"


def crear_usuario(alias, rol="PART", **extra):
    extra.setdefault("nombres", alias.title())
    return User.objects.create_user(
        username=alias, email=f"{alias}@sigep.test", password=CLAVE, rol=rol, **extra
    )


class NombresTests(TestCase):
    def test_cuenta_antigua_no_pierde_su_nombre(self):
        u = crear_usuario("ana")
        User.objects.filter(pk=u.pk).update(nombres="", first_name="Ana", last_name="Ruiz")
        u = User.objects.get(pk=u.pk)
        u.save()
        u.refresh_from_db()
        self.assertEqual(u.get_full_name(), "Ana Ruiz")

    def test_configuracion_guarda_el_nombre_en_cada_modulo(self):
        for rol, modulo in (("PART", "participante"), ("PON", "ponente"), ("EVAL", "evaluador"), ("COOR", "coordinador")):
            with self.subTest(modulo=modulo):
                u = crear_usuario(modulo, rol, apellido_paterno="Viejo")
                self.client.force_login(u)
                self.client.post(reverse(f"{modulo}:configuracion"), {
                    "nombres": "Nuevo", "apellidos": "De la Cruz", "correo": u.email,
                })
                u.refresh_from_db()
                self.assertEqual(u.get_full_name(), "Nuevo De la Cruz")
                self.assertEqual((u.first_name, u.last_name), ("Nuevo", "De la Cruz"))

    def test_superusuario_nuevo_es_administrador(self):
        self.assertEqual(User.objects.create_superuser("root", "root@sigep.test", CLAVE).rol, "ADMIN")


class CuentasTests(TestCase):
    def enlace(self):
        return re.search(r"/set-password/\S+", mail.outbox[-1].body).group()

    def test_recuperacion_completa_y_de_un_solo_uso(self):
        u = crear_usuario("ana")
        self.client.post(reverse("principal:recuperar"), {"email": u.email})
        enlace = self.enlace()
        datos = {"new_password1": NUEVA, "new_password2": NUEVA}
        self.client.post(enlace, datos)
        u.refresh_from_db()
        self.assertTrue(u.check_password(NUEVA))
        self.client.post(enlace, {"new_password1": CLAVE, "new_password2": CLAVE})
        u.refresh_from_db()
        self.assertTrue(u.check_password(NUEVA))

    def test_recuperacion_limita_correos_e_ignora_desconocidos(self):
        u = crear_usuario("ana")
        for _ in range(6):
            self.client.post(reverse("principal:recuperar"), {"email": u.email})
        self.client.post(reverse("principal:recuperar"), {"email": "nadie@sigep.test"})
        self.assertEqual(len(mail.outbox), 3)

    def crear_desde_panel(self):
        self.client.force_login(crear_usuario("admin", "ADMIN"))
        return self.client.post(reverse("administrador:crear_usuario"), {
            "nombre": "Luis Mora", "email": "luis@sigep.test", "rol": "EVAL",
        })

    def test_admin_invita_por_correo(self):
        self.crear_desde_panel()
        self.assertEqual(User.objects.get(email="luis@sigep.test").get_full_name(), "Luis Mora")
        self.assertIn("/set-password/", mail.outbox[0].body)

    def test_admin_recibe_el_enlace_si_falla_el_correo(self):
        with mock.patch("principal.correo.EmailMessage.send", side_effect=OSError), self.assertLogs("principal.correo"):
            respuesta = self.crear_desde_panel()
        self.assertIn("/set-password/", " ".join(str(m) for m in get_messages(respuesta.wsgi_request)))

    def test_login_regresa_a_la_pagina_solicitada_pero_no_a_otro_sitio(self):
        crear_usuario("ana")
        url = reverse("principal:login")
        programa = reverse("participante:programa")
        r = self.client.post(url, {"username": "ana", "password": CLAVE, "next": programa})
        self.assertEqual(r.url, programa)
        r = self.client.post(url, {"username": "ana", "password": CLAVE, "next": "//malicioso.example"})
        self.assertEqual(r.url, reverse("participante:panel_participante"))


class EventoTests(TestCase):
    def setUp(self):
        self.coor = crear_usuario("coor", "COOR")
        self.juez = crear_usuario("juez", "EVAL")
        self.ana = crear_usuario("ana")
        self.evento = Evento.objects.create(
            titulo="Congreso", descripcion="d", fecha=date.today(), lugar="L",
            estado="PUBLICADO", creado_por=self.coor,
        )

    def como_coordinador(self):
        self.client.force_login(self.coor)
        sesion = self.client.session
        sesion["evento_id"] = self.evento.id
        sesion.save()

    def evaluado(self, titulo):
        proyecto = ev.EvaluacionProyecto.objects.create(
            evento=self.evento, titulo=titulo, inicio=time(8), fin=time(9)
        )
        asignacion = ev.EvaluacionAsignacion.objects.create(proyecto=proyecto, evaluador=self.juez)
        ev.EvaluacionEntrega.objects.create(asignacion=asignacion, estado="ENVIADA", calificacion=9)
        return proyecto

    def proyecto(self, usuario=None, **extra):
        usuario = usuario or self.ana
        extra.setdefault("nombre_proyecto", "Riego solar")
        return ProyectoParticipante.objects.create(
            evento=self.evento, participante=usuario, nombre_participante=usuario.nombres,
            correo=usuario.email, telefono="5512345678", institucion_empresa="UAM",
            categoria="TECNOLOGIA", resumen="r", **extra,
        )

    def test_coordinador_inscribe_evaluador_con_su_modulo_y_vincula_existentes(self):
        self.como_coordinador()
        url = reverse("coordinador:inscripcion_guardar")
        base = {"nombres": "Eva", "apellidos": "Luna", "activo": "on"}
        self.client.post(url, {**base, "correo": "eva@sigep.test", "rol": "EVALUADOR", "password": CLAVE})
        eva = User.objects.get(email="eva@sigep.test")
        self.assertEqual((eva.rol, eva.get_full_name()), ("EVAL", "Eva Luna"))
        self.client.post(url, {**base, "correo": self.ana.email, "rol": "PARTICIPANTE"})
        self.assertTrue(coor.Inscripcion.objects.filter(usuario=self.ana, evento=self.evento).exists())
        self.ana.refresh_from_db()
        self.assertEqual(self.ana.nombres, "Ana")

    def test_renombrar_proyecto_actualiza_el_registro_del_coordinador(self):
        proyecto = self.proyecto()
        coor.EvaluacionProyecto.objects.create(
            evento=self.evento, titulo="Riego solar", ponente="Ana", inicio=time(8), fin=time(9)
        )
        self.client.force_login(self.ana)
        self.client.post(reverse("participante:elegir_evento"), {
            "action": "editar", "proyecto_id": proyecto.pk, "nombre_participante": "Ana",
            "correo": self.ana.email, "telefono": "5512345678", "institucion_empresa": "UAM",
            "nombre_proyecto": "Riego eólico", "categoria": "TECNOLOGIA",
            "numero_integrantes": "1", "resumen": "r",
        })
        self.assertEqual(list(coor.EvaluacionProyecto.objects.values_list("titulo", flat=True)), ["Riego eólico"])

    def test_evaluador_ve_cambios_de_rubrica_hasta_que_responde(self):
        local = ev.EvaluacionProyecto.objects.create(evento=self.evento, titulo="P", inicio=time(8), fin=time(9))
        remoto = coor.EvaluacionProyecto.objects.create(evento=self.evento, titulo="P", inicio=time(8), fin=time(9))
        rubrica = coor.Rubrica.objects.create(evento=self.evento, proyecto=remoto, titulo="R", estado="ACTIVA")
        criterio = coor.RubricaCriterio.objects.create(rubrica=rubrica, titulo="Uno", puntaje_max=5, orden=1)
        titulos = lambda: [c.titulo for c in _rubrica_para_proyecto(local)[0].criterios.all()]
        self.assertEqual(titulos(), ["Uno"])
        coor.RubricaCriterio.objects.filter(pk=criterio.pk).update(titulo="Dos")
        self.assertEqual(titulos(), ["Dos"])
        asignacion = ev.EvaluacionAsignacion.objects.create(proyecto=local, evaluador=self.juez)
        entrega = ev.EvaluacionEntrega.objects.create(asignacion=asignacion)
        ev.EvaluacionRespuestaCriterio.objects.create(
            entrega=entrega, criterio=ev.RubricaCriterio.objects.get(), valor=4
        )
        coor.RubricaCriterio.objects.filter(pk=criterio.pk).update(titulo="Tres")
        self.assertEqual(titulos(), ["Dos"])
        self.assertEqual(ev.EvaluacionRespuestaCriterio.objects.count(), 1)

    def test_constancias_pdf(self):
        self.proyecto(evaluacion_proyecto=self.evaluado("Riego solar"))
        self.client.force_login(self.ana)
        r = self.client.get(reverse("participante:descargar_constancia_pdf"))
        self.assertTrue(r.content.startswith(b"%PDF"))

        pon = crear_usuario("pon", "PON")
        ponencia = Ponencia.objects.create(
            evento=self.evento, ponente=pon, titulo="Charla", evaluacion_proyecto=self.evaluado("Charla")
        )
        self.client.force_login(pon)
        r = self.client.get(reverse("ponente:descargar_constancia_pdf", args=[ponencia.pk]))
        self.assertTrue(r.content.startswith(b"%PDF"))

    def test_ranking_no_multiplica_consultas(self):
        def medir():
            with self.assertNumQueries(7):
                return self.client.get(reverse("home:ranking_data")).json()["ranking"]

        self.proyecto(evaluacion_proyecto=self.evaluado("A"), nombre_proyecto="A")
        self.assertEqual(medir()[0]["responsable"], "Ana")
        for i in range(4):
            self.proyecto(crear_usuario(f"u{i}"), evaluacion_proyecto=self.evaluado(f"T{i}"), nombre_proyecto=f"T{i}")
        self.assertEqual(len(medir()), 5)


class PaginasTests(TestCase):
    """Todas las pantallas sin parámetros deben abrir sin errores."""

    def test_pantallas_por_rol(self):
        from django.urls import NoReverseMatch, get_resolver

        for rol, modulo in (("ADMIN", "administrador"), ("COOR", "coordinador"), ("EVAL", "evaluador"),
                            ("PON", "ponente"), ("PART", "participante")):
            usuario = crear_usuario(modulo, rol)
            self.client.force_login(usuario)
            if rol == "COOR":
                evento = Evento.objects.create(titulo="E", descripcion="d", fecha=date.today(),
                                               lugar="L", estado="PUBLICADO", creado_por=usuario)
                sesion = self.client.session
                sesion["evento_id"] = evento.id
                sesion.save()
            nombres = get_resolver().namespace_dict[modulo][1].reverse_dict.keys()
            for nombre in {n for n in nombres if isinstance(n, str)}:
                try:
                    url = reverse(f"{modulo}:{nombre}")
                except NoReverseMatch:
                    continue
                with self.subTest(url=url):
                    self.assertIn(self.client.get(url).status_code, (200, 302, 405))
