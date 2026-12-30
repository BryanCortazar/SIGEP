"""Los permisos asignados en "Roles y permisos" se aplican en cada pantalla y acción."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import get_resolver, reverse

from principal.permisos import CATALOGO, LIBRE, REGLAS, REQUIERE, codigos_de_rol, nombre_grupo, permisos_de

User = get_user_model()
MODULOS = {"COOR": "coordinador", "EVAL": "evaluador", "PON": "ponente", "PART": "participante"}


class PermisosTests(TestCase):
    def setUp(self):
        self.usuarios = {
            rol: User.objects.create_user(username=rol.lower(), email=f"{rol}@sigep.test", password="x", rol=rol)
            for rol in ("ADMIN", *MODULOS)
        }

    def quitar(self, rol, *codigos):
        grupo = Group.objects.get(name=nombre_grupo(rol))
        grupo.permissions.remove(*grupo.permissions.filter(codename__in=codigos))

    def guardar(self, rol, codigos, consulta=""):
        self.client.force_login(self.usuarios["ADMIN"])
        self.client.post(reverse("administrador:roles") + consulta, {"role": rol, "perms": list(codigos)})
        return permisos_de(User.objects.get(rol=rol))

    def pedir(self, vista, metodo="get", datos=None):
        args = next(
            ([1] * len(params) if "uuid" not in patron else None)
            for patron, params in [get_resolver().namespace_dict[vista.split(":")[0]][1].reverse_dict[vista.split(":")[1]][0][0]]
        )
        return getattr(self.client, metodo)(reverse(vista, args=args), datos or {})

    def test_toda_pantalla_tiene_regla_y_todo_permiso_tiene_efecto(self):
        usados = set()
        for rol, modulo in MODULOS.items():
            nombres = get_resolver().namespace_dict[modulo][1].reverse_dict.keys()
            for nombre in {n for n in nombres if isinstance(n, str)}:
                self.assertIn(f"{modulo}:{nombre}", REGLAS)
        for regla in REGLAS.values():
            if isinstance(regla, dict):
                usados |= {regla["ver"], *regla.get("acciones", {}).values(), regla.get("modificar", regla["ver"])}
            else:
                usados.add(regla)
        asignables = {c for rol in MODULOS for c in codigos_de_rol(rol)}
        self.assertEqual(usados - {LIBRE}, asignables)
        self.assertLessEqual(set(REQUIERE) | set(REQUIERE.values()), asignables)

    def test_por_defecto_cada_rol_conserva_todo_su_modulo(self):
        for rol in MODULOS:
            self.assertEqual(permisos_de(self.usuarios[rol]), codigos_de_rol(rol))

    def test_retirar_un_permiso_bloquea_sus_pantallas_y_solo_esas(self):
        for vista, codigo in REGLAS.items():
            if isinstance(codigo, dict) or vista == "participante:validar_pase_qr":
                continue
            rol = next(r for r, m in MODULOS.items() if vista.startswith(m + ":"))
            with self.subTest(vista=vista):
                self.client.force_login(self.usuarios[rol])
                self.assertNotEqual(self.pedir(vista, "post").status_code, 403)
                grupo = Group.objects.get(name=nombre_grupo(rol))
                previos = list(grupo.permissions.all())
                grupo.permissions.clear()
                esperado_libre = codigo == LIBRE
                self.assertEqual(self.pedir(vista, "post").status_code != 403, esperado_libre)
                self.assertEqual(self.pedir(vista).status_code != 403, esperado_libre)
                grupo.permissions.set(previos)

    def test_acciones_distintas_en_la_misma_pantalla(self):
        self.quitar("PON", "pon_submissions_delete")
        self.quitar("PART", "part_registrations_create")
        self.quitar("EVAL", "eval_projects_score")
        for rol, vista, bloqueada, permitida in (
            ("PON", "ponente:inscripcion", {"action": " eliminar "}, {"action": "editar"}),
            ("PART", "participante:elegir_evento", {"action": "registrar"}, {"action": "select_event"}),
        ):
            self.client.force_login(self.usuarios[rol])
            self.assertEqual(self.pedir(vista, "post", bloqueada).status_code, 403)
            self.assertNotEqual(self.pedir(vista, "post", permitida).status_code, 403)
            self.assertEqual(self.pedir(vista).status_code, 200)
        self.client.force_login(self.usuarios["EVAL"])
        self.assertEqual(self.pedir("evaluador:formulario", "post").status_code, 403)
        self.assertNotEqual(self.pedir("evaluador:formulario").status_code, 403)

    def test_el_menu_oculta_lo_no_permitido(self):
        self.client.force_login(self.usuarios["COOR"])
        url = reverse("coordinador:dashboard")
        enlace = f'href="{reverse("coordinador:rubricas")}"\n         class="flex items-center'
        self.assertIn(enlace, self.client.get(url).content.decode().replace("\r\n", "\n"))
        self.quitar("COOR", "coord_rubrics_manage")
        self.assertNotIn(enlace, self.client.get(url).content.decode().replace("\r\n", "\n"))

    def test_el_administrador_guarda_y_aplica_de_inmediato(self):
        self.assertEqual(self.guardar("PON", {"pon_submissions_create"}), {"pon_submissions_create", "pon_events_view"})
        self.client.force_login(self.usuarios["PON"])
        self.assertContains(self.pedir("ponente:constancia"), "No tienes permiso", status_code=403)

    def test_guardar_con_filtro_conserva_los_permisos_ocultos(self):
        esperado = codigos_de_rol("COOR") - {"coord_rubrics_manage"}
        self.assertEqual(self.guardar("COOR", set(), "?role=COOR&q=coord_rubrics_manage"), esperado)

    def test_no_se_pueden_asignar_permisos_de_otro_modulo_ni_limitar_al_admin(self):
        self.assertEqual(self.guardar("PART", {"adm_users_delete", "coord_events_manage"}), set())
        self.assertEqual(self.guardar("ADMIN", set()), codigos_de_rol("ADMIN"))
        self.client.force_login(self.usuarios["PART"])
        self.assertEqual(self.client.get(reverse("administrador:usuarios")).status_code, 302)

    def test_la_matriz_muestra_solo_el_modulo_del_rol(self):
        self.client.force_login(self.usuarios["ADMIN"])
        for rol, total in (("EVAL", 1), ("ADMIN", len(CATALOGO))):
            respuesta = self.client.get(reverse("administrador:roles"), {"role": rol})
            self.assertEqual(len(respuesta.context["catalog"]), total)
