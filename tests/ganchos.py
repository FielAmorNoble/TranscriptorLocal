"""Interfiere en las operaciones de archivo reales de un guardado, sea cual sea su implementación.

Usa los eventos de auditoría de Python, que se emiten justo antes de cada operación. Solo para pruebas.
"""
import os
import sys
import threading
from pathlib import Path

EXTENSIONS = ('.md', '.txt', '.srt')
_callback = None
_inside = threading.local()  # las operaciones de la propia interferencia no se interceptan


def _audit(event, args):
    if _callback is None or getattr(_inside, 'active', False) or event not in ('open', 'os.rename', 'os.remove'):
        return
    if event == 'open':
        path, mode, flags = args
        writing = any(c in mode for c in 'wxa+') if mode else (flags or 0) & (os.O_WRONLY | os.O_RDWR)
        if not writing or isinstance(path, int):
            return
        action = 'escribir'
    else:
        path = args[1] if event == 'os.rename' else args[0]
        action = 'publicar' if event == 'os.rename' else 'borrar'
    path = Path(os.fsdecode(path))
    ext = Path(path.name.removesuffix('.tmp')).suffix
    if ext not in EXTENSIONS:
        return
    if path.suffix == '.tmp':
        action = {'escribir': 'preparar', 'publicar': 'retirar', 'borrar': 'borrar'}[action]
    _inside.active = True
    try:
        _callback(action, ext, path)
    finally:
        _inside.active = False


sys.addaudithook(_audit)


class intercept:
    """callback(acción, extensión, ruta). Si lanza una excepción, la operación no se realiza.

    Acciones: preparar (crear un temporal), escribir (abrir un nombre definitivo), publicar (renombrar a un nombre
    definitivo), retirar (renombrar de vuelta a un temporal) y borrar.
    """
    def __init__(self, callback):
        self.callback = callback

    def __enter__(self):
        global _callback
        _callback = self.callback

    def __exit__(self, *_):
        global _callback
        _callback = None
