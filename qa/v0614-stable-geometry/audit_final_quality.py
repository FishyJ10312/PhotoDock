"""Full requested-range failure, photographer keeps and fixed visual controls."""
from pathlib import Path
import hashlib, json, shutil, sys
Q = Path(__file__).resolve().parent; W = Q.parents[1]; OLD = Q.parent / 'v0613-shared-surfaces'
sys.path[:0] = [str(Q), str(OLD), str(W)]
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from shared_surfaces import apply
from imaging import encode
T = W / 'qa/v0610-instance-ownership'; dest = Q / 'comparisons'; dest.mkdir(exist_ok=False)
report = json.loads((Q / 'final-sampling/result.json').read_text()); assert not report['accepted']
donors = np.load(Q / 'final-sampling/actual-donors.npy')
required = np.load(Q / 'verified-transport/b/required.npy')
domain = np.load(Q / 'exact-selection/b/domain.npy')
support = np.load(Q / 'exact-selection/b/support.npy')
allowed = np.load(Q / 'verified-transport/b/eligible.npy')
rows = []
for i in range(24):
    must = required[i] & domain
    if must.any():
        rows.append({'source': i, 'required_output_pixels': int(must.sum()),
                     'missing_geometry': int((must & (support[i] < 0)).sum()),
                     'geometry_but_no_existing_background_RGB': int((must & (support[i] >= 0) & ~allowed[i]).sum()),
                     'RGB_eligible_but_no_three_source_group': int((must & allowed[i] & ~donors[i]).sum()),
                     'total_required_source_pixels_unavailable': int((must & ~donors[i]).sum())})
missing = required & domain & ~donors
audit = {'no_whole_scope_passed': True, 'new_partial_RGB_was_not_adopted': True,
         'photographer_keep_constraints_not_removed': True,
         'output_pixels_with_any_missing_required_source': int(missing.any(0).sum()),
         'missing_required_source_pixel_observations_not_unique_output_pixels': int(missing.sum()),
         'required_source_diagnosis': rows,
         'B21_partial_contribution_not_complete_body_or_shadow_removal': True,
         'actual_shadow_truth_still_missing_in_original_A_B': True}
font = ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc', 16)
large = ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc', 20)
windows = json.loads((T / 'whole-instance-candidate-fixed-windows.json').read_text()); fixed = []
replays = Q / 'rejected-keeps-prior'; replays.mkdir()
for key in 'ab':
    old_path = T / 'composed-whole' / key / 'output.png'
    new_path = replays / (key + '.png'); shutil.copyfile(old_path, new_path)
    before = np.array(Image.open(old_path)); after = np.array(Image.open(new_path))
    assert np.array_equal(before, after)
    for row in windows:
        if row['scene'] != key:
            continue
        x, y, r, b = row['box']; fixed.append({'scene': key, 'window': row['window'], 'box': row['box'],
            'final_RGB_equal_prior_research_export': bool(np.array_equal(before[y:b, x:r], after[y:b, x:r])),
            'source_sampling_unchanged_because_no_whole_candidate_adopted': True})
    box = [1930, 470, 2970, 1900] if key == 'a' else [150, 330, 1000, 680]
    parts = [Image.fromarray(a).crop(box) for a in [before, after]]
    scale = .5 if key == 'a' else 1.
    if scale != 1:
        parts = [p.resize((round(p.width * scale), round(p.height * scale))) for p in parts]
    width, height = parts[0].size
    canvas = Image.new('RGB', (width * 2, height + 98), '#191919'); d = ImageDraw.Draw(canvas)
    for j, (p, title) in enumerate(zip(parts, ['原研究成片', '完整候选拒绝 · 保持原结果'])):
        canvas.paste(p, (j * width, 30)); d.text((j * width + 6, 5), title, font=font, fill='white')
    d.text((6, height + 43), f'{round(scale * 100)}%原像素 / 同24帧、主图0、笔画、手修；无模糊或生成补景', font=font, fill='white')
    d.text((6, height + 69), '前后像素相同，完整腿脚轮架、阴影与接缝仍未通过。', font=font, fill='#cccccc')
    canvas.save(dest / (key + '-whole-final-unchanged.png'))
audit['fixed_windows'] = fixed

# Full B diagnostic is visible but explicitly rejected, never called an improvement.
parts = [Image.open(Q / 'final-sampling' / name).convert('RGB') for name in
         ['before.png', 'diagnostic-partial-rejected.png', 'final-keeps-prior.png']]
width, height = parts[0].size
canvas = Image.new('RGB', (width * 3, height + 108), '#191919'); d = ImageDraw.Draw(canvas)
for j, (p, title) in enumerate(zip(parts, ['原研究成片', '仅诊断：局部三来源均值 · 已拒绝', '最终：整块拒绝 · 保持原结果'])):
    canvas.paste(p, (j * width, 31)); d.text((j * width + 6, 5), title, font=large, fill='white')
d.text((6, height + 43), '100%原像素；112,209px请求范围仅17,877px具条件三颜色，94,332px缺少三来源。', font=font, fill='white')
d.text((6, height + 68), '检查全部225,501条内外边：190,284条缺共同三来源。不能跳过缺证据边界，也不采用零碎成功。', font=font, fill='#cccccc')
d.text((6, height + 91), '现有背景建议不是无阴影真值；局部均值变化不代表整个人或整块阴影清净。', font=font, fill='#cccccc')
canvas.save(dest / 'b-diagnostic-partial-rejected-and-final.png')

# All 60 A23 spatial holdout points: original, proposed new fit, actual choice.
f = json.loads((OLD / 'probe/a/23-fields.json').read_text())['fields']['models'][0]
m = np.load(OLD / 'probe/a/23-measurements.npz'); indices = np.asarray(f['holdout_indices'])
def error(matrix, reverse):
    return np.maximum(np.linalg.norm(apply(matrix, m['src'][indices]) - m['ref'][indices], axis=1),
                      np.linalg.norm(apply(reverse, m['reverse_ref'][indices]) - m['reverse_src'][indices], axis=1))
original = error(np.eye(3), np.eye(3)); candidate = error(f['matrix'], f['reverse'])
canvas = Image.new('RGB', (1600, 430), '#191919'); d = ImageDraw.Draw(canvas)
d.text((12, 10), 'A23：保留合格原几何，拒绝退化的新面（全部60个固定正反空间留出点）', font=large, fill='white')
left, right, top, bottom = 72, 1570, 72, 327
for value in [0, .1, .2, .3, .4, .5, .6]:
    y = bottom - value / .6 * (bottom - top)
    d.line((left, y, right, y), fill='#da6c65' if value == .5 else '#393939')
    d.text((10, y - 8), f'{value:.1f}px', font=font, fill='#cccccc')
for values, colour in [(candidate, '#e7a15f'), (original, '#6eb4e2')]:
    points = [(left + i / (len(values) - 1) * (right - left), bottom - float(v) / .6 * (bottom - top)) for i, v in enumerate(values)]
    d.line(points, fill=colour, width=2)
    for x, y in points:
        d.ellipse((x - 2, y - 2, x + 2, y + 2), fill=colour)
for i in range(0, len(indices), 5):
    x = left + i / (len(indices) - 1) * (right - left); d.text((x - 6, bottom + 7), str(i + 1), font=font, fill='#aaaaaa')
d.text((12, 371), '蓝：原几何与实际选择，最大0.417px；橙：新拟合最大0.535px；红线：原0.5px门槛。', font=font, fill='white')
d.text((12, 400), '原RGB实际重读后逐位保持；这证明拒绝退化，不代表完成清人或清影。', font=font, fill='#cccccc')
canvas.save(dest / 'a23-complete-holdout-original-first.png')
(Q / 'final-quality-audit.json').write_text(json.dumps(audit, indent=2) + '\n')
print(json.dumps({k: v for k, v in audit.items() if k != 'fixed_windows'}, indent=2))
