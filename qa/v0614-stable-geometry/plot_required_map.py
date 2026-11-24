"""Visual evidence for next task; overlays are diagnostics, never image repair."""
from pathlib import Path
import sys
Q = Path(__file__).resolve().parent; W = Q.parents[1]; sys.path[:0] = [str(W)]
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from imaging import encode
required = np.load(Q / 'verified-transport/b/required.npy', mmap_mode='r')[23]
domain = np.load(Q / 'exact-selection/b/domain.npy')
support = np.load(Q / 'exact-selection/b/support.npy', mmap_mode='r')[23]
eligible = np.load(Q / 'verified-transport/b/eligible.npy', mmap_mode='r')[23]
donors = np.load(Q / 'final-sampling/actual-donors.npy', mmap_mode='r')[23]
must = required & domain
red = must & (support < 0); orange = must & eligible & ~donors; green = must & donors
assert (int(red.sum()), int(orange.sum()), int(green.sum())) == (33136, 3024, 7048)
raw = encode(np.load(W / 'qa/v0607-cohort-continuity/cache/b/pixels.npy', mmap_mode='r')[23])
overlay = raw.copy()
for mask, colour in [(red, [229, 80, 75]), (orange, [235, 161, 68]), (green, [67, 174, 143])]:
    overlay[mask] = (raw[mask].astype(float) * .45 + np.asarray(colour) * .55).astype(np.uint8)
height, width = raw.shape[:2]
canvas = Image.new('RGB', (width * 2, height + 118), '#191919'); d = ImageDraw.Draw(canvas)
font = ImageFont.truetype('/System/Library/Fonts/STHeiti Medium.ttc', 18)
for j, (image, label) in enumerate([(raw, 'B23 同一原帧 · 原全局几何'), (overlay, '必保留范围的资格诊断 · 不是修补成片')]):
    canvas.paste(Image.fromarray(image), (j * width, 31)); d.text((j * width + 7, 5), label, font=font, fill='white')
d.text((8, height + 45), '红：33,136px缺几何对应    橙：3,024px缺三来源连接    绿：7,048px具条件三来源', font=font, fill='white')
d.text((8, height + 74), '原必保留43,208px未删减；叠色仅供诊断，未用于RGB输出、模糊、填补或前景分类。', font=font, fill='#cccccc')
path = Q / 'comparisons/b23-required-source-failure-map.png'; assert not path.exists(); canvas.save(path)
