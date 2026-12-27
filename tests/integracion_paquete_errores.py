"""P05 y D05: errores del motor empaquetado, en un entorno limpio y con las descargas bloqueadas.

--paquete debe ser una copia de prueba a la que se le ha quitado model.bin.
"""
import argparse
import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from integracion_local import ROOT, clean_environment


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--paquete', type=Path, required=True)
    package = parser.parse_args().paquete.resolve()
    model = package / '_internal/models/faster-whisper-medium'
    if (model / 'model.bin').exists():
        parser.error('usa una copia de prueba sin model.bin')
    # La variable apunta al modelo válido del proyecto: la distribución no debe usarlo.
    env = clean_environment() | dict(TRANSCRIPTOR_MODEL_DIR=str(ROOT / 'models/faster-whisper-medium'),
                                     HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9')
    before = sorted(package.rglob('*'))
    results = []

    def check(name, passed):
        results.append(bool(passed))
        print(f'[{"OK" if passed else "FALLO"}] {name}')

    with tempfile.TemporaryDirectory(prefix='transcriptor ñ ') as folder:
        folder = Path(folder)
        audio, broken, target = folder / 'silencio.wav', folder / 'roto.mp4', folder / 'salida'
        with wave.open(str(audio), 'wb') as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(16000)
            stream.writeframes(bytes(32000))
        broken.write_bytes(b'no es un video')
        cases = [('motor abierto sin argumentos', [], 'uso', 'TranscriptorLocal.exe'),
                 ('modo desconocido', [audio, target, 'es', 'turbo'], 'modo', 'turbo')]
        for mode in ('cpu', 'auto', 'gpu'):
            cases += [(f'modelo ausente ({mode})', [audio, target, 'es', mode], 'modelo', 'model.bin'),
                      (f'archivo corrupto ({mode})', [broken, target, 'es', mode], 'entrada', 'dañado')]
        for name, arguments, code, expected in cases:
            done = subprocess.run([str(package / 'MotorTranscripcion.exe'), *map(str, arguments)], capture_output=True,
                                  stdin=subprocess.DEVNULL, encoding='utf-8', cwd=folder, env=env, timeout=60,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
            events = [json.loads(line) for line in done.stdout.splitlines()]
            errors = [event for event in events if 'error' in event]
            message = errors[0]['error'] if len(errors) == 1 and errors[0] is events[-1] else ''
            check(f'{name}: un único error «{code}», sin ofrecer CPU', done.returncode == 1 and expected in message
                  and errors[0]['code'] == code and 'retry' not in errors[0])
            check(f'{name}: sin instrucciones de desarrollo', not any(word in message for word in ('Python', '.ps1', 'pip', '.venv')))
        check('sin archivos de salida', not target.exists())
    check('la distribución no cambia: sin descargas ni cachés', sorted(package.rglob('*')) == before)
    print(f'Validaciones superadas: {sum(results)} de {len(results)}')
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
