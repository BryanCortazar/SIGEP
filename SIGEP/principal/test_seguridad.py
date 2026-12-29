"""
Pruebas de regresión de seguridad: autenticación, registro, sesiones y cabeceras.
Cada prueba reproduce un ataque y comprueba que ya no funciona.
"""
from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import TestCase, override_settings
from django.urls import reverse

from administrador.models import AuditoriaLog, Evento

User = get_user_model()
CLAVE = "Zanahoria-Lunar-58"


def crear_usuario(alias, rol="PART", **extra):
    return User.objects.create_user(
        username=alias,
        email=f"{alias}@sigep.test",
        password=CLAVE,
        nombres=alias.title(),
        rol=rol,
        **extra,
    )


def textos(response):
    return " ".join(str(m) for m in get_messages(response.wsgi_request))


class RegistroTests(TestCase):
    def registrar(self, **cambios):
        datos = {
            "nombres": "Eva",
            "apellido_paterno": "Prueba",
            "email": "eva@sigep.test",
            "rol": "PART",
            "password": CLAVE,
            "confirm_password": CLAVE,
        }
        datos.update(cambios)
        return self.client.post(reverse("principal:registrar"), datos)

    def test_registro_de_participante_sigue_funcionando(self):
        self.registrar()
        self.assertEqual(User.objects.get(email="eva@sigep.test").rol, "PART")

    def test_nadie_se_registra_como_administrador_con_el_codigo_filtrado(self):
        self.registrar(rol="ADMIN", admin_code="CODIGO-ELIMINADO-A")
        self.assertFalse(User.objects.filter(rol="ADMIN").exists())

    def test_nadie_se_registra_como_coordinador_con_el_codigo_filtrado(self):
        self.registrar(rol="COOR", admin_code="CODIGO-ELIMINADO-C")
        self.assertFalse(User.objects.filter(rol="COOR").exists())

    def test_evaluador_requiere_codigo(self):
        self.registrar(rol="EVAL")
        self.assertFalse(User.objects.filter(rol="EVAL").exists())

    def test_rechaza_contrasena_debil(self):
        self.registrar(password="123", confirm_password="123")
        self.assertFalse(User.objects.filter(email="eva@sigep.test").exists())


class LoginTests(TestCase):
    def setUp(self):
        self.usuario = crear_usuario("ana")
        self.url = reverse("principal:login")

    def entrar(self, usuario="ana", clave=CLAVE, **extra):
        return self.client.post(self.url, {"username": usuario, "password": clave}, **extra)

    def autenticado(self):
        return "_auth_user_id" in self.client.session

    def test_login_por_usuario_y_por_correo(self):
        self.entrar("ana")
        self.assertTrue(self.autenticado())
        self.client.session.flush()
        self.entrar("ANA@sigep.test")
        self.assertTrue(self.autenticado())

    def test_bloquea_fuerza_bruta(self):
        for _ in range(5):
            self.entrar(clave="mala")
        self.entrar()
        self.assertFalse(self.autenticado())

    def test_bloqueo_no_se_evade_falsificando_la_ip(self):
        for i in range(6):
            self.entrar(clave="mala", HTTP_X_FORWARDED_FOR=f"10.0.0.{i}")
        self.entrar(HTTP_X_FORWARDED_FOR="10.9.9.9")
        self.assertFalse(self.autenticado())
        self.assertFalse(AuditoriaLog.objects.filter(ip_origen__startswith="10.").exists())

    def test_no_revela_si_el_correo_existe(self):
        existe = textos(self.entrar("ana@sigep.test", "mala"))
        no_existe = textos(self.client.post(self.url, {"username": "nadie@sigep.test", "password": "mala"}))
        self.assertIn(existe.split()[-1], no_existe)
        self.assertNotIn("No existe una cuenta", no_existe)

    def test_cerrar_sesion_requiere_post(self):
        self.client.force_login(self.usuario)
        self.client.get(reverse("principal:logout"))
        self.assertTrue(self.autenticado())
        self.client.post(reverse("principal:logout"))
        self.assertFalse(self.autenticado())


class CabecerasTests(TestCase):
    def test_politica_de_contenido(self):
        respuesta = self.client.get(reverse("principal:login"))
        politica = respuesta.headers.get("Content-Security-Policy", "")
        self.assertIn("frame-ancestors 'none'", politica)
        self.assertIn("object-src 'none'", politica)
        self.assertEqual(respuesta.headers.get("X-Content-Type-Options"), "nosniff")


class RankingPublicoTests(TestCase):
    def test_los_textos_de_usuarios_se_escapan_en_javascript(self):
        Evento.objects.create(
            titulo="E", descripcion="d", fecha=date.today(), lugar="L", estado="PUBLICADO"
        )
        html = self.client.get(reverse("home:index")).content.decode()
        for campo in ("titulo", "responsable", "categoria"):
            self.assertNotIn("${item.%s}" % campo, html)


class AdministradorTests(TestCase):
    def test_admin_operativo_no_modifica_superusuarios(self):
        jefe = crear_usuario("jefe", is_superuser=True, is_staff=True)
        self.client.force_login(crear_usuario("admin", "ADMIN"))
        self.client.post(reverse("administrador:usuarios"), {
            "accion": "editar", "user_id": jefe.pk, "nombre": "x",
            "email": "atacante@sigep.test", "username": "jefe", "rol": "PART",
        })
        jefe.refresh_from_db()
        self.assertEqual(jefe.email, "jefe@sigep.test")
