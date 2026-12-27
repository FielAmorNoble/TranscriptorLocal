"""R2: el guardado no reemplaza ni borra archivos ajenos. Datos sintéticos y carpetas temporales."""
import ctypes
import os
import shutil
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ganchos import EXTENSIONS, intercept
from integracion_simultanea import recognized, verify_set
from test_rapidas import ROWS, TempCase, worker

FINAL = ('escribir', 'publicar')  # operaciones sobre un nombre definitivo
FOREIGN = b'archivo de otro programa'


def rows(word):
    return [dict(start=i * 2.0, end=i * 2.0 + 1.5, text=f'{word} {i}') for i in range(200)]


class Guardado(TempCase):
    def names(self):
        return sorted(path.name for path in self.tmp.iterdir())

    def check_set(self, base, word):
        """Conjunto completo y sin mezcla."""
        for ext in EXTENSIONS:
            text = (self.tmp / (base + ext)).read_text(encoding='utf-8')
            self.assertEqual(sum(text.count(f'{word} {i}\n') + text.count(f'{word} {i} ') for i in range(200)), 200, base + ext)
            for other in {'uno', 'dos'} - {word}:
                self.assertNotIn(other, text)

    def test_archivo_ajeno_que_aparece_al_guardar(self):
        for ext in EXTENSIONS:
            with self.subTest(ext=ext):
                for path in self.tmp.iterdir():
                    path.unlink()
                foreign = self.tmp / f'a_transcripcion{ext}'

                def appear(action, current, path):
                    if action in FINAL and path == foreign and not foreign.exists():
                        with open(os.open(foreign, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_BINARY), 'wb') as file:
                            file.write(FOREIGN)
                with intercept(appear):
                    result = worker.export(rows('uno'), 'a.mp4', self.tmp)
                self.assertEqual(foreign.read_bytes(), FOREIGN, 'el archivo ajeno se conserva')
                self.assertEqual(Path(result).name, 'a_transcripcion_2.md')
                self.check_set('a_transcripcion_2', 'uno')
                self.assertEqual(len(self.names()), 4)

    def test_archivo_ajeno_y_error_de_escritura(self):
        for ext in EXTENSIONS:
            with self.subTest(ext=ext):
                for path in self.tmp.iterdir():
                    path.unlink()
                foreign = self.tmp / f'a_transcripcion{ext}'

                def fail(action, current, path):
                    if action in FINAL and path == foreign:
                        if not foreign.exists():
                            os.close(os.open(foreign, os.O_CREAT | os.O_EXCL))
                        raise OSError(28, 'No space left on device')
                with intercept(fail), self.assertRaises(OSError):
                    worker.export(rows('uno'), 'a.mp4', self.tmp)
                self.assertEqual(self.names(), [foreign.name], 'solo queda el archivo ajeno')

    def test_dos_guardados_simultaneos(self):
        barrier, waited, results, errors = threading.Barrier(2, timeout=20), set(), {}, []

        def together(action, ext, path):
            """Los dos trabajos eligen nombre y solo entonces continúan, a la vez."""
            me = threading.get_ident()
            if action in FINAL and (me, ext) not in waited and len([w for w in waited if w[0] == me]) == 0:
                waited.add((me, ext))
                barrier.wait()

        def save(word):
            try:
                results[word] = Path(worker.export(rows(word), 'a.mp4', self.tmp)).stem
            except Exception as error:
                errors.append(error)
        with intercept(together):
            threads = [threading.Thread(target=save, args=(word,)) for word in ('uno', 'dos')]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(40)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(results.values()), ['a_transcripcion', 'a_transcripcion_2'])
        for word, base in results.items():
            self.check_set(base, word)
        self.assertEqual(len(self.names()), 6)

    def test_fallo_en_cada_salida(self):
        (self.tmp / 'a_transcripcion_2.txt').write_bytes(FOREIGN)
        for actions in (('preparar',), FINAL):
            for ext in EXTENSIONS:
                for error in (OSError(28, 'No space left on device'), PermissionError(13, 'denegado')):
                    with self.subTest(actions=actions, ext=ext, error=type(error).__name__):
                        reached = []

                        def fail(action, current, path):
                            if action in actions and current == ext:
                                reached.append(path)
                                raise error
                        with intercept(fail), self.assertRaises(OSError):
                            worker.export(rows('uno'), 'a.mp4', self.tmp)
                        self.assertTrue(reached)
                        self.assertEqual(self.names(), ['a_transcripcion_2.txt'])
        self.assertEqual((self.tmp / 'a_transcripcion_2.txt').read_bytes(), FOREIGN)

    def test_limpieza_fallida_se_comunica(self):
        def fail(action, ext, path):
            if action in FINAL and ext == '.srt':
                raise OSError(28, 'No space left on device')
            if action == 'borrar' and ext == '.md':
                raise PermissionError(13, 'en uso')
        leftovers = []
        with intercept(fail), self.assertRaises(OSError):
            worker.export(rows('uno'), 'a.mp4', self.tmp, leftovers)
        self.assertEqual([Path(path).name for path in leftovers], self.names(), 'lo que queda es lo que se comunica')
        self.assertEqual(len(leftovers), 1)

    def test_retirada_fallida_tras_una_colision(self):
        foreign = self.tmp / 'a_transcripcion.srt'

        def collide(action, ext, path):
            if action in FINAL and path == foreign and not foreign.exists():
                os.close(os.open(foreign, os.O_CREAT | os.O_EXCL))
            if action == 'retirar' and ext == '.md':
                raise PermissionError(13, 'en uso')
        leftovers = []
        with intercept(collide):
            result = worker.export(rows('uno'), 'a.mp4', self.tmp, leftovers)
        self.assertEqual(Path(result).stem, 'a_transcripcion_2')
        self.check_set('a_transcripcion_2', 'uno')
        self.assertEqual([Path(path).name for path in leftovers], ['a_transcripcion.md'])
        self.assertEqual((foreign.read_bytes(), len(self.names())), (b'', 5))

    def test_retirada_y_nuevo_temporal_fallidos(self):
        foreign, prepared = self.tmp / 'a_transcripcion.srt', []

        def collide(action, ext, path):
            if action in FINAL and path == foreign and not foreign.exists():
                foreign.write_bytes(FOREIGN)
            if ext == '.md' and action in ('retirar', 'preparar'):
                prepared.append(path)
                if len(prepared) > 1:
                    raise PermissionError(13, 'en uso')
        leftovers = []
        with intercept(collide), self.assertRaises(OSError):
            worker.export(rows('uno'), 'a.mp4', self.tmp, leftovers)
        self.assertEqual([Path(path).name for path in leftovers], ['a_transcripcion.md'])
        self.assertEqual((self.names(), foreign.read_bytes()), (['a_transcripcion.md', 'a_transcripcion.srt'], FOREIGN))

    def test_no_retira_un_archivo_propio_ya_sustituido(self):
        """Otro programa borra nuestro MD recién publicado y crea el suyo antes de que falle el SRT."""
        mine = self.tmp / 'a_transcripcion.md'

        def swap(action, ext, path):
            if action in FINAL and ext == '.srt':
                other = self.tmp / 'otro'
                other.write_bytes(FOREIGN)
                os.replace(other, mine)
                raise OSError(28, 'No space left on device')
        with intercept(swap), self.assertRaises(OSError):
            worker.export(rows('uno'), 'a.mp4', self.tmp)
        self.assertEqual((self.names(), mine.read_bytes()), (['a_transcripcion.md'], FOREIGN))

    def test_bloqueo_momentaneo(self):
        """Un antivirus que retiene un instante el archivo no hace perder la transcripción."""
        blocked = []

        def block(action, ext, path):
            if action == 'publicar' and ext == '.txt' and len(blocked) < 2:
                blocked.append(path)
                raise PermissionError(13, 'en uso')
        with intercept(block):
            result = worker.export(rows('uno'), 'a.mp4', self.tmp)
        self.assertEqual((Path(result).stem, len(blocked), len(self.names())), ('a_transcripcion', 2, 3))

    def test_mismo_contenido_que_antes(self):
        """Los bytes son los de la versión 03: codificación, finales de línea y formato."""
        result = Path(worker.export(ROWS, 'C:/videos/Reunión año.mp4', self.tmp))
        srt = result.with_suffix('.srt').read_bytes()
        self.assertTrue(srt.startswith('1\r\n00:00:00,000 --> 00:00:02,500\r\nCanción'.encode()))
        self.assertTrue(all(result.with_suffix(ext).read_bytes().endswith(b'\r\n') for ext in EXTENSIONS))
        self.assertFalse(srt.startswith(b'\xef\xbb\xbf'))


class Reintentos(TempCase):
    """03B: qué ocurre con el archivo durante las pausas de reintento. Los bloqueos son reales: un lector abierto."""
    def scenario(self, blocked, trigger, collision, during, pause=1):
        """Bloquea la salida `blocked` ya publicada y provoca un problema al publicar `trigger`.

        En la pausa número `pause` libera el bloqueo y llama a during(ruta). Devuelve (resultado o error, restos).
        """
        paths = {ext: self.tmp / f'a_transcripcion{ext}' for ext in EXTENSIONS}
        locks, pauses, leftovers = [], [], []

        def before(action, ext, path):
            if action == 'publicar' and path == paths[trigger] and not locks:
                locks.append(open(paths[blocked], 'rb'))
                if not collision:
                    raise OSError(28, 'No space left on device')
                path.write_bytes(FOREIGN)

        def sleep(seconds):
            pauses.append(seconds)
            if len(pauses) == pause:
                locks[0].close()
                during(paths[blocked])
        try:
            with intercept(before), mock.patch.object(worker.time, 'sleep', sleep):
                result = worker.export(rows('uno'), 'a.mp4', self.tmp, leftovers)
        except OSError as error:
            result = error
        finally:
            for lock in locks:
                lock.close()
        self.assertGreaterEqual(len(pauses), pause, 'no se alcanzó la pausa')
        return result, leftovers

    def replace(self, path):
        other = self.tmp / 'otro'
        other.write_bytes(FOREIGN)
        os.replace(other, path)

    def foreign_files(self):
        return sorted(path.name for path in self.tmp.iterdir() if path.read_bytes() == FOREIGN)

    def every_case(self, during, foreign):
        """foreign(collision, blocked, trigger) da los nombres ajenos que deben quedar."""
        for blocked, trigger in (('.md', '.txt'), ('.md', '.srt'), ('.txt', '.srt')):
            for collision in (False, True):
                for pause in (1, 2, 3):
                    with self.subTest(blocked=blocked, trigger=trigger, collision=collision, pause=pause):
                        for path in self.tmp.iterdir():
                            path.unlink()
                        result, leftovers = self.scenario(blocked, trigger, collision, during, pause)
                        self.check(collision, result, leftovers, [f'a_transcripcion{ext}' for ext in foreign(collision, blocked, trigger)])

    def check(self, collision, result, leftovers, foreign):
        """Los ajenos siguen en su ruta y no aparecen en otra. El conjunto propio está completo o no existe."""
        self.assertEqual(self.foreign_files(), sorted(foreign))
        self.assertEqual(leftovers, [], 'no se señala como propio lo que no lo es')
        if collision:
            self.assertEqual(Path(result).name, 'a_transcripcion_2.md')
            Guardado.check_set(self, 'a_transcripcion_2', 'uno')
        else:
            self.assertIsInstance(result, OSError)
        self.assertEqual(len(list(self.tmp.iterdir())), len(foreign) + (3 if collision else 0))

    def test_sustituido_en_la_pausa(self):
        self.every_case(self.replace, lambda collision, blocked, trigger: [blocked, trigger] if collision else [blocked])

    def test_reescrito_en_la_pausa(self):
        """El otro programa escribe en el mismo archivo, que conserva su identificador."""
        self.every_case(lambda path: path.write_bytes(FOREIGN), lambda collision, blocked, trigger: [blocked, trigger] if collision else [blocked])

    def test_desaparecido_en_la_pausa(self):
        self.every_case(os.remove, lambda collision, blocked, trigger: [trigger] if collision else [])

    def test_bloqueo_real_sin_sustitucion(self):
        self.every_case(lambda path: None, lambda collision, blocked, trigger: [trigger] if collision else [])

    def publish_blocked(self, ext, during):
        """Bloquea el temporal de `ext` justo antes de publicarlo y llama a during(temporal) en la primera pausa."""
        temporary, locks, pauses = {}, [], []

        def before(action, current, path):
            if action == 'preparar':
                temporary.setdefault(current, path)
            if action == 'publicar' and current == ext and not locks:
                locks.append(open(temporary[ext], 'rb'))

        def sleep(seconds):
            pauses.append(seconds)
            if len(pauses) == 1:
                locks[0].close()
                during(temporary[ext])
        with intercept(before), mock.patch.object(worker.time, 'sleep', sleep):
            result = worker.export(rows('uno'), 'a.mp4', self.tmp)
        self.assertTrue(pauses)
        return Path(result).stem, temporary[ext]

    def test_temporal_sustituido_antes_de_publicar(self):
        for ext in EXTENSIONS:
            for change in (self.replace, os.remove):
                with self.subTest(ext=ext, change=change.__name__):
                    for path in self.tmp.iterdir():
                        path.unlink()
                    base, temporary = self.publish_blocked(ext, change)
                    foreign = [temporary.name] if change == self.replace else []
                    self.assertEqual(self.foreign_files(), foreign)
                    Guardado.check_set(self, base, 'uno')
                    self.assertEqual(len(list(self.tmp.iterdir())), 3 + len(foreign))

    def test_salida_ya_publicada_y_sustituida_mientras_espera_otra(self):
        """Un MD ajeno no puede acabar formando parte de una exportación con éxito."""
        for change in (self.replace, lambda path: path.write_bytes(FOREIGN)):
            with self.subTest():
                for path in self.tmp.iterdir():
                    path.unlink()
                base, _ = self.publish_blocked('.srt', lambda _: change(self.tmp / 'a_transcripcion.md'))
                self.assertEqual((base, self.foreign_files()), ('a_transcripcion_2', ['a_transcripcion.md']))
                Guardado.check_set(self, base, 'uno')
                self.assertEqual(len(list(self.tmp.iterdir())), 4)

    def test_sustitucion_continua(self):
        """Si otro programa sustituye siempre los archivos, se informa en vez de repetir sin fin."""
        count = []

        def before(action, ext, path):
            if action == 'publicar' and ext == '.srt':
                count.append(path)
                if len(count) > 200:
                    raise RuntimeError('bucle')
                self.replace(path.with_suffix('.md'))
        with intercept(before), self.assertRaises(OSError):
            worker.export(rows('uno'), 'a.mp4', self.tmp)
        self.assertEqual(len(self.foreign_files()), len(count))
        self.assertEqual(len(list(self.tmp.iterdir())), len(count), 'solo quedan los ajenos')

    def test_temporal_a_medias(self):
        """Un temporal propio que no llegó a completarse también se retira."""
        real = open

        def partial(path, *args, **options):
            file = real(path, *args, **options)
            if str(path).endswith('.txt.tmp') and 'x' in args[0]:
                file.write('a' if 'b' not in args[0] else b'a')
                file.flush()
                write = mock.Mock(side_effect=OSError(28, 'No space left on device'))
                wrapper = mock.MagicMock(wraps=file, write=write, fileno=file.fileno)
                wrapper.__enter__.return_value = wrapper
                wrapper.__exit__.side_effect = lambda *_: file.close()
                return wrapper
            return file
        with mock.patch.object(worker, 'open', partial, create=True), self.assertRaises(OSError):
            worker.export(rows('uno'), 'a.mp4', self.tmp)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def exclusive(self, path):
        """Abre un archivo sin compartirlo: nadie más puede leerlo, moverlo ni borrarlo."""
        create = ctypes.windll.kernel32.CreateFileW
        create.restype = ctypes.c_void_p
        handle = create(str(path), 0x80000000, 0, None, 3, 0, None)
        self.assertNotEqual(handle, ctypes.c_void_p(-1).value)
        return lambda: ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))

    def test_bloqueo_exclusivo_que_no_termina(self):
        """Si ya no se puede ni comprobar un archivo, se deja donde está, se comunica y se guarda con otro número."""
        for ext in ('.md', '.srt'):  # ya publicado y todavía temporal
            with self.subTest(ext=ext):
                for path in self.tmp.iterdir():
                    path.unlink()
                current, release = {}, []

                def before(action, kind, path):
                    if action == 'preparar':
                        current.setdefault(kind, path)
                    if action == 'publicar' and kind == '.txt' and not release:
                        (self.tmp / 'a_transcripcion.txt').write_bytes(FOREIGN)
                        locked = self.tmp / 'a_transcripcion.md' if ext == '.md' else current[ext]
                        release.append(self.exclusive(locked))
                        current['bloqueado'] = locked
                leftovers = []
                try:
                    with intercept(before), mock.patch.object(worker.time, 'sleep'):
                        result = worker.export(rows('uno'), 'a.mp4', self.tmp, leftovers)
                finally:
                    release[0]()
                self.assertEqual(leftovers, [str(current['bloqueado'])])
                Guardado.check_set(self, Path(result).stem, 'uno')
                self.assertEqual((Path(result).stem, len(list(self.tmp.iterdir()))), ('a_transcripcion_2', 5))


class Verificador(TempCase):
    """El verificador de la prueba simultánea detecta mezclas entre dos trabajos con textos distintos."""
    def setUp(self):
        super().setUp()
        self.segments, self.bases = {}, {}
        for word in ('uno', 'dos'):
            own = [dict(start=i * 20.0, end=i * 20.0 + 1.9996, text=f'{word}  frase, {i}: ¿qué?') for i in range(6)]
            events = [{'text': '[00:00:00] intento descartado'}, {'restart': True}]
            events += [{'text': f'[{worker.stamp(row["start"])}] {row["text"]}'} for row in own]
            self.segments[word] = recognized(events)
            self.bases[word] = Path(worker.export(own, 'a.mp4', self.tmp)).with_suffix('')

    def test_conjuntos_correctos(self):
        for word in ('uno', 'dos'):
            self.assertEqual(len(self.segments[word]), 6)
            self.assertEqual(verify_set(self.segments[word], self.bases[word]), [])

    def test_intercambio_deliberado(self):
        for ext in EXTENSIONS:
            with self.subTest(ext=ext):
                one, two = (Path(str(self.bases[word]) + ext) for word in ('uno', 'dos'))
                spare = self.tmp / 'x'
                for source, target in ((one, spare), (two, one), (spare, two)):
                    shutil.move(source, target)
                self.assertEqual([verify_set(self.segments[word], self.bases[word]) for word in ('uno', 'dos')], [[ext], [ext]])
                for source, target in ((one, spare), (two, one), (spare, two)):
                    shutil.move(source, target)
        self.assertEqual(verify_set(self.segments['uno'], self.bases['dos']), ['.txt', '.md', '.srt'])

    def test_mezcla_parcial_tiempos_y_ausencia(self):
        srt, md, txt = (Path(str(self.bases['uno']) + ext) for ext in ('.srt', '.md', '.txt'))
        for path, old, new in ((srt, 'uno frase, 3', 'dos frase, 3'), (srt, '00:00:40,000 -->', '00:00:39,000 -->'),
                               (md, '**[00:00:40]**', '**[00:00:41]**'), (txt, 'frase, 5', 'frase, 4')):
            with self.subTest(path=path.suffix, old=old):
                original = path.read_bytes()
                text = original.decode().replace('uno  frase', 'uno frase')
                self.assertIn(old, text)
                path.write_bytes(text.replace(old, new).encode())
                self.assertEqual(verify_set(self.segments['uno'], self.bases['uno']), [path.suffix])
                path.write_bytes(original)
        txt.unlink()
        self.assertTrue(verify_set(self.segments['uno'], self.bases['uno']))
        self.assertTrue(verify_set([], self.bases['dos']))


if __name__ == '__main__':
    unittest.main()
