"""Pruebas de regresión de seguridad del módulo coordinador."""
import io
from datetime import date, time

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from administrador.models import Evento
from coordinador.models import EvaluacionProyecto, Inscripcion, Reporte, RubricaAdjunto

User = get_user_model()
CLAVE = "Zanahoria-Lunar-58"


def crear_usuario(alias, rol="PART", **extra):
    return User.objects.create_user(
        username=alias, email=f"{alias}@sigep.test", password=CLAVE,
        nombres=alias.title(), rol=rol, **extra,
    )


class CoordinadorBase(TestCase):
    def setUp(self):
        self.coor = crear_usuario("coor", "COOR")
        self.evento = Evento.objects.create(
            titulo="Congreso", descripcion="d", fecha=date.today(), lugar="L",
            estado="PUBLICADO", creado_por=self.coor,
        )
        self.client.force_login(self.coor)
        sesion = self.client.session
        sesion["evento_id"] = self.evento.id
        sesion.save()


class ControlDeAccesoTests(CoordinadorBase):
    def guardar(self, **datos):
        base = {"nombres": "X", "apellidos": "Y", "rol": "PARTICIPANTE", "activo": "on"}
        base.update(datos)
        return self.client.post(reverse("coordinador:inscripcion_guardar"), base)

    def test_no_puede_tomar_la_cuenta_de_un_administrador(self):
        admin = crear_usuario("admin", "ADMIN")
        self.guardar(user_id=admin.pk, correo="atacante@sigep.test", password="Robada-Clave-991")
        admin.refresh_from_db()
        self.assertEqual(admin.email, "admin@sigep.test")
        self.assertTrue(admin.check_password(CLAVE))

    def test_no_cambia_credenciales_de_un_inscrito(self):
        evaluador = crear_usuario("juez", "EVAL")
        Inscripcion.objects.create(evento=self.evento, usuario=evaluador, rol="EVALUADOR")
        self.guardar(user_id=evaluador.pk, correo="atacante@sigep.test",
                     password="Robada-Clave-991", rol="EVALUADOR")
        evaluador.refresh_from_db()
        self.assertEqual(evaluador.email, "juez@sigep.test")
        self.assertTrue(evaluador.check_password(CLAVE))

    def test_no_crea_inscripciones_con_privilegios(self):
        self.guardar(correo="nuevo@sigep.test", password="Robada-Clave-991", rol="COORDINADOR")
        self.assertFalse(Inscripcion.objects.filter(rol="COORDINADOR").exists())

    def test_quitar_inscripcion_no_desactiva_la_cuenta(self):
        persona = crear_usuario("persona")
        Inscripcion.objects.create(evento=self.evento, usuario=persona, rol="PARTICIPANTE")
        self.client.post(reverse("coordinador:inscripcion_eliminar", args=[persona.pk]))
        persona.refresh_from_db()
        self.assertTrue(persona.is_active)
        self.assertFalse(Inscripcion.objects.filter(usuario=persona).exists())

    def test_redireccion_abierta(self):
        respuesta = self.client.post(reverse("coordinador:evento_seleccionar"), {
            "evento_id": self.evento.pk, "next": "https://malicioso.example/",
        })
        self.assertEqual(respuesta.url, reverse("coordinador:dashboard"))


class ExportacionTests(CoordinadorBase):
    def setUp(self):
        super().setUp()
        mala = crear_usuario("mala")
        mala.nombres = "=HYPERLINK(1)"
        mala.save()
        Inscripcion.objects.create(evento=self.evento, usuario=mala, rol="PARTICIPANTE")

    def test_csv_neutraliza_formulas(self):
        cuerpo = self.client.get(reverse("coordinador:inscripciones_exportar_csv")).content.decode()
        self.assertIn("'=HYPERLINK", cuerpo)

    def test_xlsx_neutraliza_formulas(self):
        from openpyxl import load_workbook
        from coordinador.views import _xlsx_from_rows

        libro = load_workbook(io.BytesIO(_xlsx_from_rows("H", ["a"], [["=1+1"], [3]])))
        self.assertEqual(libro.active["A2"].data_type, "s")
        self.assertEqual(libro.active["A3"].value, 3)


class AdjuntosTests(CoordinadorBase):
    def test_rubrica_rechaza_html(self):
        proyecto = EvaluacionProyecto.objects.create(
            evento=self.evento, titulo="P", inicio=time(8), fin=time(9)
        )
        self.client.post(reverse("coordinador:rubrica_guardar"), {
            "titulo": "R", "estado": "ACTIVA", "target_type": "PROYECTO", "proyecto": proyecto.pk,
            "criterio_titulo": "c", "criterio_desc": "d", "criterio_puntos": "5",
            "archivos": SimpleUploadedFile("x.html", b"<script>alert(1)</script>", "text/html"),
        })
        self.assertFalse(RubricaAdjunto.objects.exists())
        self.assertFalse(Reporte.objects.exists())
