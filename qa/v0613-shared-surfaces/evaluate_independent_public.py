"""Evaluate frozen prediction only now; references cannot affect the method."""
from pathlib import Path
import hashlib, json
import numpy as np
from PIL import Image, ImageDraw, ImageFont
Q = Path(__file__).resolve().parent; root = Q / 'public-independent'; dest = Q / 'public-first-result'
frozen = json.loads((dest / 'frozen-result.json').read_text())
assert frozen['first_result_frozen_before_reference_evaluation']
assert hashlib.sha256((dest / 'output.png').read_bytes()).hexdigest() == frozen['output_sha256']
manifest = json.loads((root / 'manifest.json').read_text())
expected = {str((Q / r['path']).resolve()): r['sha256'] for r in manifest['records']}
before = np.array(Image.open(dest / 'before.png')); after = np.array(Image.open(dest / 'output.png'))
domain = np.load(dest / 'domain.npy'); reports = []
for i, number in enumerate(manifest['references']):
    path = root / 'evaluation-only/input' / f'{i:02d}.jpg'
    gt = root / 'evaluation-only/groundtruth' / f'{i:02d}.png'
    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected[str(path.resolve())]
    assert hashlib.sha256(gt.read_bytes()).hexdigest() == expected[str(gt.resolve())]
    rgb = np.array(Image.open(path)); labels = np.array(Image.open(gt)); clean = (labels == 0) & domain
    reports.append({'frame': number, 'static_reference_pixels_in_domain': int(clean.sum()),
                    'before_RGB8_MAE': float(np.abs(before.astype(float) - rgb)[clean].mean()),
                    'after_RGB8_MAE': float(np.abs(after.astype(float) - rgb)[clean].mean()),
                    'own_time_and_lighting_not_exact_clean_long_exposure_truth': True})
reasons = {}; plane_reasons = {}
for path in sorted(dest.glob('??-fields.json')):
    fields = json.loads(path.read_text())['fields']; reason = fields['reason']
    reasons[reason] = reasons.get(reason, 0) + 1
    for model in fields.get('models', []):
        r = model['reason']; plane_reasons[r] = plane_reasons.get(r, 0) + 1
result = {'output_hash_matches_frozen': True, 'predictor_did_not_use_evaluation_only_references': True,
          'whole_output_RGB_equal_baseline': bool(np.array_equal(before, after)),
          'field_rejections': reasons, 'plane_rejections': plane_reasons,
          'reference_results': reports,
          'no_detector_complete_subject_or_shadow_accuracy_claim': True}
(dest / 'reference-evaluation.json').write_text(json.dumps(result, indent=2) + '\n')
font = ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc', 16)
first = Image.open(root / 'inputs/input/00.jpg').convert('RGB')
canvas = Image.new('RGB', (max(first.width, 380) * 3, first.height + 120), '#191919'); draw = ImageDraw.Draw(canvas)
parts = [(first, '首张原帧'), (Image.fromarray(before), '普通平均 · 前'),
         (Image.fromarray(after), '候选拒绝 · 保持原结果')]
for j, (im, title) in enumerate(parts):
    canvas.paste(im, (j * first.width, 30)); draw.text((j * first.width + 6, 5), title, font=font, fill='white')
draw.text((6, first.height + 42), 'CDNet peopleInShade / 原生380×244 / 24帧 / 官方可见性已给定', font=font, fill='white')
draw.text((6, first.height + 68), '首次独立条件取样失败，前后RGB相同。不是自动识别或完整清影成功。', font=font, fill='#cccccc')
draw.text((6, first.height + 94), '参考帧仅在预测封存后打开；不作拟合或背景来源。', font=font, fill='#cccccc')
canvas.save(dest / 'first-real-comparison.png')
print(json.dumps(result, indent=2))
