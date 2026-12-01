"""Thumbnails for HEIF/HIF photos and videos through macOS system tools.

The base build ships no HEIF codec and no FFmpeg.  macOS already decodes both:
`sips` converts HEIF to JPEG and Quick Look (`qlmanage`) renders a video poster
frame.  Originals are only read; output is written to a private temp folder and
then saved as the normal 720px preview.  Other platforms return False and the
asset simply keeps its placeholder, as before.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageOps

HEIF = {'.heic', '.heif', '.hif'}
TIMEOUT = 20


def supported(path):
    ext = Path(path).suffix.lower()
    return ext in HEIF or ext in {'.mp4', '.mov'}


def _tool(name):
    if sys.platform != 'darwin':
        return None
    found = shutil.which(name) or ('/usr/bin/' + name if Path('/usr/bin/' + name).exists() else None)
    return found


def _save(image_path, target):
    with Image.open(image_path) as im:
        thumb = ImageOps.exif_transpose(im).convert('RGB')
        thumb.thumbnail((720, 540))
        partial = Path(target).with_suffix('.partial.jpg')
        thumb.save(partial, quality=88)
        partial.replace(target)


def make_preview(source, target, work_root):
    """Write a JPEG preview of `source` to `target`; return True on success."""
    source = Path(source)
    ext = source.suffix.lower()
    with tempfile.TemporaryDirectory(prefix='native-preview-', dir=work_root) as work:
        work = Path(work)
        try:
            if ext in HEIF:
                tool = _tool('sips')
                if not tool:
                    return False
                out = work / 'preview.jpg'
                subprocess.run([tool, '-s', 'format', 'jpeg', '-Z', '1440', str(source), '--out', str(out)],
                               check=True, capture_output=True, timeout=TIMEOUT)
            elif ext in {'.mp4', '.mov'}:
                tool = _tool('qlmanage')
                if not tool:
                    return False
                subprocess.run([tool, '-t', '-s', '720', '-o', str(work), str(source)],
                               check=True, capture_output=True, timeout=TIMEOUT)
                found = sorted(work.glob('*.png'))
                if not found:
                    return False
                out = found[0]
            else:
                return False
            if not out.is_file() or not out.stat().st_size:
                return False
            _save(out, target)
            return True
        except (OSError, ValueError, subprocess.SubprocessError):
            return False
