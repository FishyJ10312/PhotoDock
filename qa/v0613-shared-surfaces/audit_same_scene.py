"""Audit all original failure scopes. No accepted whole scope => no RGB change."""
from pathlib import Path
import hashlib, json, shutil, sys
Q = Path(__file__).resolve().parent; W = Q.parents[1]; sys.path[:0] = [str(Q)]
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from shared_surfaces import apply
T = W / 'qa/v0610-instance-ownership'; previous = W / 'qa/v0612-overlap-surfaces'
dest = Q / 'comparisons'; dest.mkdir(exist_ok=False)
font = ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc', 17)
large = ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc', 21)
windows = json.loads((T / 'whole-instance-candidate-fixed-windows.json').read_text())
quality = json.loads((T / 'whole-instance-full-trajectory.json').read_text())
reports = []
for key in 'ab':
    scopes = json.loads((Q / 'probe' / key / 'all-original-scope-coverage.json').read_text())
    assert scopes and not any(r['whole_component_correspondence'] for r in scopes)
    baseline_path = T / 'composed-whole' / key / 'output.png'
    prior_path = previous / 'same-scene-batch' / key / 'replay-only-preview.png'
    before = np.array(Image.open(baseline_path)); assert np.array_equal(before, np.array(Image.open(prior_path)))
    replay = Q / 'same-scene-replay' / key; replay.mkdir(parents=True)
    shutil.copyfile(baseline_path, replay / 'rejected-candidate-keeps-prior.png')
    after = np.array(Image.open(replay / 'rejected-candidate-keeps-prior.png'))
    assert np.array_equal(before, after)
    fixed = []
    for row in windows:
        if row['scene'] != key:
            continue
        x, y, r, b = row['box']; a = before[y:b, x:r]; z = after[y:b, x:r]
        fixed.append({'window': row['window'], 'box': row['box'], 'RGB_same_prior': bool(np.array_equal(a, z)),
                      'source_sampling_unchanged_no_new_geometry_adopted': True})
    metric = next(r for r in quality if r['scene'] == key)['results'][-1]
    sampler = T / 'whole-instance-candidate' / key / 'eligible.npy'
    report = {'scene': key, 'all_original_scopes': len(scopes), 'whole_scopes_new_geometry_qualified': 0,
              'complete_removal_accepted': False, 'RGB_bit_exact_prior_research_export': True,
              'no_new_Composer_run_for_unchanged_sampling': True,
              'replay_PNG_is_copy_of_prior_actual_export_not_new_optimised_render': True,
              'prior_actual_export_sha256': hashlib.sha256(baseline_path.read_bytes()).hexdigest(),
              'source_sampling_sha256': hashlib.sha256(sampler.read_bytes()).hexdigest(),
              'prior_full_ROI_join_codes_reused_because_RGB_and_sampling_unchanged': metric['maximum_common_source_step_codes'],
              'original_two_code_gate_pass': metric['original_gate_pass'], 'fixed_windows': fixed}
    reports.append(report)
    boxes = [('complete-rider-trajectory', [1930, 470, 2970, 1900], .5),
             ('whole-parked-SUV', next(w['box'] for w in fixed if w['window'] == 'whole_parked_white_SUV'), 1.)] if key == 'a' else [
             ('complete-stroller-trajectory', [150, 330, 1000, 680], 1.),
             ('complete-legs-wheels', [180, 590, 440, 665], 1.),
             ('left-water', next(w['box'] for w in fixed if w['window'] == 'left_water_existing_expanded'), 1.)]
    for name, box, scale in boxes:
        parts = [Image.fromarray(a).crop(tuple(box)) for a in [before, after]]
        if scale != 1:
            parts = [a.resize((round(a.width * scale), round(a.height * scale))) for a in parts]
        width = max(parts[0].width, 420); height = parts[0].height
        canvas = Image.new('RGB', (width * 2, height + 106), '#191919'); d = ImageDraw.Draw(canvas)
        for j, (part, title) in enumerate(zip(parts, ['原QA0610研究成片', '新背景对应候选拒绝 · 保持原结果'])):
            canvas.paste(part, (j * width + (width - part.width) // 2, 31)); d.text((j * width + 5, 6), title, font=font, fill='white')
        d.text((5, height + 44), f'{round(scale * 100)}%原像素 / 同24帧、主图0、笔画、手修、原全局矩阵', font=font, fill='white')
        d.text((5, height + 70), '前后RGB相同；整块腿脚轮架、阴影和接缝仍未通过。不是新清除效果。', font=font, fill='#cccccc')
        canvas.save(dest / (key + '-' + name + '.png'))
(Q / 'same-scene-whole-audit.json').write_text(json.dumps(reports, indent=2) + '\n')

# All 35 spatial holdout points are shown, not only points which improve.
row = json.loads((Q / 'probe/b/21-fields.json').read_text()); model = row['fields']['models'][0]
m = np.load(Q / 'probe/b/21-measurements.npz'); ids = np.array(model['holdout_indices'])
f0 = np.linalg.norm(m['src'][ids] - m['ref'][ids], axis=1)
r0 = np.linalg.norm(m['reverse_ref'][ids] - m['reverse_src'][ids], axis=1)
f1 = np.linalg.norm(apply(model['matrix'], m['src'][ids]) - m['ref'][ids], axis=1)
r1 = np.linalg.norm(apply(model['reverse'], m['reverse_ref'][ids]) - m['reverse_src'][ids], axis=1)
before_error, after_error = np.maximum(f0, r0), np.maximum(f1, r1)
old = Path(json.loads((Q / 'native-transport-index.json').read_text())['path'])
imgs = [Image.open(old / name).convert('RGB') for name in ['before-geometry.png', 'after-geometry.png']]
width = imgs[0].width; height = imgs[0].height
canvas = Image.new('RGB', (width * 2, height + 414), '#191919'); d = ImageDraw.Draw(canvas)
for j, (im, text) in enumerate(zip(imgs, ['B21 同一原帧 · 原全局对齐', 'B21 同一原帧 · 新残余背景面对应'])):
    canvas.paste(im, (j * width, 38)); d.text((j * width + 6, 8), text, font=large, fill='white')
d.text((8, height + 54), '100%原像素；RGB与选区用同一几何，从原帧只重采样一次。图中人物仍在，这是对齐诊断。', font=font, fill='white')
d.text((8, height + 80), '以下保留全部35个空间留出点；几何改善不等于腿脚、轮架和阴影已清除。', font=font, fill='#cccccc')
left, right = 75, width * 2 - 32; top, bottom = height + 132, height + 330
for value in [0, .1, .2, .3, .4, .5, .6]:
    y = bottom - value / .6 * (bottom - top)
    d.line((left, y, right, y), fill='#dd6b64' if value == .5 else '#393939', width=1)
    d.text((15, y - 8), f'{value:.1f}px', font=font, fill='#cccccc')
for errors, colour in [(before_error, '#e8a365'), (after_error, '#71b6e6')]:
    xy = [(left + i / (len(ids) - 1) * (right - left), bottom - float(err) / .6 * (bottom - top)) for i, err in enumerate(errors)]
    d.line(xy, fill=colour, width=2)
    for x, y in xy:
        d.ellipse((x - 3, y - 3, x + 3, y + 3), fill=colour)
for i in range(len(ids)):
    x = left + i / (len(ids) - 1) * (right - left); d.text((x - 7, bottom + 7), str(i + 1), font=font, fill='#aaaaaa')
d.text((12, height + 377), '橙：原对应最大0.529px   蓝：新对应最大0.469px   红线：原0.5px门槛；往返0.073px。', font=font, fill='white')
canvas.save(dest / 'b21-background-correspondence-not-removal.png')
np.savez(Q / 'b21-entire-spatial-holdout.npz', original_measurement_indices=ids,
         original_reference_ids=m['reference_indices'][ids], before=before_error, after=after_error)
print(json.dumps([{'scene': r['scene'], 'whole_scopes': r['all_original_scopes'],
                   'new_whole_passes': 0, 'unchanged_join_codes': r['prior_full_ROI_join_codes_reused_because_RGB_and_sampling_unchanged']} for r in reports], indent=2))
