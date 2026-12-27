"""L04: pruebas rápidas con datos sintéticos. No usan el modelo ni el video privado."""
import atexit
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
import app
import preparar_modelo
import worker

# El diagnóstico local de las pruebas no debe mezclarse con el del usuario.
LOCAL = tempfile.TemporaryDirectory(prefix='transcriptor diagnóstico ')
atexit.register(LOCAL.cleanup)
os.environ['LOCALAPPDATA'] = LOCAL.name

ROWS = [
    dict(start=0.0, end=2.5, text='Canción de otoño en España.'),
    dict(start=2.5, end=4.0, text='¿Cuántos años? Señaló la pingüinera.'),
    dict(start=60.0, end=3661.042, text='Último tramo.'),
]


def make_wav(path):
    with wave.open(str(path), 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(bytes(32000))


class TempCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='transcriptor ñ ')
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)


class Tiempos(unittest.TestCase):
    def test_marcas(self):
        cases = {0: '00:00:00,000', 1.2345: '00:00:01,234', 59.9994: '00:00:59,999',
                 59.9996: '00:01:00,000', 3599.9996: '01:00:00,000', 3661.042: '01:01:01,042'}
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(worker.stamp(value, True), expected)
        self.assertEqual(worker.stamp(3661.042), '01:01:01')


class Exportacion(TempCase):
    def test_tres_formatos_con_tildes(self):
        result = Path(worker.export(ROWS, 'C:/videos/Reunión año.mp4', self.tmp / 'Salida única'))
        self.assertEqual(result.name, 'Reunión año_transcripcion.md')
        text = result.with_suffix('.txt').read_text(encoding='utf-8')
        srt = result.with_suffix('.srt').read_text(encoding='utf-8')
        self.assertIn('Canción de otoño en España. ¿Cuántos años?', text)
        self.assertIn('**[00:01:00]** Último tramo.', result.read_text(encoding='utf-8'))
        self.assertTrue(srt.startswith('1\n00:00:00,000 --> 00:00:02,500\nCanción'))
        self.assertIn('3\n00:01:00,000 --> 01:01:01,042\n', srt)

    def test_colision_con_una_sola_extension(self):
        for ext in ('.md', '.txt', '.srt'):
            with self.subTest(ext=ext):
                target = self.tmp / ext[1:]
                target.mkdir()
                previous = target / f'a_transcripcion{ext}'
                previous.write_bytes(b'anterior')
                self.assertEqual(Path(worker.export(ROWS, 'a.mp4', target)).name, 'a_transcripcion_2.md')
                self.assertEqual(Path(worker.export(ROWS, 'a.mp4', target)).name, 'a_transcripcion_3.md')
                self.assertEqual(previous.read_bytes(), b'anterior')
                self.assertEqual(len(list(target.iterdir())), 7)


class Modelo(TempCase):
    def test_ausente_e_incompleto(self):
        with self.assertRaisesRegex(ValueError, 'falta model.bin'):
            worker.check_model(self.tmp / 'no existe')
        with mock.patch.object(worker, 'MODEL_FILES', {'config.json': (3, ''), 'model.bin': (10, '')}):
            (self.tmp / 'config.json').write_bytes(b'abc')
            (self.tmp / 'model.bin').write_bytes(b'123456789')
            with self.assertRaisesRegex(ValueError, 'model.bin está incompleto'):
                worker.check_model(self.tmp)
            (self.tmp / 'model.bin').write_bytes(b'1234567890')
            worker.check_model(self.tmp)

    def test_ubicacion(self):
        with mock.patch.dict(os.environ):
            os.environ.pop('TRANSCRIPTOR_MODEL_DIR', None)
            self.assertEqual(worker.model_dir(), ROOT / 'models/faster-whisper-medium')
            os.environ['TRANSCRIPTOR_MODEL_DIR'] = str(self.tmp)
            self.assertEqual(worker.model_dir(), self.tmp.resolve())
            os.environ['TRANSCRIPTOR_MODEL_DIR'] = ''
            self.assertEqual(worker.model_dir(), ROOT / 'models/faster-whisper-medium')

    def test_ruta_relativa_no_depende_del_directorio(self):
        self.assertIs(preparar_modelo.model_dir, worker.model_dir, 'preparación y motor deben compartir la resolución')
        other = self.tmp / 'otra carpeta ñ'
        other.mkdir()
        self.addCleanup(os.chdir, os.getcwd())
        with mock.patch.dict(os.environ, TRANSCRIPTOR_MODEL_DIR='models\\mi modelo'):
            for folder in (ROOT, other):
                with self.subTest(folder=folder.name):
                    os.chdir(folder)
                    self.assertEqual(worker.model_dir(), ROOT / 'models/mi modelo')


class Proceso(TempCase):
    """Ejecuta worker.py como proceso, igual que la ventana, desde otro directorio."""
    def run_worker(self, source, model=None):
        env = dict(os.environ, TRANSCRIPTOR_MODEL_DIR=model or str(self.tmp / 'sin modelo'))
        done = subprocess.run([str(app.RUNTIME), '-u', str(ROOT / 'worker.py'), str(source), str(self.tmp / 'salida'), 'es', 'CPU'],
                              capture_output=True, encoding='utf-8', cwd=self.tmp, env=env, timeout=60)
        events = [json.loads(line) for line in done.stdout.splitlines()]
        self.assertEqual([event.get('phase') for event in events], ['preparacion', None], 'falla durante la comprobación, sin cargar el modelo')
        return done.returncode, events[1:]

    def test_modelo_ausente(self):
        make_wav(self.tmp / 'silencio.wav')
        code, events = self.run_worker(self.tmp / 'silencio.wav')
        self.assertEqual(code, 1)
        self.assertEqual([(event['code'], 'error' in event) for event in events], [('modelo', True)])
        self.assertIn('falta model.bin', events[0]['error'])
        self.assertIn('preparar_entorno.ps1', events[0]['error'])
        self.assertFalse((self.tmp / 'sin modelo').exists(), 'no debe descargar ni crear el modelo')
        self.assertFalse((self.tmp / 'salida').exists())

    def test_modelo_relativo_desde_otro_directorio(self):
        make_wav(self.tmp / 'silencio.wav')
        code, events = self.run_worker(self.tmp / 'silencio.wav', 'models\\no existe')
        self.assertEqual(code, 1)
        self.assertIn(f'"{ROOT / "models" / "no existe"}"', events[0]['error'])

    def test_entrada_corrupta(self):
        (self.tmp / 'roto.mp4').write_bytes(b'no es un video')
        code, events = self.run_worker(self.tmp / 'roto.mp4')
        self.assertEqual(code, 1)
        self.assertEqual([(event['code'], 'error' in event) for event in events], [('entrada', True)])


class Distribucion(TempCase):
    """Resolución de rutas y mensajes en modo empaquetado, simulado. Los binarios se prueban aparte."""
    def test_modelo_incluido_ignora_la_variable(self):
        with mock.patch.object(worker, 'FROZEN', True), mock.patch.dict(os.environ, TRANSCRIPTOR_MODEL_DIR=str(self.tmp)):
            self.assertEqual(worker.model_dir(), worker.ROOT / 'models/faster-whisper-medium')
            with self.assertRaises(ValueError) as error:
                worker.check_model(self.tmp)
        self.assertIn('Vuelve a copiar la carpeta completa', str(error.exception))
        for word in ('Python', 'scripts', '.ps1', str(self.tmp)):
            self.assertNotIn(word, str(error.exception))

    def test_destino_predeterminado_local(self):
        self.assertEqual(app.default_destination(), ROOT / 'Transcripciones')
        with mock.patch.object(app, 'FROZEN', True):
            self.assertEqual(app.default_destination(), Path.home() / 'Transcripciones')

    def test_sin_aplicacion_para_abrir_el_texto_muestra_la_ubicacion(self):
        window = app.App.__new__(app.App)
        path = self.tmp / 'a.txt'
        path.write_text('hola', encoding='utf-8')
        window.files, window.show = dict(txt=str(path)), mock.Mock()
        with mock.patch.object(app.os, 'startfile', side_effect=OSError(1155, 'sin asociación')):
            window.open_text()
        self.assertEqual(window.show.call_args.args[0], 'Transcripción terminada')
        self.assertIn(str(path), window.show.call_args.args[1])
        with mock.patch.object(app.subprocess, 'Popen') as explorer:
            window.open_folder()
        self.assertIn(f'/select,"{path}"', explorer.call_args.args[0])


class Canales(unittest.TestCase):
    """App.read con procesos sintéticos: conserva el diagnóstico y cierra ambos canales."""
    def start(self, code, delay=0):
        process = subprocess.Popen([str(app.RUNTIME), '-u', '-c', code], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding='utf-8', errors='replace', creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(process.stderr.close)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.kill)
        if delay:
            read = process.stderr.read
            process.stderr.read = lambda: (read(), time.sleep(delay))[0]
        window = app.App.__new__(app.App)  # solo se necesita la cola, no la ventana
        window.events = queue.Queue()
        reader = threading.Thread(target=window.read, args=(process,), daemon=True)
        reader.start()
        return process, window.events, reader

    def finish(self, process, events, reader):
        reader.join(30)
        self.assertFalse(reader.is_alive(), 'la lectura no debe bloquearse')
        self.assertTrue(process.stdout.closed and process.stderr.closed, 'canales sin cerrar')
        return [events.get_nowait() for _ in range(events.qsize())]

    def test_diagnostico_justo_antes_de_fallar(self):
        # Más de 64 KiB en stderr: sin drenaje concurrente el proceso se bloquearía.
        process, events, reader = self.start(
            "import sys; sys.stderr.write('x' * 300000); print('{\"status\": \"ok\"}');"
            "sys.stderr.write('diagnostico final'); sys.exit(3)", delay=0.3)  # la recogida del diagnóstico se retrasa
        received = self.finish(process, events, reader)
        self.assertEqual(received[0], {'status': 'ok'})
        self.assertEqual([event.get('exit') for event in received], [None, 3])
        self.assertTrue(received[-1]['details'].endswith('diagnostico final'))

    def test_cancelacion(self):
        process, events, reader = self.start("import time; print('{\"status\": \"ok\"}'); time.sleep(60)")
        self.assertEqual(events.get(timeout=30), {'status': 'ok'})
        process.terminate()
        received = self.finish(process, events, reader)
        self.assertEqual([list(event) for event in received], [['exit', 'details']])
        self.assertNotEqual(received[0]['exit'], 0)

    def test_exito(self):
        process, events, reader = self.start("print('{\"done\": \"a.md\", \"progress\": 100}')")
        self.assertEqual(self.finish(process, events, reader), [{'done': 'a.md', 'progress': 100}, {'exit': 0, 'details': ''}])


class Ventana(TempCase):
    def test_muestra_error_del_motor_y_permite_reintentar(self):
        make_wav(self.tmp / 'silencio.wav')
        root = app.tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        window = app.App(root)
        window.source.set(str(self.tmp / 'silencio.wav'))
        window.destination.set(str(self.tmp / 'salida'))
        with mock.patch.dict(os.environ, TRANSCRIPTOR_MODEL_DIR=str(self.tmp / 'sin modelo')), \
                mock.patch.object(app.messagebox, 'showerror') as error:
            window.start()
            self.assertIsNotNone(window.process)
            limit = time.monotonic() + 60
            while window.process and time.monotonic() < limit:
                root.update()
                time.sleep(0.02)
        self.assertIsNone(window.process)
        error.assert_not_called()  # el aviso queda en la ventana
        self.assertIn('modelo', window.status.get())
        self.assertIn('falta model.bin', window.detail.get('1.0', 'end'))
        self.assertEqual(str(window.start_button['state']), 'normal')


if __name__ == '__main__':
    unittest.main()
