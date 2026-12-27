"""P04 y D06: maneja con el teclado la ventana de TranscriptorLocal.exe compilada.

Usa un audio de unos 60 s SIN contenido privado si se piden capturas. La vista previa no se lee: solo se
cuentan píxeles. Mientras dura, no uses el teclado: la prueba se detiene si la ventana pierde el foco.
"""
import argparse
import atexit
import ctypes
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from integracion_local import children, clean_environment, loaded_modules

user, gdi = ctypes.WinDLL('user32', use_last_error=True), ctypes.WinDLL('gdi32')
user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
WindowCallback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user.GetForegroundWindow.restype = wintypes.HWND
for name in ('GetWindowDC', 'ReleaseDC'):
    getattr(user, name).restype = wintypes.HDC
user.GetWindowDC.argtypes = [wintypes.HWND]
user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
gdi.CreateCompatibleDC.restype = gdi.CreateCompatibleBitmap.restype = gdi.SelectObject.restype = wintypes.HANDLE
gdi.CreateCompatibleDC.argtypes = gdi.DeleteDC.argtypes = [wintypes.HDC]
gdi.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HANDLE]
gdi.DeleteObject.argtypes = [wintypes.HANDLE]
gdi.GetDIBits.argtypes = [wintypes.HDC, wintypes.HANDLE, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
TAB, ENTER, SPACE, DOWN, SHIFT, CONTROL, ALT = 0x09, 0x0D, 0x20, 0x28, 0x10, 0x11, 0x12


class KeyInput(ctypes.Structure):
    _fields_ = [('vk', wintypes.WORD), ('scan', wintypes.WORD), ('flags', wintypes.DWORD),
                ('time', wintypes.DWORD), ('extra', ctypes.c_size_t)]


class InputUnion(ctypes.Union):
    _fields_ = [('key', KeyInput), ('size', ctypes.c_byte * 32)]


class Input(ctypes.Structure):
    _fields_ = [('type', wintypes.DWORD), ('data', InputUnion)]


def windows(pid=None):
    """Ventanas visibles: (identificador, pid, título, clase)."""
    found = []

    def visit(handle, _):
        if user.IsWindowVisible(handle):
            owner, title, kind = wintypes.DWORD(), ctypes.create_unicode_buffer(512), ctypes.create_unicode_buffer(256)
            user.GetWindowThreadProcessId(handle, ctypes.byref(owner))
            user.GetWindowTextW(handle, title, 512)
            user.GetClassNameW(handle, kind, 256)
            if pid is None or owner.value == pid:
                found.append((handle, owner.value, title.value, kind.value))
        return True

    user.EnumWindows(WindowCallback(visit), 0)
    return found


def wait(condition, limit):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if value := condition():
            return value
        time.sleep(0.1)
    return condition()


def send(vk=0, char=0, up=False):
    flags = (2 if up else 0) | (4 if char else 0)
    event = Input(1, InputUnion(key=KeyInput(vk, char, flags, 0, 0)))
    user.SendInput(1, ctypes.byref(event), ctypes.sizeof(Input))


class Keyboard:
    def __init__(self, pid):
        self.pid = pid

    def focused(self):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(user.GetForegroundWindow(), ctypes.byref(owner))
        return owner.value == self.pid

    def activate(self, handle):
        def attempt():
            if user.GetForegroundWindow() == handle:
                return True
            send(ALT)  # Windows solo cede el primer plano tras una entrada de teclado
            user.SetForegroundWindow(wintypes.HWND(handle))
            send(ALT, up=True)
            time.sleep(0.2)
            return user.GetForegroundWindow() == handle
        if not wait(attempt, 10):
            raise SystemExit('No se pudo activar la ventana; prueba no concluyente.')

    def press(self, vk, modifier=0):
        if not self.focused():
            raise SystemExit('La ventana perdió el foco; prueba no concluyente.')
        if modifier:
            send(modifier)
        send(vk)
        send(vk, up=True)
        if modifier:
            send(modifier, up=True)
        time.sleep(0.12)

    def write(self, text):
        self.press(ord('A'), CONTROL)
        for char in text:
            if not self.focused():
                raise SystemExit('La ventana perdió el foco; prueba no concluyente.')
            send(char=ord(char))
            send(char=ord(char), up=True)
            time.sleep(0.005)
        time.sleep(0.3)


def capture(handle):
    """Imagen de la ventana como matriz RGB, sin pasar por disco."""
    rect = wintypes.RECT()
    user.GetWindowRect(wintypes.HWND(handle), ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    screen = user.GetWindowDC(handle)
    memory, bitmap = gdi.CreateCompatibleDC(screen), gdi.CreateCompatibleBitmap(screen, width, height)
    previous = gdi.SelectObject(memory, bitmap)
    user.PrintWindow(handle, memory, 2)
    header = np.zeros(1, dtype=[('size', 'u4'), ('w', 'i4'), ('h', 'i4'), ('planes', 'u2'), ('bits', 'u2'), ('rest', 'u4', 6)])
    header['size'], header['w'], header['h'], header['planes'], header['bits'] = 40, width, -height, 1, 32
    pixels = np.zeros((height, width, 4), dtype='u1')
    gdi.SelectObject(memory, previous)
    gdi.GetDIBits(memory, bitmap, 0, height, pixels.ctypes.data, header.ctypes.data, 0)
    gdi.DeleteObject(bitmap)
    gdi.DeleteDC(memory)
    user.ReleaseDC(handle, screen)
    return pixels[:, :, 2::-1]


def right_side(handle, top, bottom):
    """Franja de la columna derecha, entre dos fracciones de la altura."""
    image = capture(handle).astype(int)
    height, width = image.shape[:2]
    return image[int(height * top):int(height * bottom), int(width * 0.38):int(width * 0.95)]


def preview_ink(handle):
    """Píxeles oscuros en la parte superior de la vista previa, por encima del texto de ayuda centrado."""
    return int((right_side(handle, 0.40, 0.56).max(axis=2) < 110).sum())


def progress(handle):
    """Fracción de la barra pintada en verde."""
    area = right_side(handle, 0.12, 0.40)
    green, empty = ((abs(area - np.array(color)).sum(axis=2) < 12).sum(axis=1) for color in ((0x17, 0x67, 0x50), (0xdc, 0xe3, 0xde)))
    row = (green + empty).argmax()
    return green[row] / max(1, green[row] + empty[row])


def save_png(handle, path):
    import struct
    import zlib
    image = capture(handle)
    height, width = image.shape[:2]
    raw = b''.join(b'\0' + row.tobytes() for row in image)
    chunk = lambda kind, data: struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
                     + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


MODES = ('auto', 'cpu', 'gpu')  # en el orden del selector


def uses_cublas(pids):
    return any(path.name.lower() == 'cublas64_12.dll' for pid in pids for path in loaded_modules(pid))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--paquete', type=Path, required=True, help='carpeta TranscriptorLocal distribuida')
    parser.add_argument('--entrada', type=Path, required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--destino', type=Path, help='carpeta nueva o vacía que se escribe en la ventana')
    group.add_argument('--perfil', type=Path, help='perfil de usuario ficticio, nuevo o vacío: comprueba el destino propuesto')
    parser.add_argument('--modo', choices=MODES, default='cpu')
    parser.add_argument('--sin-cublas', action='store_true', help='el paquete es una copia sin _internal/nvidia: comprueba el cambio a CPU')
    parser.add_argument('--repetir', action='store_true', help='transcribe dos veces el mismo archivo y comprueba la numeración')
    parser.add_argument('--capturas', type=Path, help='guarda imágenes de la ventana; solo con audio no privado')
    parser.add_argument('--limite', type=float, default=300)
    args = parser.parse_args()
    package, folder, env = args.paquete.resolve(), (args.destino or args.perfil).resolve(), clean_environment()
    if folder.exists() and any(folder.iterdir()):
        parser.error('la carpeta indicada debe ser nueva o estar vacía')
    if args.sin_cublas and ((package / '_internal/nvidia').exists() or args.modo == 'cpu'):
        parser.error('--sin-cublas necesita una copia sin _internal/nvidia y el modo auto o gpu')
    folder.mkdir(parents=True, exist_ok=True)
    target = folder if args.destino else folder / 'Transcripciones'
    if args.perfil:
        env['USERPROFILE'] = str(folder)
    local = tempfile.TemporaryDirectory(prefix='transcriptor diagnóstico ')
    atexit.register(local.cleanup)
    env['LOCALAPPDATA'] = local.name  # sin mezclarse con el diagnóstico del usuario
    if args.capturas:
        args.capturas.mkdir(parents=True, exist_ok=True)
    expects_gpu = args.modo != 'cpu' and not args.sin_cublas
    results = []

    def check(name, passed):
        results.append(bool(passed))
        print(f'[{"OK" if passed else "FALLO"}] {name}', flush=True)
        return passed

    def shot(name, handle=None):
        if args.capturas:
            save_png(handle or main_window, args.capturas / f'{name}.png')

    before = {item[0] for item in windows()}
    app = subprocess.Popen([str(package / 'TranscriptorLocal.exe')], cwd=folder.parent, env=env)
    # «Abrir texto» puede dejar abierto un editor que también es hijo de la ventana.
    engines = lambda: children(app.pid, only='MotorTranscripcion.exe')
    files = lambda: list(target.glob('*'))
    dialogs = lambda: [w for w in windows(app.pid) if w[3] == '#32770']
    offers = lambda: [w for w in windows(app.pid) if w[2] == 'GPU NVIDIA no disponible']

    def state():
        """Título de la ventana, que incluye el estado."""
        return next((w[2] for w in windows(app.pid) if w[0] == main_window), '')

    def diagnostics():
        path = Path(local.name) / 'Transcriptor local/diagnostico.txt'
        return path.read_text(encoding='utf-8') if path.exists() else ''

    def button(steps, modifier=0):
        """Se desplaza con el tabulador y pulsa."""
        keys.activate(main_window)
        for _ in range(steps):
            keys.press(TAB, modifier)
        keys.press(SPACE)

    def to_start(steps):
        """Vuelve de las acciones de resultado a Transcribir."""
        keys.activate(main_window)
        for _ in range(steps):
            keys.press(TAB, SHIFT)

    def cancel_now(name):
        button(1)
        check(f'cancelar {name} detiene el motor', wait(lambda: not engines(), 15))
        time.sleep(1.5)
        check(f'cancelar {name} no deja archivos, diálogos ni otro intento', not files() and not engines() and not dialogs() and not offers())

    try:
        found = wait(lambda: [w for w in windows(app.pid) if w[2] == 'Transcriptor local'], 60)
        if not check('el ejecutable abre una ventana', len(found) == 1):
            return 1
        main_window, keys = found[0][0], Keyboard(app.pid)
        time.sleep(1)
        shot('1 inicio')
        check('no arranca el motor ni otra instancia al abrir', not children(app.pid))

        # Origen mediante el selector de archivos; destino escrito en su campo.
        button(0)  # el foco inicial está en «Elegir archivo…»
        dialog = wait(dialogs, 15)
        if check('se abre el selector de archivos', dialog):
            keys.activate(dialog[0][0])
            time.sleep(0.7)
            keys.write(str(args.entrada.resolve()))
            keys.press(ENTER)
            check('el selector acepta el archivo', wait(lambda: not dialogs(), 15))
        keys.activate(main_window)
        for _ in range(4):  # de Transcribir a la carpeta
            keys.press(TAB, SHIFT)
        if args.destino:
            keys.write(str(target))
        for _ in range(3):  # botón de carpeta, idioma, procesamiento
            keys.press(TAB)
        if args.modo != 'auto':
            for key in (DOWN, *[DOWN] * MODES.index(args.modo), ENTER):
                keys.press(key)
        keys.activate(main_window)
        keys.press(TAB)
        shot('2 opciones')

        # Primer intento: se cancela.
        keys.press(SPACE)
        running = wait(engines, 15)
        if not running and 'numero=4551' in diagnostics():
            print('Windows bloqueó el motor (4551). Estado de la ventana:', state())
            check('la ventana muestra el bloqueo', state().startswith('Windows bloqueó el motor de transcripción'))
            shot('3 bloqueo real')
            user.PostMessageW(wintypes.HWND(main_window), 0x0010, 0, 0)
            check('la ventana se cierra', wait(lambda: app.poll() is not None, 20))
            print('PRUEBA INCOMPLETA: no hubo transcripción desde el paquete.')
            return 2
        check('la ventana lanza un solo motor', len(running) == 1)
        if args.modo == 'cpu':
            check('la vista previa muestra texto', wait(lambda: preview_ink(main_window) > 200, args.limite))
            check('CPU no carga cuBLAS', not uses_cublas(running))
            extra = [w for w in windows() if w[0] not in before and w[1] in (app.pid, *running) and w[0] != main_window]
            consoles = [w for w in windows() if w[0] not in before and w[3] in ('ConsoleWindowClass', 'CASCADIA_HOSTING_WINDOW_CLASS')]
            check('sin consolas ni ventanas adicionales', not extra and not consoles)
            check('el motor sigue activo antes de cancelar', engines())
            cancel_now('con texto visible')
        elif expects_gpu:
            time.sleep(1)
            cancel_now('durante la carga')
        elif args.modo == 'auto':
            check('intenta la GPU y cambia a CPU', wait(lambda: 'cambio_cpu motivo=gpu_dependencia' in diagnostics(), 120))
            check('anuncia que carga el modelo otra vez', wait(lambda: state().startswith('Cargando'), 10))
            shot('3 cambio a CPU')
            check('sigue siendo el mismo motor', engines() == running)
            cancel_now('durante el cambio a CPU')
        else:
            check('ofrece CPU', wait(offers, 120))
            check('el motor terminó antes de ofrecer CPU', not engines() and not files())
            time.sleep(0.5)
            shot('3 ofrecimiento', offers()[0][0])
            keys.activate(offers()[0][0])
            keys.press(TAB)
            keys.press(SPACE)
            check('rechazar cierra el diálogo', wait(lambda: not offers(), 10))
            time.sleep(1.5)
            check('rechazar no inicia CPU ni crea archivos', not engines() and not files())
            button(0)
            check('vuelve a ofrecer CPU', wait(offers, 120))
            time.sleep(0.5)
            keys.activate(offers()[0][0])
            keys.press(ENTER)
            check('aceptar inicia un solo motor', len(wait(engines, 15)) == 1)
            cancel_now('tras aceptar CPU')
        shot('4 cancelado')

        # Segundo intento: hasta el final.
        button(1, SHIFT)
        if args.modo == 'gpu' and args.sin_cublas:
            check('ofrece CPU de nuevo', wait(offers, 120))
            time.sleep(0.5)
            keys.activate(offers()[0][0])
            keys.press(ENTER)
        running = wait(engines, 15)
        check('se puede reintentar', len(running) == 1)
        time.sleep(0.5)
        check('la vista previa empieza limpia', preview_ink(main_window) < 50)
        cublas = [False]

        def finished():
            cublas[0] = cublas[0] or uses_cublas(running)
            return not engines()
        check('el reintento termina', wait(finished, args.limite))
        check('usa la GPU con cuBLAS del paquete' if expects_gpu else 'termina sin cuBLAS', cublas[0] == expects_gpu)
        time.sleep(1)
        check('tres archivos guardados', sorted(path.suffix for path in files()) == ['.md', '.srt', '.txt'])
        check('la vista previa muestra texto al terminar', preview_ink(main_window) > 200)
        check('barra completa', progress(main_window) > 0.99)
        check('el título anuncia el final', state().startswith('100 % · Transcripción terminada'))
        shot('5 terminado')
        saved = 3
        if args.repetir:
            before_repeat = {path: path.read_bytes() for path in files()}
            to_start(2)
            if args.modo == 'gpu' and args.sin_cublas:
                parser.error('--repetir no contempla el diálogo de CPU')
            keys.press(SPACE)
            running = wait(engines, 15)
            check('repetir lanza un solo motor', len(running) == 1)
            check('la repetición termina', wait(lambda: not engines(), args.limite))
            time.sleep(1)
            stem, saved = f'{args.entrada.stem}_transcripcion', 6
            check('la repetición numera el conjunto completo', sorted(path.name for path in files()) == sorted(
                stem + number + ext for number in ('', '_2') for ext in ('.md', '.srt', '.txt')))
            check('el primer conjunto no cambia', all(path.read_bytes() == data for path, data in before_repeat.items()))
            check('barra completa tras repetir', progress(main_window) > 0.99)
            shot('6 repetido')
            # Archivo inexistente después de un éxito, corrección y reintento.
            before_repeat = {path: path.read_bytes() for path in files()}
            to_start(8)  # de «Abrir texto» al campo del archivo
            for number, path in enumerate((folder.parent / 'no existe.wav', args.entrada.resolve())):
                keys.write(str(path))
                if number:
                    shot('8 archivo corregido')
                for _ in range(6):
                    keys.press(TAB)
                keys.press(SPACE)
                if not number:
                    check('archivo inexistente: la ventana lo rechaza', wait(lambda: 'resultado=origen' in diagnostics(), 10))
                    time.sleep(1)
                    check('archivo inexistente: no inicia el motor y vacía la vista previa', not engines() and preview_ink(main_window) < 50 and progress(main_window) == 0)
                    shot('7 validación fallida tras un éxito')
            check('el reintento tras corregir lanza un solo motor', len(wait(engines, 15)) == 1)
            check('el reintento tras corregir termina', wait(lambda: not engines(), args.limite))
            time.sleep(1)
            saved = 9
            check('los seis archivos anteriores no cambian y hay tres nuevos', len(files()) == 9 and all(path.read_bytes() == data for path, data in before_repeat.items()))
            shot('9 reintento terminado')

        if args.modo == 'cpu':
            # Al terminar, el foco pasa a «Abrir texto». El siguiente botón es «Abrir carpeta».
            for steps, action, expected in ((0, 'Abrir texto', args.entrada.stem.lower()), (1, 'Abrir carpeta', target.name.lower())):
                known = {w[0] for w in windows()}
                button(steps)
                opened = wait(lambda: [w for w in windows() if w[0] != main_window and expected in w[2].lower()
                                       and (w[0] not in known or w[0] == user.GetForegroundWindow())], 20)
                check(f'{action} muestra el resultado', opened)
                time.sleep(1)
            to_start(3)
        else:
            to_start(2)

        # Cerrar durante otra transcripción.
        keys.press(SPACE)
        if args.modo == 'gpu' and args.sin_cublas:
            check('ofrece CPU por tercera vez', wait(offers, 120))
            time.sleep(0.5)
            keys.activate(offers()[0][0])
            keys.press(ENTER)
        check('admite otra transcripción', wait(engines, 15))
        user.PostMessageW(wintypes.HWND(main_window), 0x0010, 0, 0)
        dialog = wait(dialogs, 15)
        if check('pide confirmación al cerrar en curso', dialog):
            keys.activate(dialog[0][0])
            keys.press(ENTER)
        check('la ventana se cierra', wait(lambda: app.poll() is not None, 20))
        check('sin procesos huérfanos al cerrar', wait(lambda: not engines(), 10))
        check('los resultados anteriores se conservan', len(files()) == saved)
    finally:
        if app.poll() is None:
            for pid in engines():
                subprocess.run(['taskkill', '/F', '/PID', str(pid)], capture_output=True)
            app.kill()
    print(f'Validaciones superadas: {sum(results)} de {len(results)}')
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
