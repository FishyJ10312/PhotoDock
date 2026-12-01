"""Run the real Composer on public bursts in an isolated temporary library.
Each sub-folder of ROOT is one burst (TIFF from convert_raw.py, or ARW/JPEG/HEIF as is).
Sources are registered read-only and their SHA-256 is checked before and after.
Usage: run_composer.py ROOT OUT_JSON [--align=on|off|both] [burst ...]
--align=off is for tripod sets (e.g. a fixed-camera nightscape); cases then end in _noalign."""
import os, sys, json, time, tempfile, threading, shutil
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(REPO))
from core import Library, digest
from imaging import Composer
from compose_decode import SUPPORTED

root, out_json = Path(sys.argv[1]), Path(sys.argv[2])
opts = [a for a in sys.argv[3:] if a.startswith('--align=')]
align_mode = opts[-1].split('=', 1)[1] if opts else 'on'
if align_mode not in ('on', 'off', 'both'): sys.exit('--align must be on, off or both')
names = [a for a in sys.argv[3:] if not a.startswith('--')] or sorted(p.name for p in root.iterdir() if p.is_dir())
keep = Path(str(out_json).replace('.json', '_outputs')); keep.mkdir(exist_ok=True)

def rss():
    """Current resident memory in MB: /proc on Linux, `ps` on macOS (no /proc there)."""
    try:
        for line in open('/proc/self/status'):
            if line.startswith('VmRSS'): return int(line.split()[1]) // 1024
    except OSError:
        import subprocess
        out = subprocess.run(['ps', '-o', 'rss=', '-p', str(os.getpid())], capture_output=True, text=True).stdout
        return int(out.strip() or 0) // 1024
results = json.loads(out_json.read_text()) if out_json.exists() else {}
for name in names:
    frames = sorted(p for p in (root / name).iterdir() if p.suffix.lower() in SUPPORTED)
    tmp = tempfile.mkdtemp(prefix='pd-hdrp-'); lib = Library(Path(tmp) / 'library'); comp = Composer(lib)
    ids = []
    before = {f.name: digest(f) for f in frames}
    for f in frames:
        aid = 'a-' + f.stem
        lib.execute('INSERT INTO assets(id,sha,name,path,bytes,created,captured,source,kind,backup) VALUES(?,?,?,?,?,?,?,?,?,?)',
                    (aid, before[f.name], f.name, str(f), f.stat().st_size, '', '', 'public burst (qa0632)', 'photo', 'disabled'))
        ids.append(aid)
    cases = [('smooth_tiff16_match', dict(fusion='smooth', format='tiff16', match_exposure=True)),
             ('smooth_tiff16', dict(fusion='smooth', format='tiff16')),
             ('smooth_jpg', dict(fusion='smooth', format='jpg'))]
    if len(ids) >= 5: cases.append(('clean_jpg', dict(fusion='clean', format='jpg')))
    if len(ids) >= 5 and comp.people_model: cases.append(('clean_people_jpg', dict(fusion='clean', format='jpg', remove_people=True)))
    aligns = {'on': [True], 'off': [False], 'both': [True, False]}[align_mode]
    cases = [(label + ('' if a else '_noalign'), dict(kw, align=a)) for a in aligns for label, kw in cases]
    res = {}
    for label, kw in cases:
        peak = [0]; stop = threading.Event()
        def watch():
            while not stop.is_set(): peak[0] = max(peak[0], rss()); time.sleep(.2)
        t = threading.Thread(target=watch, daemon=True); t.start(); t0 = time.monotonic()
        try:
            jid = comp.submit(dict(ids=ids, **kw))
        except ValueError as e:
            stop.set(); res[label] = {'status': 'rejected', 'error': str(e)}; print(name, label, 'rejected', e, flush=True); continue
        while True:
            row = lib.rows('SELECT * FROM jobs WHERE id=?', (jid,))[0]
            if row['status'] in ('done', 'error') and not comp.busy.locked(): break
            time.sleep(.1)
        stop.set(); el = time.monotonic() - t0
        r = {'status': row['status'], 'error': row['error'], 'seconds': round(el, 1), 'peak_rss_mb': peak[0]}
        if row['status'] == 'done':
            o = Path(row['output']); dst = keep / name / label; dst.mkdir(parents=True, exist_ok=True)
            for p in o.parent.glob(o.stem + '*'): shutil.copy2(p, dst / p.name)
            recipe = json.loads(o.with_suffix('.json').read_text())
            r['output'] = str(dst / o.name)
            r['size'] = [recipe['width'], recipe['height']]
            r['alignment'] = [{k: a.get(k) for k in ('method', 'reason', 'inliers', 'coverage', 'excluded') if k in a} if isinstance(a, dict) else a for a in recipe.get('alignment', [])]
            fr = recipe.get('fusion_report', {})
            r['fusion_report'] = {k: v for k, v in fr.items() if not isinstance(v, (list, dict)) or k in ('exposure_match',)}
            if isinstance(fr.get('person_model'), dict): r['fusion_report']['person_model'] = {k: v for k, v in fr['person_model'].items() if not isinstance(v, (list, dict))}
        res[label] = r
        print(name, label, r['status'], r['seconds'], 's', r.get('peak_rss_mb'), 'MB', (r['error'] or '')[:160], flush=True)
    after = {f.name: digest(f) for f in frames}
    res['inputs_unchanged'] = before == after
    lib.close(timeout=8); shutil.rmtree(tmp, ignore_errors=True)
    results[name] = res; out_json.write_text(json.dumps(results, ensure_ascii=False, indent=1))
