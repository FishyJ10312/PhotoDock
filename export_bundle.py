"""Publish image, comparison reference and recipe as one completed directory."""
import os
import tempfile
from pathlib import Path

from PIL import Image
from core import atomic_json, sync_directory


def save_export_bundle(root, job_id, pixels, reference, recipe, options, profile, display=None):
    try:
        return _save(root, job_id, pixels, reference, recipe, options, profile, display)
    except OSError as error:
        # The staging directory is already removed; nothing partial is visible.
        from job_resources import DISK_FULL_MESSAGE, disk_full
        if disk_full(error):
            raise ValueError(DISK_FULL_MESSAGE) from error
        raise


def _save(root, job_id, pixels, reference, recipe, options, profile, display):
    root = Path(root)
    destination = root / job_id
    # Never replace an existing export or follow a pre-existing symlink.
    if os.path.lexists(destination):
        raise FileExistsError('导出位置已存在，本次未覆盖任何文件')
    with tempfile.TemporaryDirectory(prefix='.export-', dir=root) as directory:
        stage = Path(directory)
        output = stage / (job_id + '.' + ('tif' if options.get('format') == 'TIFF16' else recipe['format']))
        reference_path = stage / (job_id + '.reference.png')
        files = [(output, pixels, options), (reference_path, reference, {'format':'PNG'})]
        if display is not None:
            # Browsers cannot show 16-bit TIFF; thumbnails and comparison use this.
            files.append((stage / (job_id + '.display.jpg'), display, {'format':'JPEG','quality':95,'subsampling':0}))
        for path, array, settings in files:
            with path.open('xb') as stream:
                if settings.get('format') == 'TIFF16':
                    from hidepth import write_tiff16
                    write_tiff16(stream, array, profile)
                else:
                    with Image.fromarray(array) as image:
                        image.save(stream, icc_profile=profile, **settings)
                stream.flush()
                os.fsync(stream.fileno())
        atomic_json(output.with_suffix('.json'), recipe)
        sync_directory(stage)
        # Composers are serialized by the library. Check again before the only
        # publication operation; failures before here leave no visible bundle.
        if os.path.lexists(destination):
            raise FileExistsError('导出位置已存在，本次未覆盖任何文件')
        os.rename(stage, destination)
        # If this durability check fails, retain the already complete directory.
        # Never remove a published bundle in response to a later error.
        sync_directory(root)
    return destination / output.name
