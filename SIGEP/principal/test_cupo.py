"""El cupo que define quien da de alta el evento se respeta en todas las vías de inscripción."""
from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from administrador.models import Evento
from coordinador.models import Inscripcion
from participante.models import ProyectoParticipante
from ponente.models import Ponencia

CLAVE = "Zanahoria-Lunar-58"


class CupoTests(TestCase):
    def usuario(self, alias, rol="PART"):
        return get_user_model().objects.create_user(
            username=alias, email=f"{alias}@sigep.test", password=CLAVE, rol=rol, nombres=alias.title()
        )

    def setUp(self):
        self.coor = self.usuario("coor", "COOR")
        self.evento = Evento.objects.create(
            titulo="Congreso", descripcion="d", fecha=date.today(), lugar="L",
            estado="PUBLICADO", creado_por=self.coor, cupo=2,
        )
        # El coordinador y los evaluadores no ocupan lugar.
        self.inscribir(self.coor, "COORDINADOR")
        self.inscribir(self.usuario("juez", "EVAL"), "EVALUADOR")

    def inscribir(self, usuario, rol="PARTICIPANTE"):
        return Inscripcion.objects.create(evento=self.evento, usuario=usuario, rol=rol)

    def registrar_proyecto(self, usuario):
        self.client.force_login(usuario)
        return self.client.post(reverse("participante:elegir_evento"), {
            "action": "registrar", "evento_id": self.evento.pk, "nombre_participante": usuario.nombres,
            "correo": usuario.email, "telefono": "5512345678", "institucion_empresa": "UAM",
            "nombre_proyecto": f"Proyecto {usuario.nombres}", "categoria": "TECNOLOGIA",
            "numero_integrantes": "1", "resumen": "r",
        }, follow=True)

    def registrar_ponencia(self, usuario):
        self.client.force_login(usuario)
        return self.client.post(reverse("ponente:inscripcion") + f"?evento={self.evento.pk}", {
            "action": "registrar", "titulo": f"Ponencia {usuario.nombres}", "tipo": "CONFERENCIA",
            "area_tematica": "Tecnología", "resumen": "Un resumen suficientemente largo para la ponencia.",
            "autores": usuario.nombres,
        }, follow=True)

    def como_coordinador(self):
        self.client.force_login(self.coor)
        sesion = self.client.session
        sesion["evento_id"] = self.evento.pk
        sesion.save()

    def guardar_evento(self, cupo):
        self.como_coordinador()
        self.client.post(reverse("coordinador:evento_guardar"), {
            "evento_id": self.evento.pk, "titulo": "Congreso", "descripcion": "d",
            "fecha": self.evento.fecha.isoformat(), "lugar": "L", "cupo": cupo, "estado": "PUBLICADO",
        })
        self.evento.refresh_from_db()
        return self.evento.cupo

    def test_participantes_y_ponentes_comparten_el_cupo(self):
        self.registrar_proyecto(self.usuario("ana"))
        self.registrar_ponencia(self.usuario("pia", "PON"))
        self.assertEqual(self.evento.lugares_ocupados, 2)

        self.assertContains(self.registrar_proyecto(self.usuario("beto")), "ya no tiene lugares")
        self.assertContains(self.registrar_ponencia(self.usuario("paco", "PON")), "ya no tiene lugares")
        self.assertEqual((ProyectoParticipante.objects.count(), Ponencia.objects.count()), (1, 1))
        self.assertEqual(self.evento.lugares_ocupados, 2)

    def test_quien_ya_tiene_lugar_puede_registrar_aunque_este_lleno(self):
        ana = self.usuario("ana")
        self.inscribir(ana)
        self.inscribir(self.usuario("beto"))
        self.registrar_proyecto(ana)
        self.assertEqual(ProyectoParticipante.objects.count(), 1)

    def test_liberar_un_lugar_permite_otra_inscripcion(self):
        self.inscribir(self.usuario("ana"))
        self.inscribir(self.usuario("beto")).delete()
        self.registrar_proyecto(self.usuario("caro"))
        self.assertEqual(ProyectoParticipante.objects.count(), 1)

    def test_cero_es_sin_limite(self):
        Evento.objects.update(cupo=0)
        for alias in ("ana", "beto", "caro"):
            self.registrar_proyecto(self.usuario(alias))
        self.assertEqual(ProyectoParticipante.objects.count(), 3)

    def test_el_coordinador_tampoco_rebasa_el_cupo(self):
        self.inscribir(self.usuario("ana"))
        self.inscribir(self.usuario("beto"))
        self.como_coordinador()
        url = reverse("coordinador:inscripcion_guardar")
        datos = {"nombres": "Caro", "apellidos": "Luna", "activo": "on", "password": CLAVE}
        self.client.post(url, {**datos, "correo": "caro@sigep.test", "rol": "PARTICIPANTE"})
        self.assertFalse(get_user_model().objects.filter(email="caro@sigep.test").exists())
        # Un evaluador no ocupa lugar, pero no puede convertirse en participante si está lleno.
        self.client.post(url, {**datos, "correo": "caro@sigep.test", "rol": "EVALUADOR"})
        caro = Inscripcion.objects.get(usuario__email="caro@sigep.test")
        self.client.post(url, {**datos, "user_id": caro.usuario_id, "correo": "caro@sigep.test", "rol": "PARTICIPANTE"})
        caro.refresh_from_db()
        self.assertEqual(caro.rol, "EVALUADOR")

    def test_el_cupo_se_amplia_pero_no_baja_de_los_inscritos(self):
        self.inscribir(self.usuario("ana"))
        self.inscribir(self.usuario("beto"))
        self.assertEqual(self.guardar_evento(1), 2)
        self.assertEqual(self.guardar_evento(30), 30)
        self.assertEqual(self.guardar_evento(0), 0)
