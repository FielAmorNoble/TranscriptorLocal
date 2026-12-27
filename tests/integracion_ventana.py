"""Comprueba con el motor real que la ventana lo invoca, termina y cancela sin procesos huérfanos.

No muestra la vista previa: solo informa de cantidades y estados.
"""
import argparse
import atexit
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]
import app
from integracion_local import children
from integracion_paquete_ventana import save_png


def wait(root, condition, limit):
    end = time.monotonic() + limit
    while not condition() and time.monotonic() < end:
        root.update()
        time.sleep(0.02)
    return condition()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--entrada', type=Path, required=True, help='audio breve con voz (unos 60 s)')
    parser.add_argument('--destino', type=Path, required=True, help='carpeta nueva o vacía')
    parser.add_argument('--modo', choices=tuple(app.MODES.values()), default='cpu')
    parser.add_argument('--motor', type=Path, help='usa este MotorTranscripcion.exe en lugar de worker.py')
    parser.add_argument('--sin-cublas', action='store_true', help='el motor es de una copia sin _internal/nvidia')
    parser.add_argument('--fallo-gpu', action='store_true', help='motor de desarrollo con modelo y GPU reales y un error de memoria inyectado a mitad')
    parser.add_argument('--capturas', type=Path, help='guarda imágenes; solo con audio no privado')
    parser.add_argument('--limite', type=float, default=600)
    args = parser.parse_args()
    if args.destino.exists() and any(args.destino.iterdir()):
        parser.error('la carpeta de destino debe ser nueva o estar vacía')
    if args.fallo_gpu and (args.motor or args.modo == 'cpu'):
        parser.error('--fallo-gpu usa el motor de desarrollo y el modo auto o gpu')
    if args.sin_cublas and (not args.motor or args.modo == 'cpu' or (args.motor.parent / '_internal/nvidia').exists()):
        parser.error('--sin-cublas necesita --motor de una copia sin _internal/nvidia y el modo auto o gpu')
    args.destino.mkdir(parents=True, exist_ok=True)
    simulated = [str(app.RUNTIME), '-B', '-u', str(app.HERE / 'tests/motor_simulado.py'), 'real_memoria_mitad']
    args.sin_cublas |= args.fallo_gpu  # ambos casos terminan en CPU
    local = tempfile.TemporaryDirectory(prefix='transcriptor diagnóstico ')
    atexit.register(local.cleanup)
    os.environ['LOCALAPPDATA'] = local.name  # sin mezclarse con el diagnóstico del usuario
    app.enable_dpi()
    results, launched = [], []
    device = 'cpu' if args.modo == 'cpu' or args.sin_cublas else 'cuda'

    def check(name, passed):
        results.append(bool(passed))
        print(f'[{"OK" if passed else "FALLO"}] {name}', flush=True)

    def preview():
        return window.preview.get('1.0', 'end').strip()

    def shot(name):
        if args.capturas:
            args.capturas.mkdir(parents=True, exist_ok=True)
            root.update()
            time.sleep(0.4)
            root.update()
            save_png(int(root.wm_frame(), 16), args.capturas / f'{name}.png')

    def settle(seconds=1.5):
        end = time.monotonic() + seconds
        wait(root, lambda: time.monotonic() > end, seconds + 1)

    def offered():
        offer = getattr(window, 'offer', None)
        return offer if offer and offer[0].winfo_exists() else None

    def cancel(name):
        engines = [window.process.pid, *children(window.process.pid)]
        count = len(launched)
        window.cancel()
        check(f'cancelar {name}: la ventana queda lista', wait(root, lambda: window.process is None, 15))
        settle()
        check(f'cancelar {name}: sin huérfanos, archivos, diálogos ni otro intento',
              not alive(engines) and not any(args.destino.iterdir()) and not offered() and len(launched) == count)

    def message():
        return ' | '.join((window.status.get(), window.task.get(), window.detail.get('1.0', 'end').strip()))

    root = app.tk.Tk()
    window = app.App(root)
    window.destination.set(str(args.destino.resolve()))
    shot('1 inicio')
    window.source.set(str(args.entrada.resolve()))
    window.mode.set(next(label for label, code in app.MODES.items() if code == args.modo))
    statuses, percents = [], []
    window.task.trace_add('write', lambda *_: statuses.append(window.task.get()))
    window.percent.trace_add('write', lambda *_: percents.append(window.percent.get()))
    real = app.subprocess.Popen

    def popen(command, **options):
        launched.append(command)
        return real(command, **options)
    engine = simulated if args.fallo_gpu else [str(args.motor.resolve())] if args.motor else app.ENGINE
    with mock.patch.object(app.messagebox, 'showerror') as error, mock.patch.object(app, 'ENGINE', engine), \
            mock.patch.object(app.subprocess, 'Popen', side_effect=popen):
        shot('2 archivo seleccionado')
        window.start()
        if args.sin_cublas and args.modo == 'gpu':
            check('ofrece CPU', wait(root, offered, 120))
            check('el motor terminó antes de ofrecerla', window.process is None and len(launched) == 1 and not any(args.destino.iterdir()))
            shot('3 ofrecimiento')
            offered()[0].event_generate('<Escape>')
            settle()
            check('rechazar no inicia CPU', not offered() and window.process is None and len(launched) == 1)
            window.start()
            check('vuelve a ofrecer CPU', wait(root, offered, 120))
            offered()[1].invoke()
            check('aceptar conserva archivo, destino e idioma y pide CPU',
                  launched[-1][-5:-2] == launched[0][-5:-2] and (launched[0][-2], launched[-1][-2]) == ('gpu', 'cpu'))
            cancel('tras aceptar CPU')
        elif args.sin_cublas:
            check('anuncia el cambio a CPU', wait(root, lambda: 'Se cambió a CPU' in message(), 120))
            check('la vista previa y la barra vuelven al principio', not preview() and not window.percent.get() and window.busy)
            shot('3 cambio a CPU')
            cancel('durante el cambio a CPU')
        else:
            check('la vista previa recibe texto', wait(root, preview, args.limite))
            check('muestra el dispositivo confirmado', f'usando {app_label(device)}' in statuses[-1])
            check('muestra un porcentaje estimado', wait(root, lambda: window.percent.get() and window.progress['value'] < 100, 30))
            wait(root, lambda: window.progress['value'] > 35 or window.process is None, 30 if args.capturas else 0)
            shot('3 transcribiendo')
            check('el motor está activo antes de cancelar', window.process is not None)
            cancel('con texto visible')
        shot('4 cancelado')
        # Reintentar hasta el final.
        window.start()
        check('la vista previa se limpia al reintentar', not preview())
        if args.sin_cublas and args.modo == 'gpu':
            check('ofrece CPU otra vez', wait(root, offered, 120))
            offered()[1].invoke()
        window.mode.set('CPU' if args.modo != 'cpu' else 'GPU NVIDIA')  # no debe afectar al trabajo en marcha
        check('el reintento termina', wait(root, lambda: window.process is None, args.limite))
        check('barra al 100 %, resultado disponible y botón activo', window.progress['value'] == 100
              and window.files and str(window.text_button['state']) == str(window.folder_button['state']) == 'normal')
        check('el estado final indica el dispositivo', 'Transcripción terminada' in message() and f'usando {app_label(device)}' in message())
        check('el 100 % solo aparece al final', percents.count('100 %') == 1 and percents[-1] == '100 %')
        check('tres archivos guardados', sorted(p.suffix for p in args.destino.iterdir()) == ['.md', '.srt', '.txt'])
        check('sin diálogos de error', not error.called)
        shot('5 terminado')
        if not (args.sin_cublas and args.modo == 'gpu'):
            # Repetir el mismo archivo: conjunto numerado y el anterior sin cambios.
            previous = {path: path.read_bytes() for path in args.destino.iterdir()}
            window.start()
            check('la repetición termina', wait(root, lambda: window.process is None, args.limite) and window.files)
            stem = f'{args.entrada.stem}_transcripcion'
            check('la repetición numera el conjunto completo', sorted(path.name for path in args.destino.iterdir()) == sorted(
                stem + number + ext for number in ('', '_2') for ext in ('.md', '.srt', '.txt')))
            check('el primer conjunto no cambia', all(path.read_bytes() == data for path, data in previous.items()))
            check('sin diálogos de error al repetir', not error.called)
            with mock.patch.object(app.os, 'startfile') as opened:
                window.open_text()
            check('Abrir texto usa el conjunto nuevo', Path(opened.call_args.args[0]) == args.destino.resolve() / f'{stem}_2.txt')
            check('la ventana anuncia el nombre final', f'«{stem}_2»' in message())
            # Validación fallida después de un éxito, corrección y reintento en la misma ventana.
            saved = {path: path.read_bytes() for path in args.destino.iterdir()}
            window.source.set(str(args.destino.resolve().parent / 'no existe.wav'))
            check('editar el archivo tras un éxito conserva el resultado', preview() and window.files and 'Transcripción terminada' in message())
            count = len(launched)
            window.start()
            check('archivo inexistente: no inicia el motor y vacía el trabajo anterior', len(launched) == count and not preview() and not window.files
                  and not window.task.get() and window.progress['value'] == 0 and str(window.text_button['state']) == 'disabled')
            shot('5b validación fallida tras un éxito')
            window.source.set(str(args.entrada.resolve()))
            check('corregir el archivo retira el mensaje', window.status.get() == 'Listo para empezar')
            shot('5c archivo corregido')
            window.start()
            check('el reintento tras corregir termina', wait(root, lambda: window.process is None, args.limite) and window.files and f'«{stem}_3»' in message())
            check('los conjuntos anteriores no cambian', len(list(args.destino.iterdir())) == 9 and all(path.read_bytes() == data for path, data in saved.items()))
        # Un archivo dañado, con el motor real, y la ayuda.
        broken = args.destino.resolve().parent / 'archivo dañado.mp4'
        broken.write_bytes(b'esto no es un video')
        saved = sorted(args.destino.iterdir())
        window.source.set(str(broken))
        window.start()
        check('archivo dañado: explica el error y permite reintentar', wait(root, lambda: window.process is None, 60)
              and window.status.get() == 'No se pudo leer el archivo' and str(window.start_button['state']) == 'normal')
        check('archivo dañado: conserva los resultados anteriores', sorted(args.destino.iterdir()) == saved)
        shot('6 error')
        broken.unlink()
        with mock.patch.object(app.subprocess, 'Popen', side_effect=OSError(22, 'simulado', None, 4551)):
            window.source.set(str(args.entrada.resolve()))
            window.start()
        check('bloqueo de Windows SIMULADO: estado persistente', window.status.get() == 'Windows bloqueó el motor de transcripción' and not window.busy)
        shot('7 bloqueo simulado')
        window.show_help()
        if args.capturas:
            settle(0.5)
            save_png(int(window.help.wm_frame(), 16), args.capturas / '8 ayuda.png')
        window.help.destroy()
        check('no quedan animaciones ni temporizadores de más', not window.busy and len(root.tk.splitlist(root.tk.call('after', 'info'))) == 1)
    root.destroy()
    print(f'Validaciones superadas: {sum(results)} de {len(results)}')
    return 0 if all(results) else 1


def app_label(device):
    return {'cpu': 'CPU', 'cuda': 'GPU NVIDIA'}[device]


def alive(pids):
    import ctypes
    kernel = ctypes.windll.kernel32
    found = []
    for pid in pids:
        handle = kernel.OpenProcess(0x100000, False, pid)
        if handle:
            if kernel.WaitForSingleObject(handle, 0) == 258:
                found.append(pid)
            kernel.CloseHandle(handle)
    return found


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())
