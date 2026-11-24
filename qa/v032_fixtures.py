"""Deterministic generated fixtures; no user photographs or external resources."""
import cv2
import numpy as np


def moving_scene(width=960, height=640, camera_shift=(0,0), subject_shift=12,
                 textured_background=True):
    rng = np.random.default_rng(932)
    background = np.full((height,width,3), 224, np.uint8)
    roi = [.25,.20,.75,.80]
    x1,y1,x2,y2 = (int(roi[0]*width),int(roi[1]*height),int(roi[2]*width),int(roi[3]*height))
    if textured_background:
        for _ in range(140):
            x,y = int(rng.integers(35,width-35)),int(rng.integers(35,height-35))
            if x1-65 < x < x2+65 and y1-65 < y < y2+65:
                continue
            size=int(rng.integers(6,16))
            cv2.rectangle(background,(x,y),(x+size,y+size),(65,90,80),-1)
            cv2.line(background,(x,y),(x+size,y+size),(255,255,255),2)
    subject = rng.integers(15,225,(y2-y1,x2-x1,3),dtype=np.uint8)
    # Fine eyes/seam provide visible detail in the comparison demo.
    cv2.line(subject,(80,80),(110,80),(255,255,255),2)
    cv2.circle(subject,(95,80),3,(0,0,0),-1)
    ref = background.copy()
    ref[y1:y2,x1:x2] = subject
    dx,dy = camera_shift
    source = cv2.warpAffine(background,np.float32([[1,0,dx],[0,1,dy]]),(width,height),borderMode=cv2.BORDER_REFLECT_101)
    sx,sy = x1+subject_shift+dx,y1+dy
    source[sy:sy+subject.shape[0],sx:sx+subject.shape[1]] = subject
    return ref,source,roi


def corner_chart(width, height):
    image = np.full((height,width,3), 232, np.uint8)
    colors=[(230,40,40),(35,160,60),(35,70,230),(240,190,25)]
    size=max(12,min(width,height)//12)
    for (x,y),color in zip([(0,0),(width-size,0),(0,height-size),(width-size,height-size)],colors):
        image[y:y+size,x:x+size]=color
    cv2.line(image,(width//2,0),(width//2,height-1),(20,20,20),1)
    cv2.line(image,(0,height//2),(width-1,height//2),(20,20,20),1)
    cv2.circle(image,(width//2,height//2),5,(10,10,10),1)
    return image
