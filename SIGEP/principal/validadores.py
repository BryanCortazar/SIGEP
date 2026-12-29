"""Validación del contenido real de los archivos, no solo de su extensión."""
from __future__ import annotations

import os
import zipfile

from django.core.exceptions import ValidationError

IMAGENES = ("jpg", "jpeg", "png", "webp")
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # .doc / .ppt
_CARPETA_OFFICE = {"docx": "word/", "pptx": "ppt/", "xlsx": "xl/"}


def _es_office_moderno(archivo, extension: str) -> bool:
    try:
        with zipfile.ZipFile(archivo) as paquete:
            nombres = paquete.namelist()
    except (zipfile.BadZipFile, OSError):
        return False
    return "[Content_Types].xml" in nombres and any(
        n.startswith(_CARPETA_OFFICE[extension]) for n in nombres
    )


def _es_imagen(archivo) -> bool:
    from PIL import Image

    try:
        with Image.open(archivo, formats=("JPEG", "PNG", "WEBP")) as imagen:
            imagen.verify()
    except Exception:  # Pillow lanza muchos tipos distintos con archivos corruptos
        return False
    return True


def contenido_coincide(archivo, extension: str) -> bool:
    archivo.seek(0)
    try:
        if extension == "pdf":
            return b"%PDF-" in archivo.read(1024)
        if extension in ("doc", "ppt", "xls"):
            return archivo.read(8) == _OLE
        if extension in _CARPETA_OFFICE:
            return _es_office_moderno(archivo, extension)
        if extension in IMAGENES:
            return _es_imagen(archivo)
        return False
    finally:
        archivo.seek(0)


class ValidadorArchivo:
    """Comprueba extensión permitida, tamaño máximo y contenido."""

    def __init__(self, extensiones, max_mb: int):
        self.extensiones = tuple(extensiones)
        self.max_mb = max_mb

    def __call__(self, archivo):
        extension = os.path.splitext(getattr(archivo, "name", "") or "")[1].lower().lstrip(".")
        if extension not in self.extensiones:
            raise ValidationError(
                f"Formato no permitido. Usa: {', '.join(e.upper() for e in self.extensiones)}."
            )
        if (getattr(archivo, "size", 0) or 0) > self.max_mb * 1024 * 1024:
            raise ValidationError(f"El archivo excede el tamaño permitido de {self.max_mb} MB.")
        if not contenido_coincide(archivo, extension):
            raise ValidationError("El contenido del archivo no corresponde a su extensión.")


def proteger_archivos(form, **reglas) -> None:
    """Agrega el validador a campos de un formulario: campo=(extensiones, max_mb)."""
    for campo, (extensiones, max_mb) in reglas.items():
        if campo in form.fields:
            form.fields[campo].validators.append(ValidadorArchivo(extensiones, max_mb))
