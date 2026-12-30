"""Parámetros de Administrador > Configuración: única fuente para todo el sistema."""
from __future__ import annotations

import re
from email.utils import formataddr, parseaddr

from django.conf import settings
from django.utils.functional import SimpleLazyObject

# Un valor vacío usa el de aquí. El remitente vacío usa el del servidor (.env) y el
# asunto vacío usa el nombre del sistema.
DEFECTOS = {
    "sistema_nombre": "SIGEP",
    "sistema_correo_soporte": "",
    "sistema_telefono_soporte": "",
    "seguridad_max_intentos_login": "5",
    "seguridad_bloqueo_minutos": "15",
    "notif_email_habilitado": "1",
    "notif_email_remitente": "",
    "notif_email_asunto_base": "",
}


class Configuracion:
    def __init__(self, guardados: dict[str, str]):
        self.valores = {clave: (guardados.get(clave) or "").strip() or defecto for clave, defecto in DEFECTOS.items()}

    def _entero(self, clave: str) -> int:
        try:
            return max(1, int(self.valores[clave]))
        except ValueError:
            return int(DEFECTOS[clave])

    @property
    def nombre(self) -> str:
        return self.valores["sistema_nombre"]

    @property
    def correo_soporte(self) -> str:
        return self.valores["sistema_correo_soporte"]

    @property
    def telefono_soporte(self) -> str:
        return self.valores["sistema_telefono_soporte"]

    @property
    def telefono_enlace(self) -> str:
        """Número para un enlace tel:, sin separadores ni extensión."""
        return re.sub(r"[^\d+]", "", re.split(r"ext", self.telefono_soporte, flags=re.I)[0])

    @property
    def enlace_soporte(self) -> str:
        if self.correo_soporte:
            return f"mailto:{self.correo_soporte}"
        return f"tel:{self.telefono_enlace}" if self.telefono_enlace else ""

    @property
    def max_intentos_login(self) -> int:
        return self._entero("seguridad_max_intentos_login")

    @property
    def minutos_bloqueo(self) -> int:
        return self._entero("seguridad_bloqueo_minutos")

    @property
    def correo_habilitado(self) -> bool:
        return self.valores["notif_email_habilitado"] == "1"

    @property
    def remitente(self) -> str:
        nombre, correo = parseaddr(settings.DEFAULT_FROM_EMAIL)
        return formataddr((nombre or self.nombre, self.valores["notif_email_remitente"] or correo))

    def asunto(self, texto: str) -> str:
        return f"{self.valores['notif_email_asunto_base'] or self.nombre} | {texto}"


def leer_configuracion() -> Configuracion:
    from administrador.models import ConfiguracionSistema

    return Configuracion(dict(
        ConfiguracionSistema.objects.filter(clave__in=DEFECTOS).values_list("clave", "valor")
    ))


def contexto(request):
    """Deja `sistema` en las plantillas. Solo consulta la base si la página lo usa."""
    return {"sistema": SimpleLazyObject(leer_configuracion)}
