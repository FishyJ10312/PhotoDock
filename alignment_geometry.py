"""Shared source-to-reference geometry for RGB, exclusions and support points."""
import cv2
import numpy as np


def validated_transform(matrix, shape):
    transform=np.asarray(matrix)
    if (transform.shape not in ((2,3),(3,3)) or transform.dtype.kind!='f'
            or not np.isfinite(transform).all()):
        raise ValueError('背景变换矩阵无效')
    if transform.shape==(2,3):
        return transform
    normalized=transform.astype(np.float64)
    if abs(float(normalized[2,2]))<1e-8:
        raise ValueError('透视变换不可归一化')
    normalized=normalized/normalized[2,2]
    if abs(float(np.linalg.det(normalized)))<1e-12:
        raise ValueError('透视变换不可逆')
    h,w=shape[:2]
    corners=np.float64([[0,0],[w-1,0],[0,h-1],[w-1,h-1]])
    if np.min(corners@normalized[2,:2]+1)<=1e-6:
        raise ValueError('透视变换跨越不可见边界')
    # Keep the exact RGB-warp coefficients. Mathematically equivalent scalar
    # normalization can cross a fixed-point interpolation boundary in a mask.
    return transform


def warp_frame(values, matrix, size, *, flags=cv2.INTER_LINEAR):
    transform=validated_transform(matrix,values.shape)
    warp=cv2.warpPerspective if transform.shape==(3,3) else cv2.warpAffine
    return warp(values,transform,size,flags=flags,borderMode=cv2.BORDER_CONSTANT,borderValue=0)


def project_points(points, matrix, shape):
    transform=validated_transform(matrix,shape)
    points=np.asarray(points,dtype=np.float64)
    if transform.shape==(2,3):
        return np.column_stack([points,np.ones(len(points))])@transform.T
    normalized=transform.astype(np.float64)/transform[2,2]
    full=np.column_stack([points,np.ones(len(points))])@normalized.T
    if np.any(full[:,2]<=1e-6):
        raise ValueError('透视点位不可见')
    return full[:,:2]/full[:,2:]
