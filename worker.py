import ctypes
import errno
import gc
import json
import os
import platform
import re
import sys
import time
import uuid
from pathlib import Path

FROZEN = getattr(sys, 'frozen', False)
# En la distribución, __file__ está en la carpeta interna de recursos.
ROOT = Path(__file__).resolve().parent
MODEL_REPO = 'Systran/faster-whisper-medium'
MODEL_REVISION = '08e178d48790749d25932bbc082711ddcfdfbc4f'
# Tamaño y SHA-256 de cada archivo en esa revisión. El motor comprueba el tamaño;
# scripts/preparar_modelo.py comprueba también la huella.
MODEL_FILES = {
    'config.json': (2257, '3622a2ddc41ec0e0fd4e68c13c6830f03b90c38d89aaad184de02c8c642cf807'),
    'model.bin': (1527906378, '9b45e1009dcc4ab601eff815b61d80e60ce3fd8c74c1a14f4a282258286b51ae'),
    'tokenizer.json': (2203239, 'fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab'),
    'vocabulary.txt': (459861, '34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913'),
}
# Códigos estables de los modos. Se aceptan también los textos que enviaban versiones anteriores.
MODES = {'auto': 'auto', 'cpu': 'cpu', 'gpu': 'gpu', 'automático (gpu / cpu)': 'auto', 'gpu nvidia': 'gpu'}
LABELS = {'cpu': 'CPU', 'cuda': 'GPU NVIDIA'}
# Fallos atribuibles a la GPU, por los mensajes de CTranslate2. El orden importa: de lo concreto a lo general.
GPU_FAILURES = (
    (r'Library (cublas|cudnn|cudart|nvrtc)\S* is not found or cannot be loaded', 'gpu_dependencia',
     'Faltan bibliotecas de NVIDIA o no se pueden cargar.'),
    (r'(CUDA|cuBLAS|cuDNN) failed .*(out of memory|ALLOC_FAILED)', 'gpu_memoria',
     'La GPU NVIDIA no tiene memoria suficiente. Cerrar otros programas que la usen puede ayudar.'),
    (r'no CUDA-capable device|not compiled with CUDA', 'gpu_no_disponible', 'No se detectó una GPU NVIDIA compatible.'),
    (r'driver version is insufficient', 'gpu_controlador', 'No se encontró un controlador de NVIDIA compatible.'),
    (r'do not support efficient \S+ computation', 'gpu_calculo', 'La GPU NVIDIA no admite el tipo de cálculo necesario.'),
    (r'(CUDA|cuBLAS|cuDNN) failed with', 'gpu_fallo', 'La GPU NVIDIA falló durante el proceso.'),
)
CONFIRM, SAVE = '--confirmar-guardado', 'guardar'  # opción y respuesta que usa la ventana
handles = []

class Failure(Exception):
    """Fallo identificado. Los códigos que empiezan por gpu_ son los únicos atribuibles a la GPU."""
    def __init__(self, code, message, detail=''):
        super().__init__(message)
        self.code, self.detail = code, detail
        self.gpu = code.startswith('gpu_')

def parse_mode(value):
    mode = MODES.get(value.strip().casefold())
    if not mode:
        raise Failure('modo', f'El modo de procesamiento "{value}" no existe. Usa auto, cpu o gpu.')
    return mode

def physical_cores():
    """Núcleos físicos según Windows, o None si no se pueden consultar."""
    class Entry(ctypes.Structure):
        _fields_ = [('mask', ctypes.c_size_t), ('relation', ctypes.c_uint32), ('data', ctypes.c_uint64 * 2)]
    try:
        query, size = ctypes.windll.kernel32.GetLogicalProcessorInformation, ctypes.c_uint32()
        query(None, ctypes.byref(size))
        entries = (Entry * (size.value // ctypes.sizeof(Entry)))()
        if not query(entries, ctypes.byref(size)):
            return None
        return sum(entry.relation == 0 for entry in entries) or None
    except (AttributeError, OSError):
        return None

def cpu_threads(logical=None, physical=None):
    """Un hilo por núcleo físico, con un máximo de 8 y dejando libre al menos un procesador lógico."""
    logical = logical or os.process_cpu_count() or 1
    physical = physical or physical_cores() or max(1, logical // 2)
    return max(1, min(8, physical, logical - 1))

def classify(error, stage, device, paths=()):
    """Traduce una excepción de carga o transcripción. Solo culpa a la GPU con un mensaje inequívoco."""
    import av
    detail = f'{type(error).__name__}: {error}'
    if isinstance(error, av.error.FFmpegError):
        return Failure('entrada', 'No se pudo leer el audio del archivo. Puede estar dañado o tener un formato no compatible.', detail)
    text = str(error)
    for path in paths:  # una ruta puede contener palabras como «cuda»
        text = text.replace(str(path), '')
    if device == 'cuda' and isinstance(error, (RuntimeError, ValueError)):
        for pattern, code, message in GPU_FAILURES:
            if re.search(pattern, text, re.I):
                return Failure(code, message, detail)
    if isinstance(error, MemoryError) or re.search(r'bad.alloc|failed to allocated? memory|unable to allocate', text, re.I):
        return Failure('memoria', 'El equipo no tiene memoria RAM suficiente. Cierra otros programas y vuelve a intentarlo.', detail)
    if stage == 'carga':
        hint = 'Vuelve a copiar la carpeta completa de Transcriptor local.' if FROZEN else 'Ejecuta scripts\\preparar_entorno.ps1.'
        return Failure('modelo', f'No se pudo cargar el modelo de voz. Puede estar dañado. {hint}', detail)
    return Failure('desconocido', 'La transcripción se detuvo por una causa no identificada. Vuelve a intentarlo o elige otro procesamiento.', detail)

def detect_gpu(ctranslate2):
    """Devuelve None si CUDA puede usarse, o el motivo por el que no."""
    try:
        # La segunda consulta explica por qué el recuento es cero: sin GPU o con un controlador incompatible.
        count = ctranslate2.get_cuda_device_count()
        types = ctranslate2.get_supported_compute_types('cuda')
    except Exception as error:
        failure = classify(error, 'deteccion', 'cuda')
        return failure if failure.gpu else Failure('gpu_deteccion', 'No se pudo comprobar la GPU NVIDIA.', failure.detail)
    if not count:
        return Failure('gpu_no_disponible', 'No se detectó una GPU NVIDIA compatible.')
    if 'int8_float16' not in types:
        return Failure('gpu_calculo', 'La GPU NVIDIA no admite el tipo de cálculo necesario.')

def model_dir():
    # La distribución usa siempre el modelo incluido.
    if FROZEN:
        return ROOT / 'models/faster-whisper-medium'
    # Una ruta relativa parte de la raíz del proyecto, no del directorio de trabajo. Una absoluta se respeta.
    return (ROOT / (os.environ.get('TRANSCRIPTOR_MODEL_DIR') or 'models/faster-whisper-medium')).resolve()

def check_model(folder):
    problems = []
    for name, (size, _) in MODEL_FILES.items():
        path = folder / name
        if not path.is_file():
            problems.append(f'falta {name}')
        elif path.stat().st_size != size:
            problems.append(f'{name} está incompleto o no corresponde a esta versión')
    if problems and FROZEN:
        raise ValueError(f'El modelo de voz de la aplicación no está completo: {"; ".join(problems)}. Vuelve a copiar la carpeta completa de Transcriptor local.')
    if problems:
        raise ValueError(f'El modelo local Medium no está listo en "{folder}": {"; ".join(problems)}. Ejecuta scripts\\preparar_entorno.ps1 y vuelve a intentarlo.')

def add_gpu_libraries():
    # Bibliotecas NVIDIA opcionales: incluidas en la distribución o instaladas con requirements-gpu.txt.
    base = ROOT if FROZEN else Path(sys.prefix) / 'Lib/site-packages'
    for folder in (base / 'nvidia').glob('*/bin'):
        os.environ['PATH'] = str(folder) + os.pathsep + os.environ['PATH']
        handles.append(os.add_dll_directory(str(folder)))

def emit(**data):
    print(json.dumps(data, ensure_ascii=True), flush=True)

def stamp(value, srt=False):
    ms = round(value * 1000)
    sec, ms = divmod(ms, 1000)
    base = f'{sec//3600:02}:{sec%3600//60:02}:{sec%60:02}'
    return f'{base},{ms:03}' if srt else base

class Replaced(OSError):
    """En la ruta ya no está, o no se puede confirmar que esté, el archivo que creó este trabajo."""

class Output:
    """Un archivo de este trabajo. Antes de cada intento de moverlo o borrarlo se comprueba que sigue siendo el suyo."""
    def __init__(self, folder, ext, text):
        self.folder, self.ext = folder, ext
        self.data = text.replace('\n', os.linesep).encode('utf-8')
        self.path = self.identity = None
        self.complete = False

    def temporary(self):
        return self.folder / f'transcriptor_{uuid.uuid4().hex}{self.ext}.tmp'

    def prepare(self):
        self.path, self.complete = None, False
        path = self.temporary()
        with open(path, 'xb') as file:  # 'x' falla si el archivo ya existe
            self.path, self.identity = path, os.fstat(file.fileno())
            file.write(self.data)
        self.complete = True

    def same_content(self, file):
        return file.read(len(self.data) + 1) == self.data

    def mine(self):
        """Compara identificador y contenido sobre el mismo archivo abierto. Si está bloqueado, lanza PermissionError."""
        try:
            with open(self.path, 'rb') as file:
                return os.path.samestat(os.fstat(file.fileno()), self.identity) and (not self.complete or self.same_content(file))
        except FileNotFoundError:
            return False

    def operate(self, action, *args):
        """Un antivirus o un indexador puede retener un instante el archivo. Otro programa puede cambiarlo mientras tanto."""
        for delay in (0.05, 0.2, 0.5, None):
            try:
                if not self.mine():
                    raise Replaced(f'otro programa cambió {self.path}')
                return action(self.path, *args)
            except PermissionError:
                if delay is None:
                    raise
                time.sleep(delay)

    def confirm(self):
        try:
            self.operate(lambda path: None)
        except PermissionError as error:
            raise Replaced(f'no se puede comprobar {self.path}') from error

    def move(self, path):
        """Cambia el nombre sin reemplazar: en Windows, os.rename falla si el destino existe."""
        try:
            self.operate(os.rename, path)
        except PermissionError:
            if os.path.lexists(path):
                raise FileExistsError(path) from None
            raise
        self.path = path
        try:
            # En FAT el identificador puede cambiar con el nombre. Solo se actualiza si el contenido es el propio.
            with open(path, 'rb') as file:
                if self.same_content(file):
                    self.identity = os.fstat(file.fileno())
        except OSError:
            pass  # la comprobación final de publish decide

    def restore(self, leftovers):
        """Deja listo un temporal propio y completo. Lo que ya no es de este trabajo se queda donde está."""
        try:
            if self.path.suffix == '.tmp':
                self.operate(lambda path: None)
            else:
                self.move(self.temporary())
            return
        except Replaced:
            pass
        except OSError:
            leftovers.append(str(self.path))
        self.prepare()

    def discard(self):
        """Borra el archivo propio. Devuelve su ruta si no pudo."""
        try:
            if self.path is not None:
                self.operate(os.remove)
        except (Replaced, FileNotFoundError):
            pass
        except OSError:
            return self.path

def publish(outputs, base):
    """Da a cada archivo su nombre definitivo y confirma que los tres siguen siendo de este trabajo."""
    for output in outputs:
        output.move(Path(str(base) + output.ext))
    for output in outputs:
        output.confirm()

def save_set(contents, target, name, leftovers):
    """Guarda los tres formatos con un nombre común sin reemplazar ni borrar archivos ajenos.

    Son tres cambios de nombre, no una operación atómica. Si uno falla se retira lo ya publicado, y lo que no se pueda
    retirar se anota en leftovers.
    """
    outputs = [Output(target, ext, text) for ext, text in contents.items()]
    base, n = target / name, 2
    try:
        for output in outputs:
            output.prepare()
        for _ in range(10):  # límite por si otro programa cambia sin parar los archivos
            while any(os.path.lexists(str(base) + ext) for ext in contents):
                base, n = target / f'{name}_{n}', n + 1
            try:
                publish(outputs, base)
                return base
            except (FileExistsError, Replaced):
                # Otro trabajo ocupó un nombre o cambió un archivo: se rehace el conjunto con contenido propio.
                for output in outputs:
                    output.restore(leftovers)
        raise Replaced('otro programa cambia continuamente los archivos')
    except BaseException:
        leftovers += [str(left) for left in (output.discard() for output in outputs) if left]
        raise

def export(rows, source, target, leftovers=None):
    """Escribe MD, TXT y SRT y devuelve la ruta del MD. En leftovers anota los archivos propios que no pudo retirar."""
    leftovers = [] if leftovers is None else leftovers
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    groups, group = [], []
    for row in rows:
        if group and (row['start']-group[0]['start'] >= 35 or row['start']-group[-1]['end'] > 3):
            groups.append(group)
            group = []
        group.append(row)
    if group:
        groups.append(group)
    md = '# Transcripción\n\nArchivo: `' + Path(source).name + '`\n\n> Transcripción automática. Revisa nombres propios, siglas y términos técnicos. Las voces no están identificadas.\n\n'
    md += '\n\n'.join(f"**[{stamp(g[0]['start'])}]** " + ' '.join(r['text'] for r in g) for g in groups)
    contents = {
        '.md': md+'\n',
        '.txt': '\n\n'.join(' '.join(r['text'] for r in g) for g in groups)+'\n',
        '.srt': '\n\n'.join(f"{i}\n{stamp(r['start'], True)} --> {stamp(r['end'], True)}\n{r['text']}" for i,r in enumerate(rows,1))+'\n',
    }
    return str(save_set(contents, target, Path(source).stem + '_transcripcion', leftovers)) + '.md'

def check_target(target):
    """Comprueba que se puede escribir en el destino antes de empezar un trabajo largo. Crea la carpeta si no existe."""
    try:
        target = Path(target)
        target.mkdir(parents=True, exist_ok=True)
        # O_TEMPORARY hace que Windows borre este mismo archivo al cerrarlo, sin volver a buscarlo por su nombre.
        test = os.open(target / f'transcriptor_{uuid.uuid4().hex}.tmp', os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_BINARY | os.O_TEMPORARY)
        try:
            os.write(test, bytes(65536))
        finally:
            os.close(test)
    except OSError as error:
        reason = 'El disco está lleno.' if error.errno == errno.ENOSPC else 'La carpeta no existe, no se puede crear o no tienes permiso para escribir en ella.'
        raise Failure('destino', f'No se puede guardar en la carpeta elegida. {reason} Elige otra carpeta.', f'{type(error).__name__}: {error}') from error

def wait_for_permission():
    """Pide a la ventana permiso para guardar. Ella decide si antes hubo una cancelación, y desde aquí ya no interrumpe."""
    emit(phase='guardado', saving=True, status='Guardando los resultados…')
    if sys.stdin is None or sys.stdin.readline().strip() != SAVE:
        raise Failure('cancelado', 'La transcripción se canceló antes de guardar. No se generaron archivos.')

def transcribe(WhisperModel, model_path, source, language, device, threads, note):
    """Un intento completo en un dispositivo. No guarda nada: devuelve los segmentos o lanza Failure."""
    stage = 'carga'
    try:
        model = WhisperModel(str(model_path), device=device, compute_type='int8_float16' if device == 'cuda' else 'int8', local_files_only=True, cpu_threads=threads)
        stage = 'transcripcion'
        emit(phase='analisis')
        segments, info = model.transcribe(source, language=None if language == 'auto' else language, beam_size=5, vad_filter=True)
        rows, progress = [], 0
        for s in segments:
            if not rows:
                # El primer segmento confirma que el dispositivo funciona.
                emit(phase='transcripcion', status=f'Transcribiendo · {LABELS[device]} · idioma {info.language}{note}', device=device, language=info.language)
            row = dict(start=s.start, end=s.end, text=s.text.strip())
            rows.append(row)
            event = dict(text=f'[{stamp(s.start)}] {row["text"]}')
            if info.duration:  # sin duración no hay avance que estimar
                progress = event['progress'] = max(progress, min(99, s.end/info.duration*100))
            emit(**event)
    except Exception as error:
        raise classify(error, stage, device, (model_path, source)) from error
    if not rows:
        raise Failure('sin_voz', 'No se detectó voz en el archivo. No se generaron archivos.')
    return rows

def run():
    arguments = sys.argv[1:]
    confirm = arguments[4:] == [CONFIRM]
    if len(arguments) != 4 and not confirm:
        raise Failure('uso', 'Este programa es el motor interno. Abre TranscriptorLocal.exe para transcribir.')
    source, target, language, mode = arguments[:4]
    requested = parse_mode(mode)
    emit(phase='preparacion', status='Comprobando el archivo y la carpeta…', requested=requested, python=platform.python_version())
    os.environ['HF_HUB_OFFLINE'] = '1'
    if requested != 'cpu':
        add_gpu_libraries()
    try:
        import av
        import ctranslate2
        from faster_whisper import WhisperModel
    except (ImportError, OSError) as error:
        hint = 'Vuelve a copiar la carpeta completa de Transcriptor local.' if FROZEN else 'Ejecuta scripts\\preparar_entorno.ps1.'
        raise Failure('componente', f'Falta un componente de la aplicación. {hint}', f'{type(error).__name__}: {error}') from error
    try:
        with av.open(source) as container:
            if not container.streams.audio:
                raise Failure('sin_audio', 'El archivo no contiene una pista de audio.')
    except av.error.FFmpegError as error:
        raise classify(error, 'entrada', 'cpu') from error
    model_path = model_dir()
    try:
        check_model(model_path)
    except ValueError as error:
        raise Failure('modelo', str(error)) from error
    check_target(target)

    threads, device, attempt, note = cpu_threads(), 'cpu', 1, ''
    if requested != 'cpu':
        problem = detect_gpu(ctranslate2)
        if problem and requested == 'gpu':
            raise problem
        if problem:
            note = f' · {problem}'
        else:
            device = 'cuda'
    # Único lugar que reintenta: como máximo una vez, solo en Automático y solo por un fallo de GPU.
    while True:
        emit(phase='carga', status=f'Cargando el modelo local · {LABELS[device]}…{note}', attempt=attempt, target=device, threads=threads, note=note.removeprefix(' · '))
        try:
            rows = transcribe(WhisperModel, model_path, source, language, device, threads, note)
            break
        except Failure as error:
            failure = Failure(error.code, str(error), error.detail)  # sin la traza, que retiene el modelo
        if not (requested == 'auto' and device == 'cuda' and failure.gpu):
            raise failure
        gc.collect()  # libera el modelo de la GPU antes de cargar el de CPU
        device, attempt, note = 'cpu', attempt + 1, f' · Se cambió a CPU: {str(failure).split(". ")[0].rstrip(".")}.'
        emit(status=f'{failure} Se vuelve a empezar desde el principio con CPU.', phase='cambio_cpu', restart=True, progress=0,
             reason=failure.code, detail=failure.detail)
    if confirm:
        wait_for_permission()
    leftovers = []
    try:
        result = export(rows, source, target, leftovers)
    except OSError as error:
        if isinstance(error, Replaced):
            reason = 'Otro programa está cambiando los archivos de esa carpeta. Elige otra y vuelve a intentarlo.'
        elif error.errno == errno.ENOSPC:
            reason = 'El disco está lleno.'
        else:
            reason = 'Comprueba que la carpeta existe y que tienes permiso para escribir en ella.'
        raise Failure('guardado', f'No se pudieron guardar los resultados. {reason}{describe(leftovers)}', f'{type(error).__name__}: {error}') from error
    files = {ext: str(Path(result).with_name(Path(result).name.removesuffix('.md') + '.' + ext)) for ext in ('txt', 'md', 'srt')}
    emit(phase='terminado', done=result, files=files, progress=100, device=device, attempts=attempt, leftovers=leftovers, note=note.removeprefix(' · '),
         status=f'Transcripción terminada con {LABELS[device]}. Se guardaron MD, TXT y SRT.{note}{describe(leftovers)}')

def describe(leftovers):
    return f' Pueden quedar archivos incompletos de este intento. Revísalos antes de borrarlos: {", ".join(leftovers)}.' if leftovers else ''

def main():
    """Ejecuta un trabajo y comunica como máximo un error. Devuelve el código de salida."""
    try:
        run()
        return 0
    except Failure as error:
        failure = error
    except Exception as error:
        failure = Failure('desconocido', 'Ocurrió un error no identificado. Vuelve a intentarlo.', f'{type(error).__name__}: {error}')
    event = dict(error=str(failure), code=failure.code)
    if failure.detail:
        event['detail'] = failure.detail
    if failure.gpu:
        event['retry'] = 'cpu'  # la ventana puede ofrecer CPU; el motor no lo hace por su cuenta
    emit(**event)
    return 1

if __name__ == '__main__':
    sys.exit(main())
