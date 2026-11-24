"""Frozen v0.4.1 read_rgb for generated-data pixel/resource comparisons.

Shares unchanged sRGB LUT/encoder and profile decoder with production.
"""
import cv2
import numpy as np
from PIL import Image
from pixels import srgb_image
from imaging import _LINEAR_LUT, encode


def read_rgb(path, max_side=4000):
    if type(max_side) is not int or max_side < 1:
        raise ValueError('图像最长边必须为正整数')
    with Image.open(path) as src:
        # Apply orientation and the embedded profile before any resampling.
        rgb = srgb_image(src, None)
    w, h = rgb.size
    if max(w, h) <= max_side:
        return np.array(rgb)
    scale = max_side / max(w, h)
    size = (max(1, round(w*scale)), max(1, round(h*scale)))
    result = np.empty((size[1], size[0], 3), np.uint8)
    # Area integration in linear light avoids darkening fine bright details.
    # One channel at a time bounds memory for full-resolution camera JPEGs.
    # The decoded working input remains 8-bit sRGB, as in the existing pipeline.
    for channel in range(3):
        plane = np.asarray(rgb.getchannel(channel))
        reduced = cv2.resize(_LINEAR_LUT[plane], size, interpolation=cv2.INTER_AREA)
        result[..., channel] = encode(reduced)
    return result

