"""One isolated, bounded original/embedded-preview load. Input media is read-only."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import sys

MAX_PIXELS=80_000_000


def _jpeg_orientation(payload, orientation):
    """Update display-only Exif while retaining every compressed image byte."""
    from PIL import Image
    with Image.open(io.BytesIO(payload)) as image:
        exif = image.getexif()
        if exif.get(274, 1) == orientation:
            return payload
        exif[274] = orientation
        metadata = exif.tobytes()
    if len(metadata) > 65533:
        raise ValueError('内嵌 JPEG 的方向信息过大')
    parts = [payload[:2], b'\xff\xe1', (len(metadata) + 2).to_bytes(2, 'big'), metadata]
    position = 2
    while position < len(payload):
        start = position
        if payload[position] != 255:
            break
        while position < len(payload) and payload[position] == 255:
            position += 1
        if position == len(payload):
            break
        marker = payload[position]
        position += 1
        if marker in (0xda, 0xd9):
            return b''.join(parts) + payload[start:]
        if marker == 0x01 or 0xd0 <= marker <= 0xd7:
            parts.append(payload[start:position])
            continue
        length = int.from_bytes(payload[position:position + 2], 'big')
        end = position + length
        if length < 2 or end > len(payload):
            break
        if marker != 0xe1 or payload[position + 2:position + 8] != b'Exif\x00\x00':
            parts.append(payload[start:end])
        position = end
    raise ValueError('内嵌 JPEG 结构不完整')


def render(request, directory):
    from PIL import Image
    source=Path(request['path']);target=Path(directory)
    if request['kind']!='raw' and source.suffix.lower() not in ('.jpg','.jpeg','.png','.tif','.tiff'):
        raise ValueError('大图浏览支持JPEG、PNG、TIFF及可提取内嵌预览的RAW；此文件仍可标记星级')
    try:fd=os.open(source,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:raise ValueError('原片位置已失联；请连接原片所在磁盘，或重新定位原片') from None
    except PermissionError:raise ValueError('无法读取原片；请检查磁盘访问权限，或重新定位原片') from None
    def identity(st):return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
    with os.fdopen(fd,'rb') as stream:
        before=os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size!=request['bytes'] or before.st_size>512*1024**2:
            raise ValueError('原片位置或大小已变化，或文件超过512MB浏览上限')
        local=target/('input'+source.suffix.lower());h=hashlib.sha256()
        with local.open('xb') as out:
            for chunk in iter(lambda:stream.read(1024*1024),b''):h.update(chunk);out.write(chunk)
        if h.hexdigest()!=request['sha'] or identity(os.fstat(stream.fileno()))!=identity(before) or identity(source.lstat())!=identity(before):
            raise ValueError('原片内容已变化，本次未显示；归档原片未改动')
    kind='original';ext=source.suffix.lower()
    if request['kind']=='raw':
        try:
            import rawpy
            with rawpy.imread(str(local)) as raw:
                thumb=raw.extract_thumb()
                if thumb.format==rawpy.ThumbFormat.JPEG:
                    encoded=target/'embedded.jpg';encoded.write_bytes(thumb.data)
                else:
                    encoded=target/'embedded.png'
                    with Image.fromarray(thumb.data) as im:im.save(encoded)
        except Exception:
            from raw_preview import extract_arw_jpeg
            embedded = extract_arw_jpeg(local)
            if embedded is None:
                raise ValueError('无法读取这张 RAW 的内嵌预览；可继续翻片或标记星级') from None
            payload, orientation = embedded
            encoded = target / 'embedded.jpg'
            encoded.write_bytes(_jpeg_orientation(payload, orientation))
        local=encoded;kind='embedded'
    elif ext not in ('.jpg','.jpeg','.png','.tif','.tiff'):
        raise ValueError('大图浏览支持JPEG、PNG、TIFF及可提取内嵌预览的RAW；此文件仍可标记星级')
    with Image.open(local) as im:
        w,h=im.size
        if w*h>MAX_PIXELS:raise ValueError('照片超过8000万像素浏览上限；原片保持不变')
        fmt=im.format
        if fmt=='PNG':
            # PNG getexif() may decode the whole bitmap and invalidate verify().
            exif=Image.Exif()
            if im.info.get('exif'):exif.load(im.info['exif'])
            orientation=exif.get(274,1)
        else:orientation=im.getexif().get(274,1)
        if orientation in (5,6,7,8):w,h=h,w
        if fmt in ('JPEG','PNG'):
            im.verify();mime='image/jpeg' if fmt=='JPEG' else 'image/png'
            shutil.copyfile(local,target/'display')
        else:
            from pixels import srgb_image
            from PIL import ImageCms
            with srgb_image(im,None) as display:
                display.save(target/'display',format='PNG',icc_profile=ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes())
            mime='image/png';kind='converted'
    return dict(width=w,height=h,kind=kind,mime=mime)


if __name__=='__main__':
    try:
        request=json.load(sys.stdin);result=render(request,sys.argv[1]);print(json.dumps(result))
    except Exception as e:
        print(json.dumps({'error':str(e) or '无法读取这张照片的预览'}));sys.exit(1)
