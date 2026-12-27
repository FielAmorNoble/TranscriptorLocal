"""U01 a U05: arranque del motor, presentación, progreso, resultados y ayuda. Motor SIMULADO, sin GPU ni modelo.

Los tamaños de pantalla y los escalados se simulan indicando a la ventana otro escritorio y otra densidad.
"""
import errno
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cpu_gpu import SIMULATED, CasoVentana
from test_rapidas import ROOT, TempCase, app, worker

# Resolución, escalado y área útil con una barra de tareas de 48 píxeles lógicos.
SCREENS = [(width, height, scale, (0, 0, width, height - round(48 * scale)))
           for width, height in ((1366, 768), (1920, 1080)) for scale in (1, 1.25, 1.5)]


def visible(root):
    """Dibuja la ventana sin que se vea: transparente."""
    root.attributes('-alpha', 0)
    root.deiconify()
    root.update()


class Arranque(CasoVentana):
    """U01: el motor no llega a iniciarse."""
    def fails(self, error, title, code):
        before = [value.get() for value in (self.window.source, self.window.destination, self.window.language)]
        with mock.patch.object(app.subprocess, 'Popen', side_effect=error) as popen:
            self.start('normal', 'cpu')
            self.settle()
        self.check_failed(title)
        self.assertEqual(popen.call_count, 1)
        self.assertIn(f'código {code} ', self.message())
        self.assertNotIn('Preparando', self.message())
        self.assertNotIn('texto de Windows', self.message(), 'no copia el mensaje de Windows')
        self.assertFalse(hasattr(self.window, 'offer'), 'no se atribuye a la GPU')
        self.assertEqual([value.get() for value in (self.window.source, self.window.destination, self.window.language)], before)
        self.assertEqual(len(self.root.tk.splitlist(self.root.tk.call('after', 'info'))), 1)
        self.assertEqual(self.files(), [])

    def test_fallos_de_inicio_y_reintento(self):
        text = 'texto de Windows'
        for error, title, code in (
                (OSError(22, text, None, 4551), 'Windows bloqueó el motor de transcripción', 4551),
                (OSError(22, text, None, 1260), 'Windows bloqueó el motor de transcripción', 1260),
                (OSError(0, text, None, 2), 'Falta el motor de transcripción', 2),
                (OSError(0, text, None, 5), 'Windows no permitió abrir el motor', 5),
                (OSError(0, text, None, 193), 'No se pudo iniciar el motor', 193),
                (ValueError(text), 'No se pudo iniciar el motor', 'motor_inicio')):
            with self.subTest(code=code):
                self.fails(error, title, code)
        # La misma ventana funciona en cuanto el motor se puede iniciar.
        self.start('normal', 'cpu')
        self.wait(self.finished)
        self.check_finished('CPU')
        self.assertEqual(len(self.files()), 3)

    def test_bloqueo_orienta_sin_proponer_desactivar_protecciones(self):
        self.fails(OSError(22, 'x', None, 4551), 'Windows bloqueó el motor de transcripción', 4551)
        self.assertIn('versión autorizada', self.message())
        everything = (self.message() + str(app.HELP)).lower()
        for word in ('desactiva', 'smart app control', 'antivirus', 'exclusi', 'python'):
            self.assertNotIn(word, everything)

    def test_motor_ausente(self):
        with mock.patch.object(app, 'RUNTIME', self.tmp / 'no existe.exe'):
            self.start('normal', 'cpu')
        self.check_failed('Falta el motor de transcripción')
        self.assertEqual(self.launched, [])

    def test_fallo_tras_un_exito_no_ofrece_los_archivos_anteriores(self):
        self.start('normal', 'cpu')
        self.wait(self.finished)
        self.fails_after = self.files()
        with mock.patch.object(app.subprocess, 'Popen', side_effect=OSError(22, 'x', None, 4551)):
            self.window.start()
        self.check_failed('Windows bloqueó el motor de transcripción')
        self.assertEqual((self.text(), self.files()), ('', self.fails_after))


class Validaciones(CasoVentana):
    """U04: errores que se pueden corregir sin perder las demás opciones."""
    def test_campos_incorrectos(self):
        visible(self.root)
        window, good = self.window, (self.window.source.get(), self.window.destination.get())
        window.language.set('Inglés')
        for source, target, title, entry in (
                ('', good[1], 'Elige un archivo de audio o video', window.source_entry),
                (str(self.tmp / 'no existe.mp4'), good[1], 'Elige un archivo de audio o video', window.source_entry),
                (str(self.tmp), good[1], 'Elige un archivo de audio o video', window.source_entry),
                (good[0], '', 'No se puede guardar en esa carpeta', window.destination_entry),
                (good[0], 'relativa', 'No se puede guardar en esa carpeta', window.destination_entry),
                (good[0], good[0], 'No se puede guardar en esa carpeta', window.destination_entry)):
            with self.subTest(source=source, target=target):
                window.source.set(source)
                window.destination.set(target)
                self.start('normal', 'cpu')
                self.check_failed(title)
                self.assertEqual(str(entry['style']), 'Wrong.TEntry')
                self.assertEqual(str(self.root.tk.call('focus', '-lastfor', self.root)), str(entry))
                self.assertEqual((window.source.get(), window.destination.get(), window.language.get()), (source, target, 'Inglés'))
        self.assertEqual(self.launched, [])
        window.destination.set(good[1])
        self.assertEqual(str(window.destination_entry['style']), 'TEntry', 'corregir el campo retira la marca')

    def test_errores_del_motor_senalan_el_campo(self):
        self.start('sin_voz', 'cpu')
        self.wait(self.finished)
        self.check_failed('No se detectó voz')
        self.assertEqual(str(self.window.source_entry['style']), 'Wrong.TEntry')
        (self.tmp / 'voz.wav').write_bytes(b'no es audio')
        self.start('normal', 'cpu')
        self.wait(self.finished)
        self.check_failed('No se pudo leer el archivo')

    def test_destino_no_escribible_se_detecta_antes_del_modelo(self):
        self.window.destination.set(str(self.tmp / 'voz.wav' / 'dentro de un archivo'))
        self.start('normal', 'cpu')
        titles = []
        self.window.status.trace_add('write', lambda *_: titles.append(self.window.status.get()))
        self.wait(self.finished)
        self.check_failed('No se puede guardar en esa carpeta')
        self.assertNotIn('Cargando el modelo de voz', titles)
        self.assertEqual(str(self.window.destination_entry['style']), 'Wrong.TEntry')


class Destino(TempCase):
    """Comprobación de escritura del motor."""
    def test_no_deja_rastro_ni_toca_archivos_ajenos(self):
        (self.tmp / 'ajeno.tmp').write_text('ajeno', encoding='utf-8')
        worker.check_target(self.tmp)
        worker.check_target(self.tmp / 'nueva' / 'carpeta')
        self.assertEqual(sorted(path.name for path in self.tmp.rglob('*')), ['ajeno.tmp', 'carpeta', 'nueva'])
        self.assertEqual((self.tmp / 'ajeno.tmp').read_text(encoding='utf-8'), 'ajeno')

    def test_motivos(self):
        for action, error, expected in (('open', PermissionError(errno.EACCES, 'x'), 'permiso'), ('write', OSError(errno.ENOSPC, 'x'), 'disco está lleno')):
            with self.subTest(expected=expected), mock.patch.object(worker.os, action, side_effect=error), self.assertRaises(worker.Failure) as failure:
                worker.check_target(self.tmp)
            self.assertEqual((failure.exception.code, failure.exception.gpu), ('destino', False))
            self.assertIn(expected, str(failure.exception))
        self.assertEqual(list(self.tmp.iterdir()), [])


class Progreso(CasoVentana):
    """U03: fases, porcentaje y animación."""
    def follow(self, scenario, mode='cpu'):
        titles, percents, animated = [], [], []
        self.window.status.trace_add('write', lambda *_: titles.append(self.window.status.get()))
        self.window.percent.trace_add('write', lambda *_: percents.append(self.window.percent.get()))
        real = self.window.poll

        def poll():
            animated.append((self.window.status.get(), self.window.busy))
            real()
        self.window.poll = poll
        self.start(scenario, mode)
        self.wait(self.finished)
        return titles, [int(value[:-2]) for value in percents if value], animated

    def idle(self):
        """Terminado el trabajo, solo queda el temporizador que atiende los eventos y la barra no se mueve."""
        value = self.window.progress['value']
        self.settle()
        self.assertEqual((self.window.busy, str(self.window.progress['mode']), self.window.progress['value']), (False, 'determinate', value))
        self.assertEqual(len(self.root.tk.splitlist(self.root.tk.call('after', 'info'))), 1)

    def test_con_duracion(self):
        titles, percents, _ = self.follow('lento')
        self.assertEqual(titles, ['Iniciando', 'Comprobando el archivo', 'Cargando el modelo de voz', 'Analizando el audio',
                                  'Transcribiendo', 'Guardando los resultados', 'Transcripción terminada'])
        self.assertEqual((percents, percents[-1]), (sorted(percents), 100))
        self.assertTrue(len(percents) >= 5 and max(percents[:-1]) < 100)
        self.idle()

    def test_sin_duracion_no_inventa_porcentajes(self):
        _, percents, animated = self.follow('sin_duracion')
        self.assertEqual(percents, [100])
        self.assertTrue(all(busy for title, busy in animated if title == 'Transcribiendo'))
        self.assertIn(('Transcribiendo', True), animated)
        self.check_finished('CPU')
        self.idle()

    def test_cambio_a_cpu(self):
        titles, percents, _ = self.follow('memoria_mitad', 'auto')
        restart = titles.index('Empezando de nuevo con CPU')
        self.assertEqual(titles[restart + 1], 'Cargando el modelo de voz')
        self.assertTrue(any(second < first for first, second in zip(percents, percents[1:])), 'el avance vuelve a empezar')
        self.check_finished('CPU')
        self.idle()

    def test_errores_y_cancelacion_detienen_la_animacion(self):
        for scenario in ('sin_voz', 'cierre_inesperado', 'escritura'):
            with self.subTest(scenario=scenario):
                self.follow(scenario)
                self.idle()
        self.start('lento', 'cpu')
        self.wait(self.text)
        self.window.cancel()
        self.wait(self.finished)
        self.assertEqual((self.window.status.get(), self.window.percent.get()), ('Transcripción cancelada', ''))
        self.idle()

    def test_trabajo_en_curso(self):
        window = self.window
        self.start('lento', 'auto')
        self.assertIn('voz.wav  ·  Español  ·  Automático', window.task.get())
        self.wait(self.text)
        self.assertIn('usando GPU NVIDIA', window.task.get())
        self.assertEqual([str(item['state']) for item in (window.source_entry, window.destination_entry, window.language_box, window.mode_box,
                                                          window.source_button, window.destination_button, window.start_button, window.cancel_button)],
                         ['readonly'] * 2 + ['disabled'] * 5 + ['normal'])
        window.start()  # un segundo trabajo no se inicia
        self.assertEqual(len(self.launched), 1)
        window.cancel()
        self.wait(self.finished)
        self.assertEqual([str(item['state']) for item in (window.source_entry, window.destination_entry, window.language_box, window.mode_box,
                                                          window.source_button, window.destination_button, window.start_button, window.cancel_button)],
                         ['normal'] * 2 + ['readonly'] * 2 + ['normal'] * 3 + ['disabled'])

    def test_guardado_explica_que_ya_no_se_cancela(self):
        self.start('guardado_lento', 'cpu')
        self.wait(lambda: self.window.status.get() == 'Guardando los resultados')
        self.assertIn('Ya no se puede cancelar', self.message())
        self.assertEqual((str(self.window.cancel_button['state']), self.window.busy), ('disabled', True))
        with mock.patch.object(self.root, 'destroy') as destroy:
            self.window.close()
            self.assertIn('se cerrará al terminar', self.message())
            self.wait(lambda: destroy.called)
        self.assertEqual(len(self.files()), 3)


class Resultados(CasoVentana):
    """U05: las acciones abren siempre el conjunto anunciado."""
    def complete(self, times=1):
        for _ in range(times):
            self.start('normal', 'cpu')
            self.wait(self.finished)
            self.check_finished('CPU')

    def test_abre_el_conjunto_guardado_con_su_sufijo(self):
        self.complete(times=2)
        text = self.tmp / 'salida' / 'voz_transcripcion_2.txt'
        self.assertEqual({kind: Path(path) for kind, path in self.window.files.items()}, {kind: text.with_suffix(f'.{kind}') for kind in ('txt', 'md', 'srt')})
        self.assertTrue(all(Path(path).is_file() for path in self.window.files.values()))
        self.assertIn('«voz_transcripcion_2»', self.message())
        self.assertIn(str(text.parent), self.message())
        self.window.source.set(str(self.tmp / 'otro.wav'))
        self.window.destination.set(str(self.tmp))
        with mock.patch.object(app.os, 'startfile') as opened, mock.patch.object(app.subprocess, 'Popen') as explorer:
            self.window.text_button.invoke()
            self.window.folder_button.invoke()
        opened.assert_called_once_with(text)
        explorer.assert_called_once_with(f'explorer /select,"{text}"')

    def test_apertura_fallida_conserva_el_exito(self):
        self.complete()
        text = Path(self.window.files['txt'])
        with mock.patch.object(app.os, 'startfile', side_effect=OSError(1155, 'x')):
            self.window.text_button.invoke()
        self.assertIn(str(text), self.message())
        self.check_finished('CPU')
        text.rename(self.tmp / 'movido.txt')
        with mock.patch.object(app.os, 'startfile') as opened:
            self.window.text_button.invoke()
            opened.assert_not_called()
            self.window.folder_button.invoke()
        opened.assert_called_once_with(text.parent)
        with mock.patch.object(app.os, 'startfile', side_effect=FileNotFoundError(2, 'x')):
            self.window.folder_button.invoke()
        self.assertIn(str(text.parent), self.message())
        self.check_finished('CPU')

    def test_avisa_de_archivos_incompletos(self):
        self.window.job = ('a.wav', 'b', 'es', 'cpu')
        path = str(self.tmp / 'resto.tmp')
        self.window.handle(dict(done='a.md', files={kind: str(self.tmp / f'a.{kind}') for kind in ('txt', 'md', 'srt')}, leftovers=[path]))
        self.window.handle(dict(exit=0, details=''))
        self.assertIn(path, self.message())
        self.assertIn('Revísalos antes de borrarlos', self.message())


class Presentacion(CasoVentana):
    """U02: tamaños y escalados SIMULADOS, teclado, rutas largas y vista previa."""
    def controls(self, window):
        return [window.source_entry, window.source_button, window.destination_entry, window.destination_button, window.language_box, window.mode_box,
                window.start_button, window.cancel_button, window.title_label, window.detail, window.progress, window.preview,
                window.text_button, window.folder_button, window.help_button, window.page.winfo_children()[-1]]

    def outside(self, root, controls):
        """Controles que quedan recortados por la ventana o más pequeños de lo que necesitan."""
        root.update()
        left, top = root.winfo_rootx(), root.winfo_rooty()
        return [str(item) for item in controls if item.winfo_rootx() < left or item.winfo_rooty() < top
                or item.winfo_rootx() + item.winfo_width() > left + root.winfo_width() or item.winfo_rooty() + item.winfo_height() > top + root.winfo_height()
                or (item.winfo_class() not in ('Text', 'TEntry') and item.winfo_width() < item.winfo_reqwidth()) or item.winfo_height() < min(20, item.winfo_reqheight())]

    def test_pantallas_de_referencia(self):
        long = ' '.join(['Explicación larga que ocupa varias líneas.'] * 5)
        for width, height, scale, area in SCREENS:
            with self.subTest(pantalla=f'{width}x{height}', escalado=scale):
                root = app.tk.Tk()
                normal = root.tk.call('tk', 'scaling')
                try:
                    root.withdraw()
                    root.tk.call('tk', 'scaling', scale * 96 / 72)
                    window = app.App(root, area)
                    visible(root)
                    self.assertAlmostEqual(window.scale, scale, places=1)
                    self.assertTrue(root.winfo_width() <= area[2] and root.winfo_height() + 32 * scale <= area[3])
                    for detail in ('', long):
                        window.show('Windows bloqueó el motor de transcripción', detail, 'error')
                        self.assertEqual((window.scrolls, self.outside(root, self.controls(window))), ((False, False), []))
                    window.job, window.files, window.leftovers = ('a.wav', 'b', 'es', 'auto'), dict(txt='C:\\Pruebas\\a.txt'), ['C:\\Pruebas\\' + 'resto largo ' * 9 + '.tmp'] * 3
                    window.show_saved()
                    self.assertEqual((window.scrolls, self.outside(root, [*self.controls(window), window.details_button])), ((False, False), []))
                    self.assertIsNotNone(window.detail.bbox(window.detail.search('Pueden quedar', '1.0')))
                finally:
                    root.tk.call('tk', 'scaling', normal)  # Tk comparte la densidad entre las ventanas del proceso
                    root.destroy()

    def test_la_vista_previa_absorbe_el_espacio(self):
        visible(self.root)
        sizes = []
        for size in ('1000x640', '1300x800'):
            self.root.geometry(size)
            self.root.update()
            sizes.append([(item.winfo_width(), item.winfo_height()) for item in (self.window.preview, self.window.start_button)])
        self.assertEqual((sizes[1][0][0] - sizes[0][0][0], sizes[1][0][1] - sizes[0][0][1]), (300, 160))
        self.assertEqual(sizes[0][1], sizes[1][1])

    def test_ventana_pequena_permite_llegar_a_todo(self):
        self.root.minsize(1, 1)
        self.root.geometry('480x300')
        visible(self.root)
        self.assertEqual(self.window.scrolls, (True, True))
        for item in (self.window.help_button, self.window.source_entry, self.window.cancel_button, self.window.preview):
            self.window.reveal(mock.Mock(widget=item))
            self.root.update()
            x, y = item.winfo_rootx() - self.root.winfo_rootx(), item.winfo_rooty() - self.root.winfo_rooty()
            self.assertTrue(-1 <= x < 480 and -1 <= y < 300, (str(item), x, y))
        self.root.geometry('1000x640')
        self.root.update()
        self.wait(lambda: self.window.scrolls == (False, False), 5)

    def test_orden_del_teclado(self):
        visible(self.root)
        window = self.window
        window.files = dict(txt='a.txt')
        window.controls(working=False)
        order, item = [], window.source_entry
        for _ in range(11):
            order.append(item)
            item = item.tk_focusNext()
        self.assertEqual(order, [window.source_entry, window.source_button, window.destination_entry, window.destination_button, window.language_box,
                                 window.mode_box, window.start_button, window.preview, window.text_button, window.folder_button, window.help_button])
        self.assertEqual(item, window.source_entry)
        window.source_button.focus_force()  # Tk solo entrega las teclas a la ventana activa
        self.root.update()
        with mock.patch.object(app.filedialog, 'askopenfilename', return_value='') as chooser:
            window.source_button.event_generate('<Return>')
        chooser.assert_called_once()

    def test_ruta_larga(self):
        name = 'Reunión de coordinación ñ 日本語 ' + 'muy larga ' * 12 + 'final.mp4'
        path = 'C:\\' + 'Carpeta con espacios\\' * 8 + name
        visible(self.root)
        width = self.window.page.winfo_reqwidth()
        self.window.source.set(path)
        self.root.update()
        self.window.destination.set(path)
        self.root.update()
        self.assertEqual((self.window.source_entry.xview()[1], self.window.destination_entry.xview()[1]), (1, 1), 'se ve el final de la ruta')
        label = self.window.source_name['text']
        self.assertTrue(label.startswith('Archivo: Reunión de coordinación') and label.endswith('final.mp4'))
        self.assertEqual((self.window.source.get(), self.window.page.winfo_reqwidth()), (path, width))
        self.window.job = (path, 'C:\\x', 'es', 'auto')
        self.window.describe_task()
        self.window.show('Transcribiendo')
        self.assertEqual(self.outside(self.root, self.controls(self.window)), [])
        self.root.geometry('800x520')
        self.root.update()
        self.assertEqual((self.window.scrolls, self.outside(self.root, self.controls(self.window))), ((False, False), []))

    def test_vista_previa(self):
        visible(self.root)
        preview = self.window.preview
        for number in range(80):
            self.window.add_text(f'línea {number}')
        self.root.update()
        self.assertEqual(preview.yview()[1], 1, 'sigue el texto nuevo')
        preview.yview_moveto(0.2)
        self.root.update()
        position = preview.index('@0,0')
        self.window.add_text('una más')
        self.root.update()
        self.assertEqual(preview.index('@0,0'), position, 'respeta la posición de lectura')
        self.root.geometry('900x560')
        self.root.update()
        self.assertFalse(self.window.follow, 'cambiar el tamaño tampoco la mueve')
        preview.see('end')
        self.root.update()
        for size in ('820x480', '1000x640', '820x480'):
            self.root.geometry(size)
            self.root.update()
            self.window.add_text(f'tras cambiar a {size}')
            self.root.update()
            self.assertEqual(preview.yview()[1], 1, 'si seguía el final, lo sigue tras cambiar de tamaño')
        text = preview.get('1.0', 'end-1c')
        preview.focus_force()
        self.root.update()
        preview.event_generate('<Control-a>')
        self.assertEqual((preview.get('sel.first', 'sel.last'), str(preview['state'])), (text, 'disabled'))
        with mock.patch.object(app.tk.Text, 'event_generate') as copy:
            preview.winfo_children()[0].invoke(0)
        copy.assert_called_once_with('<<Copy>>')

    def test_estado_inicial(self):
        self.assertEqual((self.window.language.get(), app.MODES[self.window.mode.get()]), ('Español', 'auto'))
        self.assertEqual(self.window.status.get(), 'Listo para empezar')
        self.assertNotIn('instalado', self.message())
        self.assertIn('pulsa Transcribir', self.message())
        self.window.source.set('')
        self.assertIn('Elige un archivo', self.message())
        for label, code in app.MODES.items():
            self.window.mode.set(label)
            self.assertEqual(self.window.mode_hint['text'], app.MODE_HINTS[code])

    def test_ayuda(self):
        visible(self.root)
        self.window.show_help()
        first = self.window.help
        self.window.show_help()
        self.assertIs(self.window.help, first, 'no se abren dos ayudas')
        self.root.update()
        x, y, width, height = app.work_area(self.root.winfo_id())
        self.assertTrue(x <= first.winfo_rootx() and first.winfo_rootx() + first.winfo_width() <= x + width and y <= first.winfo_rooty() and first.winfo_rooty() + first.winfo_height() <= y + height)
        text = ' '.join(title + body for title, body in app.HELP)
        for word in ('TXT', 'MD', 'SRT', 'OneDrive', 'GPU NVIDIA', 'versión autorizada', 'Automático'):
            self.assertIn(word, text)
        first.event_generate('<Escape>')
        self.root.update()
        self.assertFalse(first.winfo_exists())


class Avisos(CasoVentana):
    """04A, R1: los avisos de archivos incompletos se ven, se pueden consultar enteros y no se pierden."""
    folder = Path('C:/Pruebas') / ('Carpeta de destino larga ' * 5 + 'fin')
    name = 'Informe de actividad ' * 3 + 'final_transcripcion_2'
    remains = [str(folder / (name + '.1.tmp')), str(folder / (name + '.2.tmp')), str(folder / 'c, con coma.tmp'), str(folder / 'd.tmp')]

    def complete(self, leftovers, closing=False, folder=None):
        folder = folder or self.folder
        self.window.job = ('prueba.wav', str(folder), 'es', 'auto')
        self.window.close_after = closing
        self.window.handle(dict(done='a.md', files={kind: str(folder / f'{self.name}.{kind}') for kind in ('txt', 'md', 'srt')}, leftovers=leftovers,
                                device='cpu', note='Se cambió a CPU: La GPU NVIDIA no tiene memoria suficiente.'))
        self.window.handle(dict(exit=0, details=''))
        self.root.update()

    def small(self, size='800x560'):
        visible(self.root)
        self.root.geometry(size)
        self.root.update()

    def on_screen(self, widget, text=None):
        """Lo que se ve de verdad: dentro de la ventana y, en un texto, dentro de su parte visible."""
        self.root.update()
        x, y = widget.winfo_rootx() - self.root.winfo_rootx(), widget.winfo_rooty() - self.root.winfo_rooty()
        inside = widget.winfo_ismapped() and x >= 0 and y >= 0 and x + widget.winfo_width() <= self.root.winfo_width() and y + widget.winfo_height() <= self.root.winfo_height()
        if text is None or not inside:
            return bool(inside)
        start = widget.search(text, '1.0')
        return bool(start and widget.bbox(start) and widget.bbox(f'{start}+{len(text) - 1}c'))

    def check_notice(self, success=True):
        """El aviso se ve sin desplazarse, y sus rutas se consultan y copian con el teclado."""
        self.assertTrue(self.on_screen(self.window.detail, 'Pueden quedar archivos incompletos'), 'el aviso no está a la vista')
        self.assertTrue(self.on_screen(self.window.details_button), 'el acceso a las rutas no está a la vista')
        for path in self.remains:
            self.assertIn(path, self.message())
        self.assertIn('Revísalos antes de borrarlos', self.message())
        self.assertEqual((self.window.progress['value'], self.window.percent.get()), (100, '100 %') if success else (0, ''))
        button = self.window.details_button
        self.assertEqual(button, self.window.start_button.tk_focusNext(), 'se llega con el tabulador')
        button.focus_force()
        self.root.update()
        button.event_generate('<Return>')
        self.root.update()
        dialog = self.window.details
        text, copy = dialog.reader
        content = text.get('1.0', 'end')
        for expected in [self.window.status.get(), *self.remains]:
            self.assertIn(expected, content)
        with mock.patch.object(app.tk.Tk, 'clipboard_clear'), mock.patch.object(app.tk.Tk, 'clipboard_append') as copied:
            copy.invoke()
        self.assertEqual(copied.call_args.args[0], content.strip())
        dialog.event_generate('<Escape>')
        self.root.update()
        self.assertFalse(dialog.winfo_exists())

    def test_a_la_vista_desde_el_principio(self):
        for size in ('800x560', '1040x680'):
            with self.subTest(size=size):
                self.small(size)
                self.complete(self.remains)
                self.assertEqual(self.window.status.get(), 'Transcripción terminada')
                self.assertIn(f'«{self.name}»', self.message())
                self.assertIn('Se cambió a CPU', self.message())
                self.check_notice()

    def test_sin_restos_no_hay_aviso(self):
        self.small()
        self.complete([], folder=self.tmp)
        self.assertNotIn('incompletos', self.message())

    def test_apertura_fallida_conserva_el_aviso(self):
        self.small()
        self.complete(self.remains)
        for button, reason in ((self.window.text_button, 'No se pudo abrir el texto'), (self.window.folder_button, 'No se pudo abrir la carpeta')):
            with self.subTest(reason=reason), mock.patch.object(app.os, 'startfile', side_effect=OSError(1155, 'x')):
                button.invoke()  # el TXT tampoco existe: se movió
                self.assertTrue(self.on_screen(self.window.detail, reason), 'el motivo no está a la vista')
                self.assertIn(f'«{self.name}»', self.message())
                self.assertIn(str(self.folder), self.message())
                self.check_notice()
                self.assertEqual(self.window.status.get(), 'Transcripción terminada')

    def test_cierre_pedido_durante_el_guardado(self):
        self.small()
        with mock.patch.object(self.root, 'destroy') as destroy:
            self.complete(self.remains, closing=True)
            destroy.assert_not_called()
            self.check_notice()
            self.window.close()
            destroy.assert_called_once()  # después se cierra con normalidad
            destroy.reset_mock()
            self.complete([], closing=True, folder=self.tmp)
            destroy.assert_called_once()  # un éxito limpio se cierra solo

    def test_error_de_guardado_con_restos(self):
        self.small()
        reason = 'No se pudieron guardar los resultados. El disco está lleno.'
        self.window.job, self.window.close_after = ('prueba.wav', str(self.folder), 'es', 'cpu'), True
        with mock.patch.object(self.root, 'destroy') as destroy:
            self.window.handle(dict(error=reason + worker.describe(self.remains), code='guardado'))
            self.window.handle(dict(exit=1, details=''))
            destroy.assert_not_called()
        self.check_failed('No se pudieron guardar los resultados')
        self.assertTrue(self.on_screen(self.window.detail, 'El disco está lleno.'))
        self.check_notice(success=False)
        self.assertEqual(self.message().count(self.remains[0]), 1)
        self.window.destination.set(str(self.tmp))
        self.assertIn(self.remains[0], self.message(), 'editar un campo no retira el aviso')

    def test_mensaje_largo_sin_restos_tambien_se_consulta(self):
        self.small()
        self.window.show('No se completó la transcripción', 'Explicación larga con varias líneas. ' * 20 + 'FINAL', 'error')
        self.assertTrue(self.on_screen(self.window.details_button))
        self.window.show('Listo', 'breve')
        self.assertFalse(self.window.details_button.winfo_ismapped())

    def test_diagnostico_sin_rutas(self):
        app.diagnostics_file().unlink(missing_ok=True)
        self.complete(self.remains)
        line = app.diagnostics_file().read_text(encoding='utf-8')
        self.assertIn('restos=4', line)
        for private in ('Carpeta', 'Informe', '.tmp', '\\'):
            self.assertNotIn(private, line)


class Estados(CasoVentana):
    """04A, R2: la vista previa y los mensajes corresponden siempre al mismo trabajo."""
    def check_empty(self, title):
        self.check_failed(title)
        self.assertEqual((self.text(), self.window.task.get(), self.window.files), ('', '', None))
        self.assertTrue(self.window.placeholder.winfo_manager())

    def test_validacion_fallida_tras_un_exito_y_reintento(self):
        window, good = self.window, (self.window.source.get(), self.window.destination.get())
        self.start('normal', 'cpu')
        self.wait(self.finished)
        saved = {path: path.read_bytes() for path in self.files()}
        for source, target, title in ((str(self.tmp / 'no existe.wav'), good[1], 'Elige un archivo de audio o video'),
                                      (good[0], 'relativa', 'No se puede guardar en esa carpeta')):
            with self.subTest(title=title):
                window.source.set(good[0])
                window.destination.set(good[1])
                self.start('normal', 'cpu')
                self.wait(self.finished)
                self.assertTrue(self.text())
                window.source.set(source)
                window.destination.set(target)
                window.start()
                self.check_empty(title)
                self.assertEqual((window.source.get(), window.destination.get()), (source, target))
        window.destination.set(good[1])
        window.start()
        self.wait(self.finished)
        self.check_finished('CPU')
        self.assertIn('«voz_transcripcion_4»', self.message())
        self.assertEqual({path: path.read_bytes() for path in saved}, saved)

    def test_validacion_fallida_tras_cancelar_con_texto(self):
        self.start('lento', 'cpu')
        self.wait(self.text)
        self.window.cancel()
        self.wait(self.finished)
        self.assertTrue(self.text())
        self.window.source.set('')
        self.window.start()
        self.check_empty('Elige un archivo de audio o video')

    def test_editar_tras_un_exito_conserva_el_resultado(self):
        self.start('normal', 'cpu')
        self.wait(self.finished)
        before = self.message(), self.text(), self.window.files
        self.window.source.set('')
        self.window.source.set('C:\\otro.wav')
        self.window.destination.set('')
        self.assertEqual((self.message(), self.text(), self.window.files), before)
        self.check_finished('CPU')

    def test_corregir_el_campo_retira_la_validacion(self):
        window, good = self.window, (self.window.source.get(), self.window.destination.get())
        cases = ((window.source, '', good[0], window.source_entry, window.destination, good[1] + ' otra'),
                 (window.source, 'C:\\no existe.wav', good[0], window.source_entry, window.destination, good[1]),
                 (window.destination, '', good[1], window.destination_entry, window.source, good[0]))
        for field, wrong, right, entry, other, value in cases:
            with self.subTest(wrong=wrong):
                field.set(wrong)
                window.start()
                title = window.status.get()
                self.check_failed(title)
                other.set(value)
                self.assertEqual((window.status.get(), str(entry['style'])), (title, 'Wrong.TEntry'), 'editar el otro campo no lo resuelve')
                with mock.patch.object(app.os, 'stat', side_effect=AssertionError('consulta el disco al escribir')):
                    for end in (1, len(right) // 2, len(right)):
                        field.set(right[:end])
                self.assertEqual((window.status.get(), str(entry['style'])), ('Listo para empezar', 'TEntry'))
                self.assertIn('Confirma la carpeta', self.message())
                self.assertNotIn('Detalles', self.message())
        self.start('normal', 'cpu')
        self.wait(self.finished)
        self.check_finished('CPU')

    def test_un_intento_nuevo_retira_la_marca_del_anterior(self):
        self.start('escritura', 'cpu')
        self.wait(self.finished)
        self.check_failed('No se pudieron guardar los resultados')
        self.assertEqual(str(self.window.destination_entry['style']), 'Wrong.TEntry')
        self.start('normal', 'cpu')
        self.wait(self.finished)
        self.check_finished('CPU')
        self.assertEqual([str(entry['style']) for entry in (self.window.source_entry, self.window.destination_entry)], ['TEntry'] * 2)

    def test_corregir_no_retira_los_errores_del_motor(self):
        with mock.patch.object(app.subprocess, 'Popen', side_effect=OSError(22, 'x', None, 4551)):
            self.start('normal', 'cpu')
        blocked = self.message()
        self.window.source.set('C:\\otro.wav')
        self.window.destination.set('C:\\otra')
        self.assertEqual(self.message(), blocked)
        self.assertIn('4551', blocked)


class Diagnostico(CasoVentana):
    def test_solo_codigos_y_tamano_limitado(self):
        path = app.diagnostics_file()
        path.unlink(missing_ok=True)
        self.assertNotIn(ROOT, path.parents)
        self.start('memoria_mitad', 'auto')
        self.wait(self.finished)
        self.start('cierre_inesperado', 'gpu')
        self.wait(self.finished)
        lines = path.read_text(encoding='utf-8').splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn('resultado=cambio_cpu motivo=gpu_memoria', lines[0])
        self.assertIn('resultado=correcto solicitado=auto dispositivo=cpu', lines[1])
        self.assertIn('resultado=motor_detenido numero=3', lines[2])
        for private in ('voz', 'salida', str(self.tmp), 'Users', 'cpu número', 'out of memory', '\\'):
            self.assertNotIn(private, '\n'.join(lines))
        for _ in range(250):
            app.record(resultado='x')
        self.assertEqual(len(path.read_text(encoding='utf-8').splitlines()), 200)

    def test_no_impide_transcribir(self):
        with mock.patch.object(app, 'diagnostics_file', return_value=self.tmp / 'voz.wav' / 'imposible.txt'):
            self.start('normal', 'cpu')
            self.wait(self.finished)
        self.check_finished('CPU')


if __name__ == '__main__':
    unittest.main()
