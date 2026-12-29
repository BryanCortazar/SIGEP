"""Pruebas de regresión de seguridad: archivos privados, pase QR y registro de proyectos."""
import shutil
import tempfile
from datetime import date

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from administrador.models import Evento
from coordinador.models import EvaluacionProyecto as RegistroCoordinador
from participante.models import PaseAccesoParticipante, PerfilParticipante, ProyectoParticipante

User = get_user_model()
CLAVE = "Zanahoria-Lunar-58"
PDF = b"%PDF-1.4\n%%EOF"
MEDIA = tempfile.mkdtemp(prefix="sigep_pruebas_")


def tearDownModule():
    shutil.rmtree(MEDIA, ignore_errors=True)


def crear_usuario(alias, rol="PART", **extra):
    return User.objects.create_user(
        username=alias, email=f"{alias}@sigep.test", password=CLAVE,
        nombres=alias.title(), rol=rol, **extra,
    )


@override_settings(MEDIA_ROOT=MEDIA)
class ParticipanteBase(TestCase):
    def setUp(self):
        self.coor = crear_usuario("coor", "COOR")
        self.ana = crear_usuario("ana")
        self.beto = crear_usuario("beto")
        self.evento = Evento.objects.create(
            titulo="Congreso", descripcion="d", fecha=date.today(), lugar="L",
            estado="PUBLICADO", creado_por=self.coor,
        )
        self.proyecto = ProyectoParticipante.objects.create(
            evento=self.evento, participante=self.ana, nombre_participante="Ana",
            correo="ana.privado@sigep.test", telefono="5512345678",
            institucion_empresa="UAM", nombre_proyecto="Riego solar",
            categoria="TECNOLOGIA", resumen="r",
            informe=SimpleUploadedFile("informe.pdf", PDF),
        )


class ArchivosPrivadosTests(ParticipanteBase):
    def codigo(self, usuario=None):
        self.client.logout()
        if usuario:
            self.client.force_login(usuario)
        return self.client.get(self.proyecto.informe.url).status_code

    def test_solo_acceden_los_autorizados(self):
        self.assertEqual(self.codigo(self.ana), 200)
        self.assertEqual(self.codigo(crear_usuario("admin", "ADMIN")), 200)
        self.assertEqual(self.codigo(self.coor), 200)
        self.assertEqual(self.codigo(), 302)
        self.assertEqual(self.codigo(self.beto), 404)
        self.assertEqual(self.codigo(crear_usuario("otrocoor", "COOR")), 404)
        self.assertEqual(self.codigo(crear_usuario("juez", "EVAL")), 404)

    def test_no_sirve_archivos_fuera_de_los_registros(self):
        self.client.force_login(self.ana)
        for ruta in ("../db.sqlite3", "no/existe.pdf", "..%2fdb.sqlite3"):
            self.assertEqual(self.client.get(f"/media/{ruta}").status_code, 404)


class SubidaTests(ParticipanteBase):
    def subir_cv(self, archivo):
        self.client.force_login(self.ana)
        self.client.post(reverse("participante:configuracion"), {
            "nombres": "Ana", "apellidos": "Ruiz", "correo": "ana@sigep.test", "cv": archivo,
        })
        return PerfilParticipante.objects.get(usuario=self.ana).cv

    def test_acepta_pdf_real(self):
        self.assertTrue(self.subir_cv(SimpleUploadedFile("cv.pdf", PDF)))

    def test_rechaza_html_disfrazado_de_pdf(self):
        self.assertFalse(self.subir_cv(SimpleUploadedFile("cv.pdf", b"<script>alert(1)</script>")))


class PaseQRTests(ParticipanteBase):
    def test_el_publico_no_ve_datos_de_contacto(self):
        pase = PaseAccesoParticipante.objects.create(proyecto=self.proyecto)
        html = self.client.get(pase.url_validacion()).content.decode()
        self.assertIn("Pase válido", html)
        self.assertNotIn("ana.privado@sigep.test", html)
        self.assertNotIn("5512345678", html)

    def test_el_coordinador_del_evento_si_los_ve(self):
        pase = PaseAccesoParticipante.objects.create(proyecto=self.proyecto)
        self.client.force_login(self.coor)
        self.assertContains(self.client.get(pase.url_validacion()), "5512345678")


class SuplantacionDeProyectoTests(ParticipanteBase):
    def test_no_se_puede_apropiar_del_registro_de_otro_con_el_mismo_titulo(self):
        registro = RegistroCoordinador.objects.create(
            evento=self.evento, titulo="Riego solar", ponente="Ana", inicio="08:00", fin="09:00"
        )
        self.client.force_login(self.beto)
        self.client.post(reverse("participante:elegir_evento"), {
            "action": "registrar", "evento_id": self.evento.pk, "nombre_participante": "Beto",
            "correo": "beto@sigep.test", "telefono": "5511111111", "institucion_empresa": "X",
            "nombre_proyecto": "RIEGO SOLAR", "categoria": "TECNOLOGIA",
            "numero_integrantes": "1", "resumen": "r",
        })
        registro.refresh_from_db()
        self.assertEqual(registro.ponente, "Ana")
        self.assertFalse(ProyectoParticipante.objects.filter(participante=self.beto).exists())
