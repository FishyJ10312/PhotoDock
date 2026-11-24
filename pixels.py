"""Shared Pillow-only display decoding; archived files are never rewritten."""
import io
from PIL import Image, ImageCms, ImageOps


def srgb_image(source, max_side=4000):
    profile = source.info.get('icc_profile')
    bits = getattr(source, 'tag_v2', {}).get(258, ())
    im = ImageOps.exif_transpose(source)
    if im.mode.startswith('I;16') or (im.mode == 'I' and (source.format == 'PNG' or bits in (16, (16,)))):
        # Preserve the 16-bit grayscale range when quantizing the 8-bit workspace.
        im = im.convert('I').point(lambda value: (value + 128) / 257).convert('L')
    elif im.mode in ('I', 'F'):
        raise ValueError('暂不支持 32 位整数或浮点图像，请先导出普通 RGB 图像')
    if profile:
        if im.mode in ('P', 'RGBA', 'RGBX'):
            im = im.convert('RGB')
        try:
            im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                                          ImageCms.createProfile('sRGB'), outputMode='RGB')
        except (ImageCms.PyCMSError, ValueError, TypeError, OSError) as error:
            raise ValueError('无法读取输入色彩配置，请先转换为 sRGB 后重试') from error
    else:
        im = im.convert('RGB')
    if max_side is not None:
        im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    return im
