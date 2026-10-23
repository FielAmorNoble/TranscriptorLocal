import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'work/transcription-deps'))
os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['HF_HOME'] = str(ROOT / 'work/huggingface')
handles = []
for folder in (ROOT / 'work/gpu-deps').rglob('bin'):
    os.environ['PATH'] = str(folder) + os.pathsep + os.environ['PATH']
    handles.append(os.add_dll_directory(str(folder)))

def emit(**data):
    print(json.dumps(data, ensure_ascii=True), flush=True)

def stamp(value, srt=False):
    ms = round(value * 1000)
    sec, ms = divmod(ms, 1000)
    base = f'{sec//3600:02}:{sec%3600//60:02}:{sec%60:02}'
    return f'{base},{ms:03}' if srt else base

def export(rows, source, target):
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    name = Path(source).stem + '_transcripcion'
    base = target / name
    n = 2
    while any(Path(str(base) + ext).exists() for ext in ('.md', '.txt', '.srt')):
        base = target / f'{name}_{n}'
        n += 1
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
    Path(str(base) + '.md').write_text(md+'\n', encoding='utf-8')
    Path(str(base) + '.txt').write_text('\n\n'.join(' '.join(r['text'] for r in g) for g in groups)+'\n', encoding='utf-8')
    Path(str(base) + '.srt').write_text('\n\n'.join(f"{i}\n{stamp(r['start'], True)} --> {stamp(r['end'], True)}\n{r['text']}" for i,r in enumerate(rows,1))+'\n', encoding='utf-8')
    return str(Path(str(base) + '.md'))

def run():
    import av
    import ctranslate2
    from faster_whisper import WhisperModel
    source, target, language, mode = sys.argv[1:]
    with av.open(source) as container:
        if not container.streams.audio:
            raise ValueError('El archivo no contiene una pista de audio.')
        duration = (container.duration or 0)/1000000
    emit(status='Cargando el modelo local…')
    device = 'cpu' if mode == 'CPU' else ('cuda' if ctranslate2.get_cuda_device_count() else 'cpu')
    try:
        model = WhisperModel('medium', device=device, compute_type='int8_float16' if device == 'cuda' else 'int8', download_root=str(ROOT/'work/models'), local_files_only=True, cpu_threads=8)
        segments, info = model.transcribe(source, language=None if language == 'auto' else language, beam_size=5, vad_filter=True)
        # Force decoding now, so a GPU initialization error can fall back safely.
        first = next(segments, None)
    except Exception:
        if device != 'cuda':
            raise
        emit(status='GPU no disponible. Continuando con CPU…')
        device = 'cpu'
        model = WhisperModel('medium', device='cpu', compute_type='int8', download_root=str(ROOT/'work/models'), local_files_only=True, cpu_threads=8)
        segments, info = model.transcribe(source, language=None if language == 'auto' else language, beam_size=5, vad_filter=True)
        first = next(segments, None)
    emit(status=f'Transcribiendo · {device.upper()} · idioma {info.language}')
    rows = []
    import itertools
    for s in itertools.chain([first] if first else [], segments):
        row = dict(start=s.start, end=s.end, text=s.text.strip())
        rows.append(row)
        emit(progress=min(99, s.end/duration*100) if duration else 0, text=f'[{stamp(s.start)}] {row["text"]}')
    if not rows:
        raise ValueError('No se detectó voz en el archivo. No se generaron archivos.')
    result = export(rows, source, target)
    emit(done=result, progress=100, status='Transcripción terminada. Se guardaron MD, TXT y SRT.')

if __name__ == '__main__':
    try:
        run()
    except Exception as error:
        emit(error=str(error))
        sys.exit(1)

