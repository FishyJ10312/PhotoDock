"""One registered label-availability audit, never a removal/correspondence benchmark."""
from pathlib import Path
import datetime
import hashlib
import json
import time
import numpy as np
from PIL import Image, ImageDraw, ImageFont

Q = Path(__file__).resolve().parent
OUT = Q / 'local-evidence'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_json(path, value):
    assert not path.exists(), 'Preserve first outcome instead of overwriting'
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def grid_positions(length, extent, step):
    assert length >= extent
    return sorted(set(list(range(0, length - extent + 1, step)) + [length - extent]))


def main():
    started = time.monotonic()
    protocol = json.loads((Q / 'protocol-before-source-images.json').read_text())
    split = json.loads((Q / 'source-level-split-before-images.json').read_text())
    download = json.loads((Q / 'sample/download-manifest.json').read_text())
    assert download['protocol_SHA256'] == sha(Q / 'protocol-before-source-images.json')
    assert split['protocol_SHA256'] == download['protocol_SHA256']
    assert download['pairs'] == protocol['max_media_pairs'] == 8
    assert download['transferred_bytes'] <= protocol['media_network_budget_bytes']
    assert download['elapsed_seconds'] <= protocol['max_wall_seconds_download']
    OUT.mkdir(exist_ok=False)
    save_json(OUT / 'implementation-before-labels.json', {
        'created_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'audit_source_SHA256': sha(Path(__file__)),
        'protocol_SHA256': download['protocol_SHA256'],
        'split_SHA256': sha(Q / 'source-level-split-before-images.json'),
        'download_manifest_SHA256': sha(Q / 'sample/download-manifest.json'),
        'development_labels_and_all_RGB_not_decoded_yet': True,
        'evaluation_only_members_never_decoded_by_this_script': True})
    # Hashing reserved raw bytes checks identity; it does not decode their labels/RGB.
    for row in download['records']:
        assert sha(Q / row['path']) == row['SHA256']
    masks, counts, development = [], [], []
    for row in download['records']:
        if row['role'] != 'development' or row['kind'] != 'groundtruth':
            continue
        with Image.open(Q / row['path']) as image:
            mask = np.asarray(image.convert('L')).copy()
        values, totals = np.unique(mask, return_counts=True)
        assert set(map(int, values)) <= {0, 50, 85, 170, 255}
        assert mask.ndim == 2 and (not masks or mask.shape == masks[0].shape)
        masks.append(mask)
        development.append(row)
        counts.append({'frame': row['frame'], 'native_shape_hw': list(mask.shape),
                       'counts': {str(int(k)): int(v) for k, v in zip(values, totals)}})
    assert len(masks) == 6
    stack = np.stack(masks)
    static_count = np.count_nonzero(stack == 0, axis=0)
    shadow_count = np.count_nonzero(stack == 50, axis=0)
    eligible = (static_count >= 3) & (shadow_count > 0)
    height, width = masks[0].shape
    rule = protocol['local_region_rule']
    tiles = []
    for y in grid_positions(height, rule['tile_height'], rule['stride']):
        for x in grid_positions(width, rule['tile_width'], rule['stride']):
            count = int(eligible[y:y + 64, x:x + 64].sum())
            tiles.append({'xyxy': [x, y, x + 64, y + 64], 'eligible_pixels': count})
    best = sorted(tiles, key=lambda r: (-r['eligible_pixels'], r['xyxy'][1], r['xyxy'][0]))[0]
    enough = best['eligible_pixels'] >= 32
    save_json(OUT / 'development-selection-before-RGB.json', {
        'rule_SHA256': download['protocol_SHA256'], 'source_split_SHA256': sha(Q / 'source-level-split-before-images.json'),
        'audit_source_SHA256': sha(Path(__file__)), 'frames': [r['frame'] for r in development],
        'official_GT': development, 'native_shape_hw': [height, width], 'class_counts': counts,
        'grid_tiles_considered': len(tiles), 'all_tile_counts': tiles, 'selected': best,
        'sufficient_for_one_label_availability_check': enough,
        'RGB_or_reserved_labels_not_opened': True,
        'not_an_algorithm_score_or_certified_shadow_free_correspondence': True})
    Image.fromarray(eligible.astype('uint8') * 255).save(OUT / 'hard-shadow-with-three-static-labels.png')
    Image.fromarray(static_count.astype('uint8')).save(OUT / 'development-static-label-count.png')
    x0, y0, x1, y1 = best['xyxy']
    points = np.argwhere(eligible[y0:y1, x0:x1])
    evidence = []
    for y, x in points:
        y, x = int(y + y0), int(x + x0)
        evidence.append({'native_xy': [x, y],
                         'hard_shadow_frames': [development[i]['frame'] for i in range(6) if stack[i, y, x] == 50],
                         'dataset_static_frames': [development[i]['frame'] for i in range(6) if stack[i, y, x] == 0],
                         'six_labels': [int(stack[i, y, x]) for i in range(6)]})
    save_json(OUT / 'native-coordinate-witnesses.json', {
        'selected_xyxy': best['xyxy'], 'records': evidence,
        'only_label0_allowed_as_static_candidate_in_that_frame': True,
        'no_shadow50_or_unknown85_170_or_motion255_relabelled_as_static': True,
        'same_pixel_not_independently_measured_same_surface_or_subpixel_correspondence': True})
    # Visualization starts only after the selected coordinates and class counts are sealed.
    colors = {0: (45, 118, 204), 50: (230, 170, 42), 85: (20, 20, 20),
              170: (165, 80, 177), 255: (212, 70, 63)}
    font = ImageFont.truetype('/System/Library/Fonts/Menlo.ttc', 11)
    title_height, row_height = 55, max(height, 128) + 32
    sheet = Image.new('RGB', (width + 284, title_height + row_height * 6), (26, 28, 31))
    draw = ImageDraw.Draw(sheet)
    draw.text((8, 6), 'CDNet busStation: native source + registered 64px tile (2x NEAREST)', font=font, fill='white')
    draw.text((8, 23), '0 static / 50 HARD shadow / 85 nonROI / 170 unknown / 255 motion', font=font, fill='white')
    rgb_rows = [r for r in download['records'] if r['role'] == 'development' and r['kind'] == 'input']
    assert len(rgb_rows) == 6
    for index, row in enumerate(rgb_rows):
        with Image.open(Q / row['path']) as image:
            rgb = image.convert('RGB')
        assert rgb.size == (width, height)
        y = title_height + index * row_height
        canvas = rgb.copy()
        ImageDraw.Draw(canvas).rectangle((x0, y0, x1 - 1, y1 - 1), outline=(255, 180, 30), width=1)
        sheet.paste(canvas, (0, y + 23))
        crop = rgb.crop((x0, y0, x1, y1)).resize((128, 128), Image.Resampling.NEAREST)
        sheet.paste(crop, (width + 8, y + 23))
        label_rgb = np.zeros((64, 64, 3), dtype='uint8')
        local = masks[index][y0:y1, x0:x1]
        for value, color in colors.items():
            label_rgb[local == value] = color
        sheet.paste(Image.fromarray(label_rgb).resize((128, 128), Image.Resampling.NEAREST), (width + 148, y + 23))
        draw.text((8, y + 5), f"frame {row['frame']} / native {width}x{height}", font=font, fill='white')
        draw.text((width + 8, y + 159), '0 does not certify', font=font, fill='white')
        draw.text((width + 8, y + 174), 'absence of SOFT shadow', font=font, fill='white')
    sheet.save(OUT / 'source-and-official-label-contact.png')
    result = {
        'stage': 'registered_source_label_availability_only', 'native_shape_hw': [height, width],
        'development_frames': [r['frame'] for r in development], 'selected_xyxy': best['xyxy'],
        'eligible_pixel_count': best['eligible_pixels'], 'local_evidence_available': enough,
        'all_eligible_have_hard_shadow50_and_at_least_three_static0_observations': all(len(r['dataset_static_frames']) >= 3 and len(r['hard_shadow_frames']) >= 1 for r in evidence),
        'native_coordinate_records': len(evidence), 'reserved_pairs_decoded': 0,
        'soft_shadow_free_background_certified': False, 'complete_object_silhouette_certified': False,
        'geometry_or_physical_plane_correspondence_certified': False,
        'independent_clean_long_exposure_reference_available': False,
        'new_removal_or_alignment_solver_calls': 0, 'model_inference_or_training_calls': 0,
        'full_removal_or_parking_water_protection_pass_claim': False,
        'seconds': time.monotonic() - started,
        'interpretation': 'A positive result identifies a low-resolution official hard-shadow/static label witness for a future conditional test, not a reconstructed shadow-free image or a production-quality result'}
    save_json(OUT / 'result.json', result)
    files = {str(p.relative_to(OUT)): {'SHA256': sha(p), 'bytes': p.stat().st_size}
             for p in sorted(OUT.rglob('*')) if p.is_file()}
    save_json(OUT / 'sealed-development-evidence.json', {
        'files': files, 'audit_source_SHA256': sha(Path(__file__)),
        'all_development_outputs_before_reserved_labels_or_RGB_decoded': True})
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
