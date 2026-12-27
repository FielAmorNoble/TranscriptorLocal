"""D03: compara dos transcripciones del mismo archivo. Solo muestra métricas, nunca el texto.

  python comparar_salidas.py <carpeta A> <carpeta B>
"""
import difflib
import json
import re
import sys
import unicodedata
from pathlib import Path

sys.dont_write_bytecode = True
TIME = re.compile(r'(\d+):(\d\d):(\d\d),(\d{3}) --> (\d+):(\d\d):(\d\d),(\d{3})')


def load(folder):
    path = next(folder.glob('*.srt'))
    cues = []
    for block in re.split(r'\r?\n\r?\n', path.read_text(encoding='utf-8').strip()):
        _, times, *text = block.splitlines()
        h, m, s, ms, h2, m2, s2, ms2 = map(int, TIME.fullmatch(times).groups())
        cues.append((h * 3600 + m * 60 + s + ms / 1000, h2 * 3600 + m2 * 60 + s2 + ms2 / 1000, ' '.join(text)))
    return cues


def words(cues, normalize):
    """Palabras con el tiempo aproximado del subtítulo al que pertenecen."""
    found = []
    for start, end, text in cues:
        if normalize:
            text = ''.join(c for c in unicodedata.normalize('NFD', text.lower()) if c.isalnum() or c.isspace())
        found += [(word, start) for word in text.split()]
    return found


def coverage(cues, step=0.1):
    return {index for start, end, _ in cues for index in range(round(start / step), round(end / step))}


def main():
    a, b = (load(Path(value)) for value in sys.argv[1:3])
    report = dict(identicas=a == b, segmentos=[len(a), len(b)], ultima_marca_s=[a[-1][1], b[-1][1]])
    covered = coverage(a), coverage(b)
    report['segundos_cubiertos'] = [round(len(value) / 10, 1) for value in covered]
    report['segundos_solo_en_uno'] = [round(len(covered[0] - covered[1]) / 10, 1), round(len(covered[1] - covered[0]) / 10, 1)]
    for name, normalize in (('literal', False), ('sin_puntuacion_ni_tildes', True)):
        x, y = words(a, normalize), words(b, normalize)
        blocks = difflib.SequenceMatcher(None, [w for w, _ in x], [w for w, _ in y], autojunk=False)
        changes = [code for code in blocks.get_opcodes() if code[0] != 'equal']
        report[name] = dict(palabras=[len(x), len(y)], similitud=round(blocks.ratio(), 4), cambios=len(changes),
                            palabras_afectadas=[sum(c[2] - c[1] for c in changes), sum(c[4] - c[3] for c in changes)])
        if normalize:
            largest = sorted(changes, key=lambda c: -max(c[2] - c[1], c[4] - c[3]))[:3]
            report['mayores_diferencias'] = [dict(desde_s=x[min(c[1], len(x) - 1)][1], palabras=[c[2] - c[1], c[4] - c[3]]) for c in largest]
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
