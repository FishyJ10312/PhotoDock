"""Private, bounded file protocol for local segmentation.

A native DNN fault cannot terminate PhotoDock's FTP/archive process. No network,
user paths, pickle, face identity, or training. Parent owns the temporary folder.
"""
from pathlib import Path
import sys
import cv2
import numpy as np


def main():
    # In this isolated process only: avoid macOS OpenCV 5 DNN parallel Resize fault.
    cv2.setNumThreads(1)
    net=cv2.dnn.readNet(sys.argv[1]);folder=Path(sys.argv[2])
    detector=None
    print('ready',flush=True)
    for command in sys.stdin.buffer:
        if command not in (b'predict\n',b'detect\n'):raise ValueError('unknown request')
        tensor=np.load(folder/'input.npy',allow_pickle=False)
        shape=(1,3,520,704) if command==b'predict\n' else (1,3,640,640)
        if tensor.shape!=shape or tensor.dtype!=np.float32 or not np.isfinite(tensor).all():raise ValueError('invalid input')
        if command==b'detect\n':
            if detector is None:detector=cv2.dnn.readNet(sys.argv[3])
            detector.setInput(tensor);prob=detector.forward();expected=(1,8400,85)
        else:
            net.setInput(tensor);prob=net.forward();expected=(1,1,520,704)
        if prob.shape!=expected or prob.dtype!=np.float32 or not np.isfinite(prob).all():raise ValueError('invalid output')
        np.save(folder/'output.npy',prob,allow_pickle=False)
        print('ok',flush=True)


if __name__=='__main__':
    try:main()
    except Exception:
        print('error',flush=True);sys.exit(1)
