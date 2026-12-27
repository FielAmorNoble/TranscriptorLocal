"""L01-L03: ejecuta el motor real como proceso y valida eventos y salidas.

Con --motor prueba MotorTranscripcion.exe de una distribución, en un entorno de proceso limpio (L05).

Solo muestra métricas: nunca imprime ni guarda en el informe el texto reconocido.
Termina con código 1 si falla cualquier validación.
"""
import argparse
import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / '.venv/Scripts/python.exe'
TIME = r'(\d{2,}):([0-5]\d):([0-5]\d),(\d{3})'


class Memory(ctypes.Structure):
    _fields_ = [('cb', wintypes.DWORD), ('faults', wintypes.DWORD)] + [
        (name, ctypes.c_size_t) for name in ('peak', 'current', 'a', 'b', 'c', 'd', 'e', 'f')]


class ProcessEntry(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('usage', wintypes.DWORD), ('pid', wintypes.DWORD),
                ('heap', ctypes.c_size_t), ('module', wintypes.DWORD), ('threads', wintypes.DWORD),
                ('parent', wintypes.DWORD), ('priority', wintypes.LONG), ('flags', wintypes.DWORD),
                ('name', wintypes.WCHAR * 260)]


kernel = ctypes.WinDLL('kernel32', use_last_error=True)
kernel.CreateToolhelp32Snapshot.restype = kernel.OpenProcess.restype = wintypes.HANDLE
kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Memory), wintypes.DWORD]
for function in (kernel.Process32FirstW, kernel.Process32NextW):
    function.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
kernel.CloseHandle.argtypes = [wintypes.HANDLE]
kernel.K32EnumProcessModulesEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.HMODULE), wintypes.DWORD,
                                           ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
kernel.K32GetModuleFileNameExW.argtypes = [wintypes.HANDLE, wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]


def children(parent, ignore=('conhost.exe',), only=None):
    """PID de los hijos. El python.exe de .venv es un lanzador: el motor es su hijo.

    Windows asocia un conhost.exe, sin ventana, a cada programa de consola: no se cuenta.
    """
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    entry = ProcessEntry(size=ctypes.sizeof(ProcessEntry))
    found, more = [], kernel.Process32FirstW(snapshot, ctypes.byref(entry))
    while more:
        if entry.parent == parent and entry.name.lower() not in ignore and only in (None, entry.name):
            found.append(entry.pid)
        more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    kernel.CloseHandle(snapshot)
    return found


def peak_memory(pid):
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return 0
    info = Memory(cb=ctypes.sizeof(Memory))
    kernel.K32GetProcessMemoryInfo(handle, ctypes.byref(info), info.cb)
    kernel.CloseHandle(handle)
    return info.peak


def loaded_modules(pid):
    """Rutas de los módulos nativos cargados ahora mismo en el proceso."""
    handle = kernel.OpenProcess(0x0410, False, pid)
    if not handle:
        return set()
    array, needed = (wintypes.HMODULE * 2048)(), wintypes.DWORD()
    found, buffer = set(), ctypes.create_unicode_buffer(32768)
    if kernel.K32EnumProcessModulesEx(handle, array, ctypes.sizeof(array), ctypes.byref(needed), 3):
        for module in array[:needed.value // ctypes.sizeof(wintypes.HMODULE)]:
            if kernel.K32GetModuleFileNameExW(handle, module, buffer, len(buffer)):
                found.add(Path(buffer.value))
    kernel.CloseHandle(handle)
    return found


def video_memory():
    """Memoria NVIDIA usada en todo el equipo, en MiB. Windows no la desglosa por proceso."""
    try:
        done = subprocess.run(['nvidia-smi', '--query-gpu=memory.used', '--format=csv,noheader,nounits'],
                              capture_output=True, text=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        return int(done.stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def clean_environment():
    """Entorno mínimo: sin Python, CUDA externa, variables del proyecto ni caché de Hugging Face."""
    keep = ('SYSTEMROOT', 'SYSTEMDRIVE', 'WINDIR', 'TEMP', 'TMP', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA',
            'PROGRAMDATA', 'COMSPEC', 'NUMBER_OF_PROCESSORS', 'PROCESSOR_ARCHITECTURE')
    env = {key: value for key, value in os.environ.items() if key.upper() in keep}
    root = os.environ['SYSTEMROOT']
    env['PATH'] = f'{root}\\System32;{root};{root}\\System32\\Wbem'
    return env


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest().upper()


def read_audio(path):
    """Decodifica toda la pista para conocer su final real."""
    import av
    with av.open(str(path)) as container:
        streams = container.streams.audio
        if not streams:
            return dict(pistas=0)
        end = samples = 0
        for frame in container.decode(streams[0]):
            samples += frame.samples
            if frame.time is not None:
                end = max(end, frame.time + frame.samples / frame.sample_rate)
        codec = streams[0].codec_context
        return dict(pistas=len(streams), codec=codec.name, frecuencia=codec.sample_rate, canales=codec.channels,
                    duracion_contenedor_s=round((container.duration or 0) / 1e6, 3),
                    fin_audio_s=round(end, 3), decodificado_s=round(samples / codec.sample_rate, 3))


def run_engine(args, target):
    # Un proxy inválido hace fallar cualquier intento de conexión del motor.
    if args.motor:
        env, engine = clean_environment(), [str(args.motor)]
        if args.modelo_trampa:
            env['TRANSCRIPTOR_MODEL_DIR'] = str(args.modelo_trampa)
    elif args.motor_desarrollo:
        script, *options = args.motor_desarrollo.split()
        env, engine = dict(os.environ), [str(RUNTIME), '-B', '-u', str(ROOT / script), *options]
    else:
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith(('PYTHON', 'HF_', 'NO_PROXY'))}
        engine = [str(RUNTIME), '-u', str(ROOT / 'worker.py')]
    env.update(HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9', ALL_PROXY='http://127.0.0.1:9')
    if args.ocultar_gpu:
        env['CUDA_VISIBLE_DEVICES'] = '-1'  # variable estándar de CUDA: el controlador no expone ninguna GPU
    base_video = video_memory() if args.dispositivo == 'cuda' or args.intentos > 1 else None
    command = [*engine, str(args.entrada), str(target), args.idioma, args.modo]
    started = time.perf_counter()
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding='utf-8',
                               errors='replace', cwd=target.parent, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
    errors, peak, timed_out = [], [0], threading.Event()
    usage = dict(procesos=1, modulos=set(), vram_base_mib=base_video, vram_maxima_mib=base_video)
    drain = threading.Thread(target=lambda: errors.append(process.stderr.read()), daemon=True)
    drain.start()

    def watch():
        while process.poll() is None:
            pids = [process.pid, *children(process.pid)]
            usage['procesos'] = max(usage['procesos'], len(pids))
            for pid in pids:
                peak[0] = max(peak[0], peak_memory(pid))
                usage['modulos'] |= loaded_modules(pid)
            if base_video is not None:
                usage['vram_final_mib'] = video_memory()  # última lectura con el motor en marcha
                usage['vram_maxima_mib'] = max(usage['vram_maxima_mib'], usage['vram_final_mib'] or 0)
            if time.perf_counter() - started > args.limite:
                timed_out.set()
                process.kill()
            time.sleep(1)

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    events, invalid, reported = [], 0, 0
    with process.stdout, process.stderr:
        for line in process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                invalid += 1
                continue
            events.append((time.perf_counter() - started, event))
            if event.get('restart'):
                reported = 0
                print(f'  reinicio en CPU ({event["reason"]}) · {events[-1][0]:.0f} s', flush=True)
            if event.get('progress', 0) >= reported + 10:
                reported = int(event['progress'] // 10 * 10)
                print(f'  avance {reported} % · {events[-1][0]:.0f} s', flush=True)
        code = process.wait()
        elapsed = time.perf_counter() - started
        drain.join()
    watcher.join()
    return code, events, invalid, ''.join(errors), elapsed, peak[0], timed_out.is_set(), usage


def classify_modules(modules, package):
    """Separa los módulos del paquete, de Windows y ajenos. Los ajenos no deben venir de un entorno de desarrollo."""
    windows = Path(os.environ['SYSTEMROOT'])
    own = sorted(str(path.relative_to(package)) for path in modules if path.is_relative_to(package))
    foreign = sorted(str(path) for path in modules if not path.is_relative_to(package) and not path.is_relative_to(windows))
    shipped = {path.name.lower() for path in package.rglob('*') if path.suffix.lower() in ('.dll', '.pyd')}
    system = sorted(str(path) for path in modules if path.is_relative_to(windows) and path.name.lower() in shipped)
    markers = ('python', 'venv', 'cuda', 'codex', 'conda', str(ROOT).lower())
    suspicious = [path for path in foreign if Path(path).name.lower() in shipped or any(mark in path.lower() for mark in markers)]
    return dict(paquete=own, ajenos=foreign, de_windows_tambien_incluidos=system), suspicious


def seconds(parts):
    h, m, s, ms = map(int, parts)
    return h * 3600 + m * 60 + s + ms / 1000


def flat(text):
    return ' '.join(text.split())


def validate_outputs(check, target, before, result, segments, audio_end):
    new = sorted(set(target.iterdir()) - before)
    result = Path(result)
    paths = {ext: result.with_name(result.stem + ext) for ext in ('.md', '.srt', '.txt')}
    if not check('L03 tres archivos nuevos con el mismo nombre base', new == sorted(paths.values())):
        return {}
    try:
        texts = {ext: path.read_bytes().decode('utf-8') for ext, path in paths.items()}
    except UnicodeDecodeError:
        check('L03 UTF-8 válido', False)
        return {}
    check('L03 UTF-8 válido y texto no vacío', all(flat(text) for text in texts.values()) and '\ufffd' not in ''.join(texts.values()))

    cues, well_formed = [], True
    for number, block in enumerate(re.split(r'\r?\n\r?\n', texts['.srt'].strip()), 1):
        lines = block.splitlines()
        match = re.fullmatch(f'{TIME} --> {TIME}', lines[1]) if len(lines) >= 3 else None
        if not match or lines[0] != str(number):
            well_formed = False
            break
        values = match.groups()
        cues.append((seconds(values[:4]), seconds(values[4:]), flat(' '.join(lines[2:]))))
    if not check('L03 SRT numerado desde 1 y con tiempos válidos', well_formed and bool(cues)):
        return {}
    check('L03 inicio menor que fin', all(start < end for start, end, _ in cues))
    check('L03 inicios no decrecientes', all(a[0] <= b[0] for a, b in zip(cues, cues[1:])))
    check('L03 final dentro de la duración (+1 s)', max(end for _, end, _ in cues) <= audio_end + 1)
    check('L03 un subtítulo por segmento emitido', len(cues) == segments)

    marks = re.findall(r'(?m)^\*\*\[(\d{2,}:[0-5]\d:[0-5]\d)\]\*\* ', texts['.md'])
    check('L03 MD con marcas de tiempo', bool(marks) and marks == sorted(marks))
    body = texts['.md'][texts['.md'].find('**['):]
    body = re.sub(r'(?m)^\*\*\[\d{2,}:[0-5]\d:[0-5]\d\]\*\* ', '', body)
    spoken = flat(' '.join(text for _, _, text in cues))
    check('L03 contenido coherente entre TXT, MD y SRT', spoken == flat(texts['.txt']) == flat(body))

    edges = [(0, 0, '')] + cues + [(audio_end, audio_end, '')]
    gaps = sorted(((round(b[0] - a[1], 3), round(a[1], 3)) for a, b in zip(edges, edges[1:])), reverse=True)
    return dict(primera_marca_s=cues[0][0], ultima_marca_s=cues[-1][1], caracteres=len(spoken),
                palabras=len(spoken.split()), marcas_md=len(marks),
                mayores_intervalos_sin_texto=[dict(desde_s=start, duracion_s=size) for size, start in gaps[:3]],
                bytes={ext: path.stat().st_size for ext, path in paths.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--entrada', type=Path, required=True)
    parser.add_argument('--destino', type=Path, required=True, help='carpeta nueva o vacía')
    parser.add_argument('--idioma', choices=('es', 'en', 'auto'), default='es')
    parser.add_argument('--modo', default='CPU', help='auto, cpu o gpu; se admiten también los textos de la ventana')
    parser.add_argument('--dispositivo', choices=('cpu', 'cuda'), default='cpu', help='dispositivo efectivo exigido')
    parser.add_argument('--intentos', type=int, choices=(1, 2), default=1, help='intentos exigidos')
    parser.add_argument('--ocultar-gpu', action='store_true', help='oculta la GPU al motor sin cambiar el sistema')
    parser.add_argument('--motor-desarrollo', help='guion alternativo con sus argumentos, por ejemplo el motor simulado')
    parser.add_argument('--sha256', help='huella esperada del archivo de entrada')
    parser.add_argument('--motor', type=Path, help='MotorTranscripcion.exe de una distribución; por defecto, .venv y worker.py')
    parser.add_argument('--modelo-trampa', type=Path, help='valor de TRANSCRIPTOR_MODEL_DIR que la distribución debe ignorar')
    parser.add_argument('--comparar', type=Path, help='carpeta con salidas anteriores que deben ser idénticas byte a byte')
    parser.add_argument('--limite', type=float, default=7200, help='tiempo máximo del motor en segundos')
    args = parser.parse_args()
    args.entrada, target = args.entrada.resolve(), args.destino.resolve()
    if not args.entrada.is_file():
        parser.error(f'no existe el archivo de entrada: {args.entrada.name}')
    if target.exists() and any(target.iterdir()):
        parser.error('la carpeta de destino debe ser nueva o estar vacía')
    if args.motor:
        args.motor = args.motor.resolve()
        if not args.motor.is_file():
            parser.error('no existe el motor indicado')
    elif not RUNTIME.is_file():
        parser.error('falta .venv; ejecuta scripts\\preparar_entorno.ps1')
    target.mkdir(parents=True, exist_ok=True)
    checks = {}

    def check(name, passed):
        checks[name] = bool(passed)
        print(f'[{"OK" if passed else "FALLO"}] {name}', flush=True)
        return passed

    original = sha256(args.entrada)
    if args.sha256:
        check('L01 huella esperada', original == args.sha256.upper())
    audio = read_audio(args.entrada)
    check('L01 pista de audio decodificable', audio.get('decodificado_s', 0) > 0)
    if audio['pistas']:
        check('L01 duración coherente', abs(audio['fin_audio_s'] - audio['duracion_contenedor_s']) <= 1)

    before = set(target.iterdir())
    code, events, invalid, stderr, elapsed, memory, timed_out, usage = run_engine(args, target)
    data = [event for _, event in events]
    done = [event for event in data if 'done' in event]
    devices = [event['device'] for event in data if 'device' in event]
    versions = [event['python'] for event in data if 'python' in event]
    attempts = [event for event in data if 'attempt' in event]
    restarts = [index for index, event in enumerate(data) if event.get('restart')]
    final = events[restarts[-1] + 1:] if restarts else events  # solo cuenta el último intento
    progress = [event['progress'] for _, event in final if 'progress' in event]
    texts = [(moment, event) for moment, event in final if 'text' in event]
    discarded = sum('text' in event for event in data) - len(texts)
    check('L02 proceso terminado con código 0', code == 0 and not timed_out)
    check('L02 eventos JSON válidos y sin errores', invalid == 0 and not any('error' in event for event in data))
    check('L02 un único evento de éxito, al final', len(done) == 1 and 'done' in data[-1])
    check(f'L02 dispositivo efectivo {args.dispositivo}', len(done) == 1 and done[0].get('device') == devices[-1] == args.dispositivo)
    check(f'L06 intentos: {args.intentos}', [event['attempt'] for event in attempts] == list(range(1, args.intentos + 1))
          and len(restarts) == args.intentos - 1 and len(done) == 1 and done[0]['attempts'] == args.intentos)
    if args.intentos > 1:
        check('L07 el reinicio pone el progreso a cero', all(data[index]['progress'] == 0 for index in restarts))
    check('L02 el motor informa su versión de Python', len(versions) == 1)
    check('L02 progreso válido y sin retrocesos', bool(progress) and all(0 <= p <= 100 for p in progress) and progress == sorted(progress))
    check('L02 100 % solo con el éxito', [event for event in data if event.get('progress') == 100] == done and len(done) == 1)
    outputs = validate_outputs(check, target, before, done[0]['done'], len(texts), audio['fin_audio_s']) if done else {}
    modules, suspicious = classify_modules(usage.pop('modulos'), args.motor.parent if args.motor else ROOT / '.venv')
    if args.motor and len(attempts) == 1 and attempts[0]['target'] == 'cpu' and args.modo.lower() == 'cpu':
        check('L06 el modo CPU no carga cuBLAS', not any('cublas' in str(path).lower() for path in modules['paquete'] + modules['ajenos']))
    if args.motor:
        check('L05 el motor es un solo proceso', usage['procesos'] == 1)
        check('L05 bibliotecas nativas propias o de Windows', bool(modules['paquete']) and not suspicious)
    if args.comparar and done:
        result = Path(done[0]['done'])
        for ext in ('.md', '.srt', '.txt'):
            previous = list(args.comparar.glob(f'*{ext}'))
            check(f'{ext[1:].upper()} idéntico al de referencia',
                  len(previous) == 1 and previous[0].read_bytes() == result.with_suffix(ext).read_bytes())
    check('L01 original intacto al finalizar', sha256(args.entrada) == original)

    report = dict(resultado='aprobado' if all(checks.values()) else 'fallido', sha256=original,
                  bytes_entrada=args.entrada.stat().st_size, audio=audio, idioma=args.idioma, modo=args.modo,
                  solicitado=next((event['requested'] for event in data if 'requested' in event), None),
                  intentos=[dict(dispositivo=event['target'], hilos=event['threads']) for event in attempts],
                  motivo_reinicio=[data[index]['reason'] for index in restarts], segmentos_descartados=discarded,
                  dispositivo=devices, python_motor=versions[0] if versions else None, codigo_salida=code, tiempo_total_s=round(elapsed, 1),
                  primer_texto_s=round(texts[0][0], 1) if texts else None, segmentos=len(texts),
                  ram_maxima_mib=round(memory / 2**20), limite_superado=timed_out, motor='distribución' if args.motor else 'desarrollo',
                  recursos=usage, modulos=modules, salidas=outputs, validaciones=checks)
    diagnostic = '\n'.join([event['error'] for event in data if 'error' in event] + [stderr.strip()]).strip()
    if diagnostic:
        # Puede contener rutas personales; se conserva solo en local.
        (target / 'errores_motor.log').write_text(diagnostic, encoding='utf-8')
        print(f'El motor informó errores o avisos: revisa {target.name}\\errores_motor.log')
    (target / 'metricas.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({key: value for key, value in report.items() if key not in ('validaciones', 'modulos')}, ensure_ascii=False, indent=2))
    print(f'Validaciones superadas: {sum(checks.values())} de {len(checks)}')
    return 0 if all(checks.values()) else 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
