"""COCO compressed-run codec, adapted from the official maskApi.c L190-215.

Copyright (c) 2014, Piotr Dollar and Tsung-Yi Lin. BSD 2-Clause.
See COCO-LICENSE.txt. No pycocotools installation or mutable dataset labels.
"""
import numpy as np


def runs_from_string(text):
    runs=[];position=0
    while position<len(text):
        value=0;shift=0
        while True:
            code=ord(text[position])-48;position+=1
            if not 0<=code<=63:raise ValueError('Invalid compressed COCO count')
            value|=(code&31)<<(5*shift);shift+=1
            if not code&32:
                if code&16:value|=-1<<(5*shift)
                break
            if position>=len(text) or shift>12:raise ValueError('Truncated COCO count')
        if len(runs)>2:value+=runs[-2]
        if value<0:raise ValueError('Negative COCO run')
        runs.append(value)
    return runs


def runs_to_string(runs):
    result=[]
    for index,count in enumerate(runs):
        value=count-(runs[index-2] if index>2 else 0)
        while True:
            code=value&31;value>>=5
            more=(value!=-1) if code&16 else (value!=0)
            result.append(chr((code|(32 if more else 0))+48))
            if not more:break
    return ''.join(result)


def decode(rle):
    h,w=map(int,rle['size']);runs=runs_from_string(rle['counts'])
    if sum(runs)!=h*w or runs_to_string(runs)!=rle['counts']:raise ValueError('RLE size/roundtrip invalid')
    flat=np.zeros(h*w,bool);offset=0
    for i,count in enumerate(runs):
        if i&1:flat[offset:offset+count]=True
        offset+=count
    return flat.reshape((h,w),order='F')
