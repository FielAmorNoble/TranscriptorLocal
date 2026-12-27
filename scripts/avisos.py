"""Comprueba que una distribución lleva los avisos de terceros que corresponden a lo que contiene.

  comprobar <carpeta>  cada binario tiene componente, y cada aviso exigido está completo y sin cambios
  registrar <carpeta>  actualiza las huellas de empaquetado/avisos.json. Úsalo solo tras revisar los textos nuevos

No decide si se puede distribuir: muestra los pendientes registrados, pero no los convierte en error.
"""
import fnmatch
import hashlib
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
MANIFEST = Path(__file__).resolve().parents[1] / 'empaquetado/avisos.json'
BINARIES = {'.exe', '.dll', '.pyd', '.zip', '.onnx', '.bin'}


def digest(path):
    """Huella sin distinguir finales de línea, que Git puede cambiar."""
    return hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def notices(package):
    """Archivos de aviso de la distribución, con su ruta relativa."""
    found = {path.relative_to(package).as_posix(): path for path in (package / 'LICENCIAS').rglob('*') if path.is_file()}
    if (package / 'AVISOS_TERCEROS.md').is_file():
        found['AVISOS_TERCEROS.md'] = package / 'AVISOS_TERCEROS.md'
    return found


def check(package, manifest):
    """Devuelve (problemas, pendientes)."""
    problems, pending = [], []
    prints, present = manifest['huellas'], notices(package)
    for name, expected in prints.items():
        if name not in present:
            problems.append(f'falta el aviso {name}')
        elif digest(present[name]) != expected['sha256']:
            problems.append(f'aviso alterado: {name}')
    problems += [f'aviso sin registrar: {name}' for name in sorted(present.keys() - prints.keys())]

    binaries = [path.relative_to(package).as_posix() for path in package.rglob('*') if path.is_file() and path.suffix.lower() in BINARIES]
    covered = set()
    for component in manifest['componentes']:
        label = f'{component["nombre"]} {component["version"]}'
        for pattern in component['archivos']:
            matches = {name for name in binaries if fnmatch.fnmatchcase(name.lower(), pattern.lower())}
            if not matches:
                problems.append(f'{label}: no hay ningún archivo {pattern}')
            covered |= matches
        if not component['avisos']:
            problems.append(f'{label}: no tiene ningún aviso asignado')
        problems += [f'{label}: su aviso {name} no está registrado' for name in component['avisos'] if name not in prints]
        if component.get('pendiente'):
            pending.append(f'{label}: {component["pendiente"]}')
    problems += [f'binario sin componente ni licencia: {name}' for name in sorted(set(binaries) - covered)]
    return problems, pending


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ('comprobar', 'registrar'):
        raise SystemExit(__doc__)
    package = Path(sys.argv[2]).resolve()
    manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
    if sys.argv[1] == 'registrar':
        old = manifest['huellas']
        manifest['huellas'] = {name: dict(sha256=digest(path), origen=old.get(name, {}).get('origen', 'SIN ORIGEN'))
                               for name, path in sorted(notices(package).items())}
        MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + '\n', encoding='utf-8', newline='\n')
    problems, pending = check(package, manifest)
    problems += [f'aviso sin origen: {name}' for name, item in manifest['huellas'].items() if item['origen'] == 'SIN ORIGEN']
    for text in pending:
        print(f'[PENDIENTE] {text}')
    for text in problems:
        print(f'[FALLO] {text}')
    print(f'avisos: {"correcto" if not problems else "con problemas"} ({len(manifest["huellas"])} avisos, {len(manifest["componentes"])} componentes)')
    if pending:
        print('Hay pendientes: tener los avisos completos no autoriza la entrega a terceros.')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
