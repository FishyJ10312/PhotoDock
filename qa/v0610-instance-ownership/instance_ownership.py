"""Identify selected-instance matter, not merely any moving semantic pixel.

These maps are evidence for source exclusion. They never resample output RGB.
Every vote ends inside a frozen foreground core in another original frame.
The QA runner uses a research baseline, not newly confirmed user selections.
"""
import cv2
import numpy as np


def selected_core(selected,novelty):
    interior=cv2.erode(np.asarray(selected,np.uint8),np.ones((3,3),np.uint8),
                       borderType=cv2.BORDER_CONSTANT,borderValue=0)>0
    return interior & (novelty>6) & (novelty<300)


def instance_votes(rgb,cores,index,load_pair,*,hops=3):
    n,h,w=cores.shape
    yy,xx=np.mgrid[:h,:w].astype(np.float32)
    total=np.zeros((h,w),np.uint8);directions=[]
    source=np.asarray(rgb[index],np.float32)
    for direction in (-1,1):
        sx=xx.copy();sy=yy.copy();valid=np.ones((h,w),bool)
        informative=np.zeros((h,w),bool);votes=np.zeros((h,w),np.uint8)
        for step in range(1,hops+1):
            previous=index+direction*(step-1);following=index+direction*step
            if not 0<=following<n:break
            f,back=load_pair(previous,following)
            fx=cv2.remap(f[...,0],sx,sy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
            fy=cv2.remap(f[...,1],sx,sy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
            tx=sx+fx;ty=sy+fy
            bx=cv2.remap(back[...,0],tx,ty,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
            by=cv2.remap(back[...,1],tx,ty,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
            current=cv2.remap(np.asarray(rgb[previous],np.float32),sx,sy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
            moved=cv2.remap(np.asarray(rgb[following],np.float32),tx,ty,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
            stationary=cv2.remap(np.asarray(rgb[following],np.float32),sx,sy,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)
            error=np.max(np.abs(moved-current),-1)
            fixed=np.max(np.abs(stationary-current),-1)
            valid &= (tx>=0)&(ty>=0)&(tx<=w-1)&(ty<=h-1)
            valid &= np.hypot(fx+bx,fy+by)<=1.5
            valid &= (error<=28)&(np.hypot(fx,fy)>=.75)
            informative |= error+3<fixed
            # Do not accumulate low-contrast drift into a different material.
            direct_error=np.max(np.abs(moved-source),-1)
            endpoint=cv2.remap(np.asarray(cores[following],np.float32),tx,ty,
                cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT)>.999
            votes += valid & informative & (direct_error<=28) & endpoint
            sx,sy=tx,ty
        total+=votes;directions.append(votes)
    return total,directions
