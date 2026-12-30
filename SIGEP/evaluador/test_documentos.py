"""El evaluador consulta los documentos de sus trabajos asignados, y solo de esos."""
import shutil
import tempfile
from datetime import date, time

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse

from administrador.models import Evento
from evaluador.models import EvaluacionAsignacion, EvaluacionProyecto
from participante.models import ProyectoParticipante
from ponente.models import Ponencia

MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA)
class DocumentosEvaluadorTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def usuario(self, alias, rol):
        return get_user_model().objects.create_user(username=alias, email=f"{alias}@sigep.test", password="x", rol=rol)

    def setUp(self):
        self.evento = Evento.objects.create(
            titulo="E", descripcion="d", fecha=date.today(), lugar="L", estado="PUBLICADO"
        )
        self.juez = self.usuario("juez", "EVAL")
        self.proyecto = ProyectoParticipante(
            evento=self.evento, participante=self.usuario("ana", "PART"), nombre_participante="Ana",
            correo="ana@sigep.test", nombre_proyecto="Riego", categoria="TECNOLOGIA", resumen="r",
            evaluacion_proyecto=self.asignar("Riego"),
        )
        self.proyecto.presentacion.save("p.pptx", ContentFile(b"PK"), save=False)
        self.proyecto.informe.save("i.pdf", ContentFile(b"%PDF-1.4"))
        self.ponencia = Ponencia(
            evento=self.evento, ponente=self.usuario("pia", "PON"), titulo="Charla",
            evaluacion_proyecto=self.asignar("Charla"),
        )
        self.ponencia.diapositivas_presentacion.save("d.pdf", ContentFile(b"%PDF-1.4"), save=False)
        self.ponencia.cv_documento.save("cv.pdf", ContentFile(b"%PDF-1.4"))
        self.client.force_login(self.juez)

    def asignar(self, titulo):
        proyecto = EvaluacionProyecto.objects.create(evento=self.evento, titulo=titulo, inicio=time(8), fin=time(9))
        EvaluacionAsignacion.objects.create(proyecto=proyecto, evaluador=self.juez)
        return proyecto

    def test_ve_y_abre_los_documentos_en_la_seccion_y_en_el_formulario(self):
        seccion = self.client.get(reverse("evaluador:documentos"))
        formulario = self.client.get(reverse("evaluador:formulario", args=[self.proyecto.evaluacion_proyecto_id]))
        for archivo in (self.proyecto.presentacion, self.proyecto.informe):
            self.assertContains(seccion, archivo.url)
            self.assertContains(formulario, archivo.url)
            self.assertEqual(self.client.get(archivo.url).status_code, 200)
        self.assertContains(seccion, self.ponencia.diapositivas_presentacion.url)
        self.assertNotContains(formulario, self.ponencia.diapositivas_presentacion.url)

    def test_no_ve_el_cv(self):
        self.assertNotContains(self.client.get(reverse("evaluador:documentos")), self.ponencia.cv_documento.url)
        self.assertEqual(self.client.get(self.ponencia.cv_documento.url).status_code, 404)

    def test_otro_evaluador_no_ve_nada(self):
        self.client.force_login(self.usuario("otro", "EVAL"))
        self.assertContains(self.client.get(reverse("evaluador:documentos")), "Sin proyectos asignados")
        self.assertEqual(self.client.get(self.proyecto.informe.url).status_code, 404)

    def test_sin_permiso_no_entra_ni_abre_archivos(self):
        Group.objects.get(name="SIGEP_ROLE_EVAL").permissions.clear()
        self.assertEqual(self.client.get(reverse("evaluador:documentos")).status_code, 403)
        self.assertEqual(self.client.get(self.proyecto.informe.url).status_code, 404)

    def test_configuracion_ya_no_ofrece_opciones_sin_efecto(self):
        self.client.force_login(self.usuario("admin", "ADMIN"))
        url = reverse("administrador:configuracion")
        self.client.post(url, {
            "sistema_nombre": "SIGEP", "seguridad_max_intentos_login": "7",
            "seguridad_bloqueo_minutos": "15", "seguridad_requiere_2fa": "on",
        })
        pagina = self.client.get(url)
        self.assertContains(pagina, 'value="7"')
        self.assertNotContains(pagina, "2fa")
        self.assertNotContains(pagina, "antenimiento")
