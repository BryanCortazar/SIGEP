"""Exportación segura a hojas de cálculo."""
from __future__ import annotations

import csv


def celda_segura(valor):
    """
    Excel ejecuta como fórmula lo que empieza con estos caracteres. Un apóstrofo
    al inicio hace que lo trate como texto.
    """
    if isinstance(valor, str) and valor.lstrip(" ").startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + valor
    return valor


class EscritorCSV:
    def __init__(self, destino):
        self._writer = csv.writer(destino)

    def writerow(self, fila):
        self._writer.writerow([celda_segura(v) for v in fila])
