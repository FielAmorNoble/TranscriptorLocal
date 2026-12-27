"""R2: dos motores reales con el mismo archivo y destino, que guardan a la vez.

  python integracion_simultanea.py --motor <MotorTranscripcion.exe o worker.py> --entrada <audio breve> --destino <carpeta nueva>

Ambos se detienen al pedir permiso para guardar y lo reciben juntos. Cada conjunto se compara con los segmentos que
comunicó su propio motor, no con el otro conjunto: dos inferencias independientes pueden diferir. No muestra texto.
"""
import argparse
import json
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.dont_write_bytecode = True
EXTENSIONS = ('.md', '.srt', '.txt')
CUE = re.compile(r'(\d+)\n((\d\d:\d\d:\d\d),\d{3}) --> (\d\d:\d\d:\d\d,\d{3})\n(.*)')
MARK = re.compile(r'\*\*\[(\d\d:\d\d:\d\d)\]\*\* ')


def recognized(events):
    """Segmentos (marca, texto) del último intento, tal como los comunicó el motor."""
    restarts = [index for index, event in enumerate(events) if event.get('restart')]
    lines = [event['text'] for event in events[restarts[-1] + 1 if restarts else 0:] if 'text' in event]
    return [(line[1:9], ' '.join(line[11:].split())) for line in lines]


def verify_set(segments, base):
    """Compara un conjunto exportado con los segmentos de su motor. Devuelve los formatos que no corresponden."""
    base, problems = Path(base), []
    words = ' '.join(text for _, text in segments).split()

    def read(ext):
        return Path(str(base) + ext).read_text(encoding='utf-8')
    try:
        if not segments or read('.txt').split() != words:
            problems.append('.txt')
        header, _, body = read('.md').partition('\n\n> ')
        body = body.partition('\n\n')[2]
        marks, times = MARK.findall(body), iter([mark for mark, _ in segments])
        ordered = all(mark in times for mark in marks)  # cada marca aparece, en orden, entre las del motor
        if not header.startswith('# Transcripción') or MARK.sub('', body).split() != words or not marks or marks[0] != segments[0][0] or not ordered:
            problems.append('.md')
        cues = [CUE.fullmatch(block) for block in read('.srt').strip().split('\n\n')]
        if not all(cues) or [(cue[3], ' '.join(cue[5].split())) for cue in cues] != segments \
                or [int(cue[1]) for cue in cues] != list(range(1, len(cues) + 1)) or any(cue[2] > cue[4] for cue in cues):
            problems.append('.srt')
    except (OSError, ValueError) as error:
        problems.append(type(error).__name__)
    return problems


class Engine:
    """Un motor con sus propios eventos. Un hilo lee su salida para que ninguno se bloquee esperando al otro."""
    def __init__(self, args, target):
        self.events, self.errors, self.asks = [], [], threading.Event()
        motor = str(args.motor.resolve())
        command = [sys.executable, '-B', '-u', motor] if motor.endswith('.py') else [motor]
        self.process = subprocess.Popen([*command, str(args.entrada.resolve()), str(target), 'es', args.modo, '--confirmar-guardado'],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding='utf-8')
        self.threads = [threading.Thread(target=self.read, daemon=True), threading.Thread(target=self.read_errors, daemon=True)]
        for thread in self.threads:
            thread.start()

    def read(self):
        for line in self.process.stdout:
            event = json.loads(line)
            self.events.append(event)
            if 'saving' in event:
                self.asks.set()
        self.asks.set()  # terminó sin pedirlo

    def read_errors(self):
        self.errors += self.process.stderr.readlines()

    def allow(self):
        try:
            self.process.stdin.write('guardar\n')
            self.process.stdin.flush()
        except OSError:
            pass  # el código de salida lo mostrará

    def close(self, limit):
        try:
            self.process.wait(limit)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(10)
        for thread in self.threads:
            thread.join(10)
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            try:
                stream.close()
            except OSError:
                pass
        return self.process.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ('--motor', '--entrada', '--destino'):
        parser.add_argument(name, type=Path, required=True)
    parser.add_argument('--modo', choices=('cpu', 'gpu', 'auto'), default='cpu')
    parser.add_argument('--repeticiones', type=int, default=1)
    parser.add_argument('--limite', type=float, default=300, help='segundos por repetición')
    args = parser.parse_args()
    target, stem = args.destino.resolve(), args.entrada.stem + '_transcripcion'
    if target.exists() and any(target.iterdir()):
        parser.error('la carpeta de destino debe ser nueva o estar vacía')
    target.mkdir(parents=True, exist_ok=True)
    foreign = target / f'{stem}_2.txt'  # un archivo ajeno que ambos deben respetar
    foreign.write_bytes(b'ajeno')
    results, expected = [], {foreign.name}

    def check(name, passed):
        results.append(bool(passed))
        print(f'[{"OK" if passed else "FALLO"}] {name}', flush=True)

    for _ in range(args.repeticiones):
        end, engines = time.monotonic() + args.limite, []
        try:
            for _ in range(2):
                engines.append(Engine(args, target))
            for engine in engines:
                engine.asks.wait(max(0, end - time.monotonic()))
            check('los dos motores piden permiso antes de guardar', all(any('saving' in event for event in engine.events) for engine in engines))
            check('no hay nada guardado antes del permiso', {path.name for path in target.iterdir()} == expected)
            for engine in engines:
                engine.allow()
        finally:
            codes = [engine.close(max(1, end - time.monotonic())) for engine in engines]
        done = [next((event['done'] for event in engine.events if 'done' in event), '') for engine in engines]
        names = [Path(path).stem for path in done]
        check('los dos terminan con éxito y sin mensajes de error', codes == [0, 0] and all(names) and not any(engine.errors for engine in engines))
        check('cada uno guarda con un nombre distinto', len(set(names)) == 2 and f'{stem}_2' not in names)
        segments = [recognized(engine.events) for engine in engines]
        for number, (name, own) in enumerate(zip(names, segments), 1):
            problems = verify_set(own, target / name)
            check(f'motor {number}: MD, SRT y TXT corresponden a sus {len(own)} segmentos{" · no coincide " + ", ".join(problems) if problems else ""}', not problems)
        print('  las dos inferencias son iguales' if segments[0] == segments[1] else
              f'  las dos inferencias difieren en {sum(a != b for a, b in zip(*segments)) + abs(len(segments[0]) - len(segments[1]))} segmentos; no es un fallo')
        expected |= {name + ext for name in names for ext in EXTENSIONS}
    check('el archivo ajeno se conserva', foreign.read_bytes() == b'ajeno')
    check('sin temporales ni archivos de más', {path.name for path in target.iterdir()} == expected)
    print(f'Validaciones superadas: {sum(results)} de {len(results)}')
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
