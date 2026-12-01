"""Classical shadow features; source RGB is never changed or rendered blurred."""
import cv2
import numpy as np


def features(rgb,object_mask):
    if rgb.dtype!=np.uint8 or object_mask.dtype!=bool or object_mask.shape!=rgb.shape[:2]:raise ValueError('Native RGB and selected object mask required')
    im=rgb.astype(np.float32)/255.;h,w=object_mask.shape
    gray=cv2.cvtColor(im,cv2.COLOR_RGB2GRAY)
    local3=cv2.GaussianBlur(gray,(0,0),3);local15=cv2.GaussianBlur(gray,(0,0),15)
    mean5=cv2.boxFilter(gray,-1,(5,5));var5=np.maximum(0,cv2.boxFilter(gray*gray,-1,(5,5))-mean5*mean5)
    dx=cv2.Sobel(gray,cv2.CV_32F,1,0,ksize=3,scale=1/8);dy=cv2.Sobel(gray,cv2.CV_32F,0,1,ksize=3,scale=1/8)
    yy,xx=np.nonzero(object_mask)
    if not len(xx):raise ValueError('Selected object is absent')
    height=max(8,float(yy.max()-yy.min()+1));cx=float((xx.min()+xx.max())/2);bottom=float(yy.max())
    y,x=np.indices((h,w),dtype=np.float32);distance=cv2.distanceTransform((~object_mask).astype('uint8'),cv2.DIST_L2,5)/height
    chroma=im/np.maximum(im.sum(-1,keepdims=True),.03)
    obj_mean=im[object_mask].mean(0);difference=np.linalg.norm(im-obj_mean,axis=-1)
    planes=[im[...,0],im[...,1],im[...,2],gray,chroma[...,0],chroma[...,1],
            (gray-local15)/np.maximum(local15,.05),(gray-local3)/np.maximum(local3,.05),
            np.hypot(dx,dy),np.sqrt(var5),distance,np.clip((x-cx)/height,-4,4),np.clip((y-bottom)/height,-4,4),difference]
    matrix=np.stack(planes,axis=-1).astype(np.float32)
    return matrix,(distance<=2.)&~object_mask


def associated_mask(probability,object_mask):
    raw=(probability>=.95)&~object_mask
    vicinity=cv2.dilate(object_mask.astype('uint8'),cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(11,11)))>0
    count,labels,stats,_=cv2.connectedComponentsWithStats(raw.astype('uint8'),8)
    touching=np.unique(labels[vicinity]);result=np.zeros_like(raw)
    for key in touching:
        if key and stats[key,cv2.CC_STAT_AREA]>=16:result |= labels==key
    return result
