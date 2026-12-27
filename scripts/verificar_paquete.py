"""Verificaciones de compilación.

  entorno             versiones fijadas y modelo, antes de compilar
  origenes <trabajo>  comprueba de dónde salió cada archivo recogido por PyInstaller
  completar <carpeta> añade guía, avisos y licencias a la distribución
  paquete <carpeta>   inspecciona la distribución terminada
"""
import ast
import json
import os
import re
import shutil
import struct
import sys
from importlib import metadata
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
from preparar_modelo import invalid_files
from worker import MODEL_FILES, model_dir

TOP = {'TranscriptorLocal.exe', 'MotorTranscripcion.exe', '_internal', 'LEEME.txt', 'AVISOS_TERCEROS.md', 'LICENCIAS'}
REQUIRED = [
    'TranscriptorLocal.exe', 'MotorTranscripcion.exe', 'LEEME.txt', 'AVISOS_TERCEROS.md',
    '_internal/python314.dll', '_internal/VCRUNTIME140.dll', '_internal/_tcl_data/init.tcl', '_internal/_tk_data/tk.tcl',
    '_internal/ctranslate2/ctranslate2.dll', '_internal/faster_whisper/assets/silero_vad_v6.onnx',
    '_internal/nvidia/cublas/bin/cublas64_12.dll', '_internal/nvidia/cublas/bin/cublasLt64_12.dll',
]
PRIVATE_SUFFIXES = {'.mp4', '.mkv', '.mov', '.avi', '.webm', '.mp3', '.wav', '.m4a', '.aac', '.flac', '.ogg',
                    '.srt', '.log', '.jsonl', '.env', '.pem', '.key', '.pfx', '.ps1', '.ipynb'}
# Archivos .pem públicos que alguna dependencia pueda incluir legítimamente.
ALLOWED = {'cacert.pem'}


def pins():
    found = {}
    for name in ('requirements.txt', 'requirements-gpu.txt', 'requirements-build.txt'):
        for line in (ROOT / name).read_text(encoding='utf-8').splitlines():
            if match := re.fullmatch(r'([\w.-]+)==(\S+)', line.strip()):
                found[match[1]] = match[2]
    return found


def check_environment():
    problems = []
    if sys.version_info[:2] != (3, 14) or struct.calcsize('P') != 8:
        problems.append('se necesita Python 3.14 x64')
    for name, expected in pins().items():
        try:
            actual = metadata.version(name)
        except metadata.PackageNotFoundError:
            actual = 'ausente'
        if actual != expected:
            problems.append(f'{name}: se esperaba {expected} y hay {actual}')
    problems += [f'modelo no válido: {name}' for name in invalid_files(model_dir())]
    return problems


def check_sources(work):
    """Todo debe venir del entorno de compilación, su Python base, el modelo o Visual C++ de Windows."""
    allowed = [Path(sys.prefix), Path(sys.base_prefix), work, model_dir()]
    system = Path(os.environ['SYSTEMROOT']) / 'System32'
    entries = set()

    def walk(node):
        if isinstance(node, tuple) and len(node) == 3 and all(isinstance(item, str) for item in node):
            entries.add(node[:2])
        elif isinstance(node, (list, tuple)):
            for item in node:
                walk(item)

    tables = list(work.rglob('COLLECT-*.toc'))
    for table in tables:
        walk(ast.literal_eval(table.read_text(encoding='utf-8')))
    problems = [] if entries else ['no se encontró la lista de archivos de PyInstaller']
    for name, source in sorted(entries):
        path = Path(source)
        if path.is_absolute() and not any(path.is_relative_to(folder) for folder in allowed):
            if path.is_relative_to(system) and re.fullmatch(r'(msvcp|vcruntime|concrt)140.*\.dll', path.name, re.I):
                print(f'Visual C++ de Windows: {name}')
            else:
                problems.append(f'origen inesperado: {name} <- {source}')
    return problems


def complete(package):
    source = ROOT / 'empaquetado'
    # Con marca de orden de bytes y CRLF para el Bloc de notas.
    (package / 'LEEME.txt').write_text((source / 'LEEME_USUARIO.txt').read_text(encoding='utf-8'), encoding='utf-8-sig', newline='\r\n')
    shutil.copyfile(source / 'AVISOS_TERCEROS.md', package / 'AVISOS_TERCEROS.md')
    target = package / 'LICENCIAS'
    shutil.copytree(source / 'licencias', target)
    shutil.copyfile(Path(sys.base_prefix) / 'LICENSE.txt', target / 'Python.txt')
    build_only = {'pyinstaller-hooks-contrib', 'altgraph', 'pefile', 'pywin32-ctypes', 'setuptools',
                  'nvidia-cudnn-cu12', 'nvidia-cuda-nvrtc-cu12'}
    for name in pins():
        if name in build_only:
            continue
        for item in metadata.files(name) or []:
            if re.search(r'(licen[cs]e|copying|notice)', item.name, re.I) and item.suffix not in ('.py', '.pyc'):
                parts = [part for part in item.parts if not part.endswith('.dist-info') and part != 'licenses']
                destination = target / name / Path(*parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(item.locate(), destination)


def code_paths(executable):
    """Rutas de origen incrustadas en el código compilado del ejecutable."""
    from PyInstaller.archive.readers import CArchiveReader
    archive = CArchiveReader(str(executable))
    found = set()

    def walk(code):
        found.add(code.co_filename)
        for constant in code.co_consts:
            if hasattr(constant, 'co_filename'):
                walk(constant)

    for name in archive.toc:
        if name.endswith('.pyz'):
            pyz = archive.open_embedded_archive(name)
            for module in pyz.toc:
                code = pyz.extract(module)
                if hasattr(code, 'co_filename'):
                    walk(code)
    return found


def inspect(package):
    problems = [f'falta {name}' for name in REQUIRED if not (package / name).is_file()]
    problems += [f'elemento inesperado en la raíz: {path.name}' for path in package.iterdir() if path.name not in TOP]
    problems += [f'modelo no válido: {name}' for name in invalid_files(package / '_internal/models/faster-whisper-medium')]
    models = {path.name for path in (package / '_internal/models').rglob('*') if path.is_file()}
    if models != set(MODEL_FILES):
        problems.append('la carpeta del modelo contiene archivos ajenos')
    if not any((package / '_internal').glob('**/*msvcp140*.dll')):
        problems.append('falta la biblioteca de Visual C++')
    files = [path for path in package.rglob('*') if path.is_file()]
    personal = [str(Path.home()), Path.home().as_posix(), str(ROOT)]
    needles = [text.encode(encoding) for text in personal for encoding in ('utf-8', 'utf-16-le')]
    for path in files:
        name = path.relative_to(package).as_posix()
        if (path.suffix.lower() in PRIVATE_SUFFIXES and path.name not in ALLOWED) or 'transcripcion.' in name.lower().replace('motortranscripcion.exe', ''):
            problems.append(f'archivo no permitido: {name}')
        if path.stat().st_size < 200 * 2**20 and any(needle in path.read_bytes() for needle in needles):
            problems.append(f'contiene una ruta personal: {name}')
    for name in ('TranscriptorLocal.exe', 'MotorTranscripcion.exe'):
        if any(text.lower() in source.lower() for source in code_paths(package / name) for text in personal):
            problems.append(f'ruta personal en el código compilado de {name}')
    sizes = {}
    for path in files:
        parts = path.relative_to(package).parts
        key = '/'.join(parts[:2]) if parts[0] == '_internal' and len(parts) > 2 else ('_internal (raíz)' if parts[0] == '_internal' else parts[0])
        sizes[key] = sizes.get(key, 0) + path.stat().st_size
    duplicates = {}
    for path in files:
        if path.stat().st_size > 5 * 2**20:
            duplicates.setdefault((path.name.lower(), path.stat().st_size), []).append(path)
    problems += [f'biblioteca duplicada: {name}' for (name, _), paths in duplicates.items() if len(paths) > 1]
    print(json.dumps(dict(archivos=len(files), bytes=sum(path.stat().st_size for path in files),
                          mib={key: round(size / 2**20, 1) for key, size in sorted(sizes.items(), key=lambda item: -item[1]) if size > 2**20}),
                     ensure_ascii=False, indent=2))
    return problems


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else ''
    if action == 'entorno':
        problems = check_environment()
    elif action == 'origenes' and len(sys.argv) == 3:
        problems = check_sources(Path(sys.argv[2]).resolve())
    elif action in ('completar', 'paquete') and len(sys.argv) == 3:
        package = Path(sys.argv[2]).resolve()
        problems = complete(package) or [] if action == 'completar' else inspect(package)
    else:
        raise SystemExit(__doc__)
    for problem in problems:
        print(f'[FALLO] {problem}')
    print(f'{action}: {"correcto" if not problems else "con problemas"}')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
