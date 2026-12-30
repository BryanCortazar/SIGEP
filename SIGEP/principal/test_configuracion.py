"""Los parámetros de Administrador > Configuración tienen efecto en todo el sistema."""
import re
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from administrador.models import AuditoriaLog, ConfiguracionSistema
from principal.models import SolicitudRecuperacionCuenta

CLAVE = "Zanahoria-Lunar-58"
BASE = {
    "sistema_nombre": "Congreso UAM", "sistema_correo_soporte": "ayuda@sigep.test",
    "sistema_telefono_soporte": "55 1234-5678 ext. 10", "seguridad_max_intentos_login": "2",
    "seguridad_bloqueo_minutos": "15", "notif_email_habilitado": "on",
    "notif_email_remitente": "avisos@sigep.test", "notif_email_asunto_base": "Avisos",
}


@override_settings(DEFAULT_FROM_EMAIL="servidor@sigep.test")
class ConfiguracionTests(TestCase):
    def setUp(self):
        crear = get_user_model().objects.create_user
        self.admin = crear(username="admin", email="admin@sigep.test", password=CLAVE, rol="ADMIN", nombres="Admin")
        self.ana = crear(username="ana", email="ana@sigep.test", password=CLAVE, rol="PART", nombres="Ana")

    def guardar(self, **cambios):
        """Guarda como administrador. Un valor None simula una casilla desmarcada."""
        datos = {k: v for k, v in {**BASE, **cambios}.items() if v is not None}
        self.client.force_login(self.admin)
        respuesta = self.client.post(reverse("administrador:configuracion"), datos)
        self.pagina = respuesta if respuesta.status_code == 200 else self.client.get(respuesta.url)
        self.client.logout()
        return respuesta

    def recuperar(self, correo="ana@sigep.test"):
        return self.client.post(reverse("principal:recuperar"), {"email": correo})

    def accion_enlace(self):
        self.client.force_login(self.admin)
        return self.client.post(
            reverse("administrador:usuarios"), {"accion": "enlace", "user_id": self.ana.pk}, follow=True
        )

    def test_nombre_y_soporte_se_ven_en_las_paginas(self):
        self.guardar(sistema_nombre="Foro <b>&")
        for vista in ("login", "registrar", "recuperar"):
            pagina = self.client.get(reverse(f"principal:{vista}"))
            self.assertContains(pagina, "Foro &lt;b&gt;&amp;")
            self.assertNotContains(pagina, "Foro <b>")
            self.assertNotContains(pagina, "SIGEP")
            self.assertContains(pagina, "mailto:ayuda@sigep.test")
            self.assertContains(pagina, 'href="tel:5512345678"')
        self.client.force_login(self.ana)
        self.assertContains(self.client.get(reverse("participante:panel")), "Foro &lt;b&gt;&amp;")

    def test_sin_datos_de_soporte_no_se_muestra_nada(self):
        self.guardar(sistema_correo_soporte="", sistema_telefono_soporte="")
        for vista in ("login", "registrar", "recuperar"):
            self.assertNotContains(self.client.get(reverse(f"principal:{vista}")), "oporte")
        self.recuperar()
        self.assertNotIn("soporte", mail.outbox[0].body)
        self.assertEqual(mail.outbox[0].reply_to, [])

    def test_solo_telefono_enlaza_al_telefono(self):
        self.guardar(sistema_correo_soporte="")
        self.assertNotContains(self.client.get(reverse("principal:login")), "mailto:")

    def test_el_correo_usa_remitente_asunto_nombre_y_soporte(self):
        self.guardar()
        self.recuperar()
        correo = mail.outbox[0]
        self.assertEqual(correo.from_email, "Congreso UAM <avisos@sigep.test>")
        self.assertEqual(correo.subject, "Avisos | Recupera tu cuenta")
        self.assertEqual(correo.reply_to, ["ayuda@sigep.test"])
        self.assertIn("ayuda@sigep.test · 55 1234-5678 ext. 10", correo.body)
        self.assertIn("— Congreso UAM", correo.body)

    def test_vacios_usan_el_servidor_y_el_nombre(self):
        self.guardar(notif_email_remitente="", notif_email_asunto_base="")
        with override_settings(DEFAULT_FROM_EMAIL="Escuela <otro@sigep.test>"):
            self.recuperar()
        self.assertEqual(mail.outbox[0].from_email, "Escuela <otro@sigep.test>")
        self.assertEqual(mail.outbox[0].subject, "Congreso UAM | Recupera tu cuenta")

    def test_correo_deshabilitado_no_envia_ni_promete(self):
        self.guardar(notif_email_habilitado=None)
        self.assertNotContains(self.client.get(reverse("principal:recuperar")), 'name="email"')
        textos = []
        for correo in ("ana@sigep.test", "nadie@sigep.test"):
            respuesta = self.recuperar(correo)
            self.assertContains(respuesta, "no está disponible")
            self.assertNotContains(respuesta, "recibirás instrucciones")
            textos.append([str(m) for m in respuesta.context["messages"]])
        self.assertEqual(textos[0], textos[1])
        self.assertFalse(SolicitudRecuperacionCuenta.objects.exists())
        self.assertEqual(mail.outbox, [])

    def test_con_correo_deshabilitado_el_admin_entrega_un_enlace_que_funciona(self):
        self.guardar(notif_email_habilitado=None)
        pagina = self.accion_enlace()
        self.assertContains(pagina, "deshabilitado en Configuración")
        enlace = re.search(r"http://testserver(/set-password/[^\s<]+)", pagina.content.decode())[1]
        self.client.logout()
        nueva = "Montaña-Verde-731"
        self.client.post(enlace, {"new_password1": nueva, "new_password2": nueva})
        self.ana.refresh_from_db()
        self.assertTrue(self.ana.check_password(nueva))

    def test_enlace_por_correo_y_cuenta_inactiva(self):
        pagina = self.accion_enlace()
        self.assertEqual(mail.outbox[0].to, ["ana@sigep.test"])
        self.assertNotContains(pagina, "/set-password/")
        get_user_model().objects.filter(pk=self.ana.pk).update(is_active=False)
        self.assertContains(self.accion_enlace(), "Activa la cuenta")
        self.assertEqual(len(mail.outbox), 1)

    def test_si_falla_el_servidor_se_muestra_el_enlace(self):
        with mock.patch("principal.correo.EmailMessage.send", side_effect=OSError), self.assertLogs("principal.correo"):
            self.assertContains(self.accion_enlace(), "/set-password/")

    def test_limites_de_acceso(self):
        self.guardar()
        entrar = lambda clave: self.client.post(reverse("principal:login"), {"username": "ana", "password": clave})
        entrar("mala")
        entrar("mala")
        self.assertEqual(entrar(CLAVE).status_code, 200)

    def test_datos_invalidos_no_se_guardan_y_se_conserva_lo_escrito(self):
        for campo, valor in (
            ("sistema_nombre", " "), ("sistema_nombre", "x" * 41), ("sistema_correo_soporte", "no-es-correo"),
            ("sistema_telefono_soporte", "llámame"), ("seguridad_max_intentos_login", "0"),
            ("seguridad_bloqueo_minutos", "99999"), ("notif_email_remitente", "a@b.com\nBcc: x@y.com"),
        ):
            with self.subTest(campo=campo, valor=valor):
                self.assertEqual(self.guardar(**{campo: valor}).status_code, 200)
                self.assertTrue(self.pagina.context["form"][campo].errors)
                self.assertContains(self.pagina, "Congreso UAM" if campo != "sistema_nombre" else "ayuda@sigep.test")
        self.assertFalse(ConfiguracionSistema.objects.exists())

    def test_saltos_de_linea_no_llegan_a_las_cabeceras(self):
        self.guardar(notif_email_asunto_base="Avisos\r\nBcc: x@y.com", sistema_nombre="Foro\nUAM")
        self.recuperar()
        self.assertEqual(mail.outbox[0].subject, "Avisos Bcc: x@y.com | Recupera tu cuenta")
        self.assertTrue(mail.outbox[0].from_email.startswith("Foro UAM <"))

    def test_guarda_solo_los_cambios_y_los_audita(self):
        self.guardar()
        self.guardar()
        self.assertContains(self.pagina, "No hay cambios por guardar")
        self.guardar(notif_email_habilitado=None)
        registros = AuditoriaLog.objects.filter(accion__startswith="CONFIGURACIÓN | GUARDAR").order_by("fecha")
        self.assertEqual(registros.count(), 2)
        self.assertEqual(registros.last().accion, "CONFIGURACIÓN | GUARDAR | notif_email_habilitado")
        self.assertFalse(self.pagina.context["form"]["notif_email_habilitado"].value())


class NuevoUsuarioTests(TestCase):
    def test_el_formulario_de_la_pagina_de_usuarios_crea_la_cuenta(self):
        User = get_user_model()
        self.client.force_login(User.objects.create_user(username="admin", email="a@sigep.test", password=CLAVE, rol="ADMIN"))
        pagina = self.client.get(reverse("administrador:usuarios")).content.decode()
        formulario = next(f for f in re.findall(r"<form.*?</form>", pagina, re.S) if 'name="origen"' in f)
        url = re.search(r'action="([^"]+)"', formulario)[1]
        datos = {"origen": "usuarios", "nombre": "Luis Mora", "email": "luis@sigep.test", "rol": "EVAL", "username": "lmora"}

        self.assertRedirects(self.client.post(url, datos), reverse("administrador:usuarios"))
        self.assertEqual(User.objects.get(email="luis@sigep.test").username, "lmora")
        self.assertEqual(mail.outbox[0].to, ["luis@sigep.test"])

        for cambio in ({"email": "LUIS@sigep.test", "username": ""}, {"email": "otro@sigep.test"},
                       {"email": "no-es-correo", "username": ""}, {"email": "x@sigep.test", "username": "a b"}):
            self.client.post(url, {**datos, **cambio})
        self.assertEqual(User.objects.count(), 2)
