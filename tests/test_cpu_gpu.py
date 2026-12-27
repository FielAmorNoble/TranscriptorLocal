"""D01, D04 y D05: modos, clasificación de errores, reintento y ventana. Fallos SIMULADOS, sin GPU ni modelo."""
import json
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_rapidas import ROOT, TempCase, app, make_wav, worker

SIMULATED = [str(app.RUNTIME), '-B', '-u', str(ROOT / 'tests/motor_simulado.py')]


class Reglas(unittest.TestCase):
    def test_modos(self):
        for value, expected in {'auto': 'auto', 'cpu': 'cpu', 'gpu': 'gpu', 'CPU': 'cpu', 'GPU NVIDIA': 'gpu',
                                'Automático (GPU / CPU)': 'auto'}.items():
            self.assertEqual(worker.parse_mode(value), expected)
        for value in ('', 'cuda', 'rápido'):
            with self.assertRaises(worker.Failure) as error:
                worker.parse_mode(value)
            self.assertEqual(error.exception.code, 'modo')
        self.assertEqual({worker.parse_mode(code) for code in app.MODES.values()}, {'auto', 'cpu', 'gpu'})
        self.assertEqual(next(iter(app.MODES.values())), 'auto', 'Automático es el predeterminado')

    def test_hilos(self):
        cases = {(1, 1): 1, (2, 1): 1, (2, 2): 1, (4, 2): 2, (4, 4): 3, (8, 4): 4, (12, 8): 8, (32, 16): 8, (128, 64): 8}
        for (logical, physical), expected in cases.items():
            self.assertEqual(worker.cpu_threads(logical, physical), expected, (logical, physical))
        with mock.patch.object(worker, 'physical_cores', return_value=None):
            self.assertEqual(worker.cpu_threads(8), 4)
        self.assertTrue(1 <= worker.cpu_threads() <= 8)

    def test_clasificacion(self):
        import av
        cuda = 'CUDA failed with error '
        cases = [
            (RuntimeError(cuda + 'out of memory'), 'transcripcion', 'cuda', 'gpu_memoria'),
            (RuntimeError('cuBLAS failed with status CUBLAS_STATUS_ALLOC_FAILED'), 'transcripcion', 'cuda', 'gpu_memoria'),
            (RuntimeError('Library cublas64_12.dll is not found or cannot be loaded'), 'transcripcion', 'cuda', 'gpu_dependencia'),
            (RuntimeError(cuda + 'no CUDA-capable device is detected'), 'carga', 'cuda', 'gpu_no_disponible'),
            (RuntimeError(cuda + 'CUDA driver version is insufficient for CUDA runtime version'), 'carga', 'cuda', 'gpu_controlador'),
            (ValueError('Requested int8_float16 compute type, but the target device or backend do not support efficient '
                        'int8_float16 computation.'), 'carga', 'cuda', 'gpu_calculo'),
            (RuntimeError(cuda + 'unknown error'), 'transcripcion', 'cuda', 'gpu_fallo'),
            # La memoria RAM no es memoria de GPU, aunque se esté usando la GPU.
            (MemoryError('bad allocation'), 'transcripcion', 'cuda', 'memoria'),
            (RuntimeError('mkl_malloc: failed to allocate memory'), 'transcripcion', 'cuda', 'memoria'),
            (RuntimeError(cuda + 'out of memory'), 'transcripcion', 'cpu', 'desconocido'),
            (RuntimeError('Cannot load the target vocabulary from the model directory'), 'carga', 'cuda', 'modelo'),
            (Exception('EOF while parsing an object at line 1 column 1'), 'carga', 'cpu', 'modelo'),
            (RuntimeError('algo inesperado'), 'transcripcion', 'cuda', 'desconocido'),
            (OSError('CUDA failed with'), 'transcripcion', 'cuda', 'desconocido'),
            (av.error.InvalidDataError(1, 'CUDA failed with error', 'a.mp4'), 'transcripcion', 'cuda', 'entrada'),
        ]
        for error, stage, device, expected in cases:
            with self.subTest(error=error, device=device):
                failure = worker.classify(error, stage, device)
                self.assertEqual((failure.code, failure.gpu), (expected, expected.startswith('gpu_')))
        path = 'C:/CUDA failed with error/a.wav'
        self.assertEqual(worker.classify(RuntimeError(f'no se abre {path}'), 'transcripcion', 'cuda', [path]).code, 'desconocido')


class Motor(TempCase):
    """El motor completo como proceso, con dobles de las bibliotecas."""
    def run_engine(self, scenario, mode):
        source, target = self.tmp / 'voz.wav', self.tmp / f'salida {len(list(self.tmp.iterdir()))}'
        target.mkdir()
        make_wav(source)
        done = subprocess.run([*SIMULATED, scenario, str(source), str(target), 'es', mode], capture_output=True,
                              encoding='utf-8', timeout=60)
        self.assertEqual(done.stderr, '')
        return done.returncode, [json.loads(line) for line in done.stdout.splitlines()], target

    def check_success(self, result, device, attempts):
        code, events, target = result
        self.assertEqual(code, 0, events[-1])
        self.assertEqual([event['attempt'] for event in events if 'attempt' in event], list(range(1, attempts + 1)))
        restarts = [index for index, event in enumerate(events) if event.get('restart')]
        self.assertEqual(len(restarts), attempts - 1)
        final = events[restarts[-1] + 1:] if restarts else events
        progress = [event['progress'] for event in final if 'progress' in event]
        self.assertEqual(progress, sorted(progress))
        self.assertEqual([event for event in events if event.get('progress') == 100], [events[-1]])
        self.assertEqual([event for event in events if 'done' in event], [events[-1]])
        self.assertEqual((events[-1]['device'], events[-1]['attempts']), (device, attempts))
        self.assertIn(worker.LABELS[device], events[-1]['status'])
        # Una sola exportación, con cinco segmentos del intento bueno y ninguno del descartado.
        self.assertEqual(sorted(path.suffix for path in target.iterdir()), ['.md', '.srt', '.txt'])
        text = Path(events[-1]['done']).with_suffix('.txt').read_text(encoding='utf-8')
        self.assertEqual([text.count(f'{name} número') for name in ('cuda', 'cpu')], [5, 0] if device == 'cuda' else [0, 5])
        return events

    def check_failure(self, result, code, retry=False, attempts=None):
        status, events, target = result
        self.assertEqual(status, 1)
        self.assertEqual([event for event in events if 'error' in event], [events[-1]])
        self.assertEqual((events[-1]['code'], events[-1].get('retry')), (code, 'cpu' if retry else None))
        self.assertFalse(any('done' in event or event.get('progress') == 100 for event in events))
        self.assertFalse(target.exists() and any(target.iterdir()))
        if attempts is not None:
            self.assertEqual(sum('attempt' in event for event in events), attempts)
        return events

    def test_sin_fallos(self):
        for mode, device in (('auto', 'cuda'), ('gpu', 'cuda'), ('cpu', 'cpu'), ('CPU', 'cpu'), ('Automático (GPU / CPU)', 'cuda')):
            with self.subTest(mode=mode):
                self.check_success(self.run_engine('normal', mode), device, 1)

    def test_gpu_no_utilizable(self):
        for scenario, code in (('sin_gpu', 'gpu_no_disponible'), ('deteccion', 'gpu_deteccion'),
                               ('controlador', 'gpu_controlador'), ('calculo', 'gpu_calculo')):
            with self.subTest(scenario=scenario):
                events = self.check_success(self.run_engine(scenario, 'auto'), 'cpu', 1)
                self.assertIn('NVIDIA', events[-1]['status'], 'explica por qué se usó CPU')
                self.check_failure(self.run_engine(scenario, 'gpu'), code, retry=True, attempts=0)

    def test_fallo_de_gpu(self):
        for scenario, code in (('dependencia', 'gpu_dependencia'), ('memoria_inicio', 'gpu_memoria'),
                               ('memoria_mitad', 'gpu_memoria'), ('fallo_mitad', 'gpu_fallo')):
            with self.subTest(scenario=scenario):
                events = self.check_success(self.run_engine(scenario, 'auto'), 'cpu', 2)
                restart = next(event for event in events if event.get('restart'))
                self.assertEqual((restart['reason'], restart['progress']), (code, 0))
                self.assertIn('desde el principio', restart['status'])
                self.assertEqual(sum('text' in event for event in events), 8 if 'mitad' in scenario else 5)
                self.check_failure(self.run_engine(scenario, 'gpu'), code, retry=True, attempts=1)

    def test_otros_errores_sin_reintento(self):
        for scenario, code in (('desconocido_mitad', 'desconocido'), ('ram_mitad', 'memoria'), ('modelo', 'modelo'),
                               ('sin_voz', 'sin_voz'), ('escritura', 'guardado')):
            for mode in ('auto', 'gpu'):
                with self.subTest(scenario=scenario, mode=mode):
                    self.check_failure(self.run_engine(scenario, mode), code, attempts=1)

    def test_fallo_de_cpu_tras_el_reintento(self):
        self.check_failure(self.run_engine('cpu_tambien', 'auto'), 'desconocido', attempts=2)

    def test_permiso_para_guardar(self):
        """Con la opción de la ventana solo se guarda tras el permiso. Si la ventana desaparece, no se guarda."""
        make_wav(self.tmp / 'voz.wav')
        for answer, expected in (('guardar\n', 0), ('', 1), ('otra cosa\n', 1)):
            with self.subTest(answer=answer):
                target = self.tmp / f'permiso {len(list(self.tmp.iterdir()))}'
                target.mkdir()
                done = subprocess.run([*SIMULATED, 'normal', str(self.tmp / 'voz.wav'), str(target), 'es', 'cpu', app.CONFIRM],
                                      input=answer, capture_output=True, encoding='utf-8', timeout=60)
                events = [json.loads(line) for line in done.stdout.splitlines()]
                self.assertEqual((done.returncode, sum('saving' in event for event in events)), (expected, 1))
                self.assertEqual(len(list(target.iterdir())), 0 if expected else 3)
                self.assertEqual(events[-1].get('code'), 'cancelado' if expected else None)
        self.assertEqual((app.CONFIRM, app.SAVE), (worker.CONFIRM, worker.SAVE))

    def test_modo_desconocido(self):
        done = subprocess.run([str(app.RUNTIME), '-B', str(ROOT / 'worker.py'), 'a', 'b', 'es', 'turbo'], capture_output=True, encoding='utf-8')
        event = json.loads(done.stdout)
        self.assertEqual((done.returncode, event['code'], event.get('retry')), (1, 'modo', None))


class CasoVentana(TempCase):
    """La ventana de desarrollo, oculta, con el motor simulado."""
    def setUp(self):
        super().setUp()
        make_wav(self.tmp / 'voz.wav')
        self.root = app.tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.window = app.App(self.root)
        self.window.source.set(str(self.tmp / 'voz.wav'))
        self.window.destination.set(str(self.tmp / 'salida'))
        patcher = mock.patch.object(app.messagebox, 'showerror')
        self.error = patcher.start()
        self.addCleanup(patcher.stop)
        self.launched = []
        real = subprocess.Popen

        def popen(command, **options):
            self.launched.append(command)
            return real(command, **options)
        patcher = mock.patch.object(app.subprocess, 'Popen', side_effect=popen)
        patcher.start()
        self.addCleanup(patcher.stop)

    def start(self, scenario, mode):
        patcher = mock.patch.object(app, 'ENGINE', [*SIMULATED, scenario])
        patcher.start()
        self.addCleanup(patcher.stop)
        self.window.mode.set(next(label for label, code in app.MODES.items() if code == mode))
        self.window.start()

    def wait(self, condition, limit=30):
        end = time.monotonic() + limit
        while not condition() and time.monotonic() < end:
            self.root.update()
            time.sleep(0.01)
        self.assertTrue(condition())

    def finished(self):
        return self.window.process is None

    def text(self):
        return self.window.preview.get('1.0', 'end').strip()

    def message(self):
        """Todo el estado visible: título, archivo y ajustes, y explicación."""
        return '\n'.join((self.window.status.get(), self.window.task.get(), self.window.detail.get('1.0', 'end').strip()))

    def check_finished(self, device):
        self.assertEqual(self.window.status.get(), 'Transcripción terminada')
        self.assertIn(f'usando {device}', self.window.task.get())
        self.assertEqual((self.window.progress['value'], self.window.busy, self.window.percent.get()), (100, False, '100 %'))
        self.assertEqual([str(button['state']) for button in (self.window.text_button, self.window.folder_button)], ['normal'] * 2)

    def check_failed(self, title):
        """Un fallo se explica una sola vez, en la propia ventana, y permite reintentar."""
        self.assertEqual(self.window.status.get(), title)
        self.error.assert_not_called()
        self.assertEqual((self.window.progress['value'], self.window.busy, self.window.percent.get()), (0, False, ''))
        states = [str(button['state']) for button in (self.window.start_button, self.window.cancel_button, self.window.text_button, self.window.folder_button)]
        self.assertEqual(states, ['normal', 'disabled', 'disabled', 'disabled'])

    def settle(self):
        """Deja pasar varios ciclos de la ventana por si llega algo atrasado."""
        end = time.monotonic() + 0.6
        self.wait(lambda: time.monotonic() > end)

    def files(self):
        return list((self.tmp / 'salida').glob('*'))


class VentanaModos(CasoVentana):
    def test_automatico_limpia_la_vista_previa(self):
        self.start('memoria_mitad', 'auto')
        self.wait(self.finished)
        self.assertEqual((self.text().count('cuda'), self.text().count('cpu número')), (0, 5))
        self.check_finished('CPU')
        self.assertIn('Se cambió a CPU', self.message())
        self.assertIn('memoria', self.message())
        self.assertEqual((self.window.progress['value'], len(self.files()), len(self.launched)), (100, 3, 1))
        self.error.assert_not_called()

    def test_gpu_aceptar_cpu(self):
        self.start('memoria_mitad', 'gpu')
        self.window.language.set('Inglés')  # cambios posteriores que no deben afectar al trabajo
        self.window.destination.set(str(self.tmp / 'otra'))
        self.wait(lambda: hasattr(self.window, 'offer'))
        self.assertTrue(self.finished(), 'el proceso anterior termina antes de ofrecer CPU')
        self.assertEqual((len(self.launched), self.files()), (1, []))
        dialog, retry, _ = self.window.offer
        self.assertEqual(retry['text'], 'Reintentar con CPU')
        retry.invoke()
        self.wait(self.finished)
        self.assertEqual(self.launched[1][-5:-2], self.launched[0][-5:-2], 'conserva archivo, destino e idioma')
        self.assertEqual((self.launched[0][-2], self.launched[1][-2]), ('gpu', 'cpu'))
        self.assertEqual((self.text().count('cuda'), len(self.files()), len(self.launched)), (0, 3, 2))
        self.error.assert_not_called()

    def test_gpu_rechazar_cpu(self):
        self.start('dependencia', 'gpu')
        self.wait(lambda: hasattr(self.window, 'offer'))
        dialog, _, cancel = self.window.offer
        cancel.invoke()
        self.settle()
        self.assertFalse(dialog.winfo_exists())
        self.assertEqual((len(self.launched), self.files(), str(self.window.start_button['state'])), (1, [], 'normal'))

    def test_otros_errores_no_ofrecen_cpu(self):
        self.start('desconocido_mitad', 'gpu')
        self.wait(self.finished)
        self.settle()
        self.check_failed('No se completó la transcripción')
        self.assertNotIn('algo inesperado', self.message(), 'no muestra excepciones sin depurar')
        self.assertFalse(hasattr(self.window, 'offer'))
        self.assertEqual(len(self.launched), 1)

    def test_cierre_inesperado_no_se_atribuye_a_la_gpu(self):
        self.start('cierre_inesperado', 'gpu')
        self.wait(self.finished)
        self.check_failed('El motor se detuvo de forma inesperada')
        self.assertIn('código 3', self.message())
        self.assertNotIn('GPU', self.window.detail.get('1.0', 'end'))
        self.assertFalse(hasattr(self.window, 'offer'))
        self.assertEqual(len(self.launched), 1)

    def test_cancelar_prevalece_sobre_un_fallo_simultaneo(self):
        self.start('memoria_inicio', 'gpu')
        self.window.process.wait(30)
        time.sleep(0.3)  # el fallo ya está en la cola, sin mostrar
        self.window.cancel()
        self.settle()
        self.assertEqual(self.window.status.get(), 'Transcripción cancelada')
        self.assertFalse(hasattr(self.window, 'offer'))
        self.error.assert_not_called()
        self.assertEqual((len(self.launched), self.finished()), (1, True))

    def test_cancelar_durante_el_cambio_a_cpu(self):
        self.start('transicion_lenta', 'auto')
        self.wait(lambda: 'Se cambió a CPU' in self.message())
        self.assertEqual((self.window.status.get(), self.text(), self.window.percent.get()), ('Cargando el modelo de voz', '', ''))
        self.assertTrue(self.window.busy, 'la barra se anima sin anunciar un porcentaje')
        process = self.window.process
        self.window.cancel()
        self.wait(self.finished, 10)
        self.settle()
        self.assertIsNotNone(process.poll())
        self.assertEqual((self.window.status.get(), len(self.launched), self.files()), ('Transcripción cancelada', 1, []))
        self.error.assert_not_called()

    def test_eventos_atrasados_de_otro_intento(self):
        self.start('lento', 'cpu')
        old = self.window.events
        self.wait(self.text)
        self.window.cancel()
        self.wait(self.finished)
        self.start('normal', 'cpu')
        old.put({'text': 'ATRASADO', 'error': 'atrasado', 'code': 'x'})
        old.put({'exit': 1, 'details': ''})
        self.wait(self.finished)
        self.assertNotIn('ATRASADO', self.text())
        self.check_finished('CPU')
        self.error.assert_not_called()

    def check_saved(self):
        self.assertEqual(sorted(path.name for path in self.files()), [f'voz_transcripcion{ext}' for ext in ('.md', '.srt', '.txt')])
        self.assertTrue(all('cpu número 4' in path.read_text(encoding='utf-8') for path in self.files()))

    def test_cancelar_justo_antes_de_guardar(self):
        """El motor ya terminó de reconocer y su petición de guardar está en la cola cuando llega Cancelar."""
        self.start('normal', 'cpu')
        time.sleep(3)
        process = self.window.process
        self.window.cancel()
        self.settle()
        self.assertIsNotNone(process.poll())
        self.assertEqual((self.window.status.get(), self.files()), ('Transcripción cancelada', []))
        self.assertEqual(str(self.window.text_button['state']), 'disabled')

    def test_cerrar_justo_antes_de_guardar(self):
        self.start('normal', 'cpu')
        time.sleep(3)
        process = self.window.process
        with mock.patch.object(app.messagebox, 'askyesno', return_value=True), mock.patch.object(self.root, 'destroy') as destroy:
            self.window.close()
        destroy.assert_called_once()
        process.wait(15)
        self.assertEqual(self.files(), [])

    def test_cancelar_durante_el_guardado(self):
        self.start('guardado_lento', 'cpu')
        self.wait(lambda: len([f for f in self.files() if f.suffix != '.tmp']) >= 1)
        self.window.cancel()
        self.wait(self.finished)
        self.check_saved()
        self.check_finished('CPU')

    def test_cerrar_durante_el_guardado(self):
        self.start('guardado_lento', 'cpu')
        self.wait(lambda: len([f for f in self.files() if f.suffix != '.tmp']) >= 1)
        with mock.patch.object(app.messagebox, 'askyesno', return_value=True), mock.patch.object(self.root, 'destroy') as destroy:
            process = self.window.process
            self.window.close()
            self.window.close()  # insistir no cambia nada
            self.wait(lambda: destroy.called)
            process.wait(15)
        destroy.assert_called_once()
        self.check_saved()

    def test_fallo_al_guardar(self):
        self.start('escritura', 'cpu')
        self.wait(self.finished)
        self.check_failed('No se pudieron guardar los resultados')
        self.assertIn('disco está lleno', self.message())
        self.assertEqual(self.files(), [])

    def test_rechazar_el_cierre_mantiene_un_solo_temporizador(self):
        self.start('lento', 'cpu')
        self.wait(self.text)
        with mock.patch.object(app.messagebox, 'askyesno', side_effect=lambda *_, **__: self.settle() or False):
            self.window.close()
        self.settle()
        self.assertEqual(len(self.root.tk.splitlist(self.root.tk.call('after', 'info'))), 1)
        self.wait(self.finished)
        self.check_saved()

    def test_cerrar_ventanas_no_deja_temporizadores(self):
        """R3: destruir y recrear ventanas en un mismo proceso, revisando todo lo que se emite."""
        code = """
import sys, time, tkinter
sys.dont_write_bytecode = True
import app
kept = []  # una ventana destruida pero aún referenciada conserva sus temporizadores
for number in range(4):
    root = tkinter.Tk()
    root.withdraw()
    window = app.App(root)
    kept.append(window)
    end = time.monotonic() + 0.4
    while time.monotonic() < end:
        root.update()
        time.sleep(0.01)
    window.close() if number % 2 else root.destroy()
"""
        done = subprocess.run([str(app.RUNTIME), '-B', '-W', 'default', '-c', code], cwd=ROOT, capture_output=True, encoding='utf-8', timeout=60)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, '', ''))

    def test_cerrar_durante_un_fallo_no_abre_dialogos(self):
        self.start('memoria_inicio', 'gpu')

        def question(*_, **__):  # el fallo llega mientras se pregunta
            self.window.process.wait(30)
            self.settle()
            self.assertFalse(hasattr(self.window, 'offer'))
            return True
        with mock.patch.object(app.messagebox, 'askyesno', side_effect=question), mock.patch.object(self.root, 'destroy') as destroy:
            self.window.close()
            self.settle()
        destroy.assert_called_once()
        self.assertFalse(hasattr(self.window, 'offer'))
        self.assertEqual(len(self.launched), 1)


if __name__ == '__main__':
    unittest.main()
