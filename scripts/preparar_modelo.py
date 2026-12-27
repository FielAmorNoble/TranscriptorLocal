"""Prepara el modelo Medium en local: verifica, copia o descarga la revisión fijada."""
import argparse
import hashlib
import shutil
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from worker import MODEL_FILES, MODEL_REPO, MODEL_REVISION, check_model, model_dir


def invalid_files(folder):
    bad = []
    for name, (size, expected) in MODEL_FILES.items():
        path = folder / name
        if not path.is_file() or path.stat().st_size != size:
            bad.append(name)
            continue
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                bad.append(name)
    return bad


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origen', type=Path, help='carpeta con una copia existente del modelo; no se modifica')
    args = parser.parse_args()
    target = model_dir()
    missing = invalid_files(target)
    if missing:
        target.mkdir(parents=True, exist_ok=True)
        if args.origen:
            bad = [name for name in invalid_files(args.origen) if name in missing]
            if bad:
                raise SystemExit(f'La copia de origen no es válida: {", ".join(bad)}')
            for name in missing:
                print(f'Copiando {name}…', flush=True)
                shutil.copyfile(args.origen / name, target / name)
        else:
            from huggingface_hub import hf_hub_download
            for name in missing:
                print(f'Descargando {name} de {MODEL_REPO}@{MODEL_REVISION}…', flush=True)
                hf_hub_download(MODEL_REPO, name, revision=MODEL_REVISION, local_dir=target, force_download=True)
        missing = invalid_files(target)
    if missing:
        raise SystemExit(f'El modelo no superó la verificación: {", ".join(missing)}')
    check_model(target)
    print(f'Modelo verificado: {MODEL_REPO}@{MODEL_REVISION}\nUbicación: {target}')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
