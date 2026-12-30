"""Formularios del módulo de administración."""
from __future__ import annotations

from django import forms
from django.core.validators import RegexValidator

from principal.configuracion import DEFECTOS


class ConfiguracionForm(forms.Form):
    sistema_nombre = forms.CharField(max_length=40, error_messages={"required": "Escribe el nombre del sistema."})
    sistema_correo_soporte = forms.EmailField(max_length=150, required=False)
    sistema_telefono_soporte = forms.CharField(
        max_length=40, required=False,
        validators=[RegexValidator(
            r"^\+?[\d\s()\-.]{7,}(\s*ext\.?\s*\d+)?$",
            "Escribe un teléfono válido, por ejemplo 55 1234 5678 ext. 10.",
            flags=2,
        )],
    )
    seguridad_max_intentos_login = forms.IntegerField(min_value=1, max_value=50)
    seguridad_bloqueo_minutos = forms.IntegerField(min_value=1, max_value=1440)
    notif_email_habilitado = forms.BooleanField(required=False)
    notif_email_remitente = forms.EmailField(max_length=150, required=False)
    notif_email_asunto_base = forms.CharField(max_length=80, required=False)

    def _en_una_linea(self, campo: str) -> str:
        # Estos textos van en cabeceras de correo, que no admiten saltos de línea.
        return " ".join(self.cleaned_data[campo].split())

    def clean_sistema_nombre(self):
        return self._en_una_linea("sistema_nombre")

    def clean_notif_email_asunto_base(self):
        return self._en_una_linea("notif_email_asunto_base")

    def valores(self) -> dict[str, str]:
        """Valores validados, como se guardan en ConfiguracionSistema."""
        return {
            clave: str(int(valor)) if isinstance(valor, bool) else str(valor)
            for clave, valor in self.cleaned_data.items() if clave in DEFECTOS
        }
