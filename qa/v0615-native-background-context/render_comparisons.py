"""Same original pixels and scales; failed removal never shown as an upgrade."""
from pathlib import Path
import json
import numpy as np
from PIL import Image, ImageDraw, ImageFont
Q = Path(__file__).resolve().parent; W = Q.parents[1]
dest = Q / 'comparisons'; dest.mkdir(exist_ok=False)
font = ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc', 16)
large = ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc', 21)
before = json.loads((Q / 'native-alias-legacy.json').read_text())
after = json.loads((Q / 'native-alias-candidate.json').read_text())

box = [800, 365, 960, 445]; width, height = box[2] - box[0], box[3] - box[1]
canvas = Image.new('RGB', (width * 3 + 32, 270), '#191919'); d = ImageDraw.Draw(canvas)
frames = [Image.open(W / 'qa/public-v0471/source-b/frames' / f'{i:02d}.png').convert('RGB') for i in [23, 0, 0]]
titles = ['固定验证参考23', '旧对应：错误纹理', '新对应：原位置邻域']
coords = [before['reference_anchor'], before['measured_source'], after['measured_source']]
colours = ['#e9c96d', '#ed857c', '#86c7ad']
for j, (frame, title, xy, colour) in enumerate(zip(frames, titles, coords, colours)):
    ox = j * (width + 16); oy = 60
    canvas.paste(frame.crop(box), (ox, oy)); d.text((ox + 3, 12), title, font=font, fill='white')
    x, y = xy[0] - box[0] + ox, xy[1] - box[1] + oy
    d.line((x - 8, y, x + 8, y), fill=colour, width=1); d.line((x, y - 8, x, y + 8), fill=colour, width=1)
    d.ellipse((x - 4, y - 4, x + 4, y + 4), outline=colour)
    if j:
        d.text((ox + 3, 154), f"误差 {([before, after][j - 1])['bidirectional_correspondence_error_px']:.3f}px", font=font, fill=colour)
d.text((5, 190), '同一固定查询；100%像素，未换点、未改主图。', font=font, fill='white')
d.text((5, 219), '这只修复对应；完整清人和清影仍未通过。', font=font, fill='#dddddd')
canvas.save(dest / 'native-background-alias-before-after.png')


def comparison(key, crop, filename, subtitle):
    original = Image.open(Q / 'complete-scene' / key / 'before.png').convert('RGB')
    current = Image.open(Q / 'complete-scene' / key / 'after-whole-candidate-rejected.png').convert('RGB')
    a, b = original.crop(crop), current.crop(crop)
    assert np.array_equal(np.array(a), np.array(b))
    w, h = a.size
    canvas = Image.new('RGB', (w * 2, h + 124), '#191919'); d = ImageDraw.Draw(canvas)
    for j, (p, title) in enumerate(zip([a, b], ['前：QA0614保留成片', '后：本轮整块候选拒绝，保持原成片'])):
        canvas.paste(p, (j * w, 36)); d.text((j * w + 6, 8), title, font=font, fill='white')
    d.text((6, h + 50), subtitle, font=font, fill='white')
    d.text((6, h + 77), '100%原像素；同24帧、主图0、顺序、笔画和手修。前后像素相同。', font=font, fill='#cccccc')
    d.text((6, h + 101), '没有模糊、羽化或生成补景；残影/整影/接缝仍未认证清净。', font=font, fill='#e1ad87')
    canvas.save(dest / filename)


comparison('b', [150, 330, 1000, 680], 'b-whole-100pct-before-after.png', '婴儿车完整轨迹：新取样没有通过，不能称为整块清除改善。')
comparison('b', [180, 470, 500, 665], 'b-late-legs-wheels-100pct.png', '后续帧腿脚、轮架仍未通过完整清除。')
comparison('a', [2020, 1100, 2390, 1790], 'a-legs-100pct.png', '骑行者固定腿脚范围：保留原结果，没有用局部成功替换整个失败范围。')
comparison('b', [150, 360, 500, 660], 'b-left-water-and-wheels-100pct.png', '左侧流水与轮脚：本轮没有新增排水，四个原流水窗采样保持。')
(dest / 'manifest.json').write_text(json.dumps({'fixed_crop_boxes_and_100pct_scales': True,
    'no_quality_improvement_claim_for_unchanged_removal_outputs': True,
    'actual_native_correspondence_before_px': before['bidirectional_correspondence_error_px'],
    'actual_native_correspondence_after_px': after['bidirectional_correspondence_error_px'],
    'files': sorted(p.name for p in dest.glob('*.png'))}, indent=2) + '\n')
print(json.dumps({'correspondence_figure': 'native-background-alias-before-after.png', 'same_frame_removal_figures': 4}, indent=2))
