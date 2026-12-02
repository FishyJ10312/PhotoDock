"""Convert the official torchvision person-segmentation weights to ONNX.

Offline conversion only: no learning, training or fine-tuning.

PhotoDock does not ship these weights. Download them yourself from the
official torchvision URL below, then run, for example:

    python qa/export_person_model_v0423.py --weights deeplabv3_mobilenet_v3_large-fc3c493d.pth

The converted model is written to models/ by default. The runtime checks it
against the SHA-256 pinned in people_mask.py and models/person-model.json.
Build tools: torch 2.8.0, torchvision 0.23.0, onnx, opencv-python-headless and
numpy. They are needed only for this conversion, not to run PhotoDock.
"""
from pathlib import Path
import argparse,hashlib,json,sys

SOURCE_URL='https://download.pytorch.org/models/deeplabv3_mobilenet_v3_large-fc3c493d.pth'
SOURCE_SHA256='fc3c493d68e89cc31ef488c803d5d7dd2f3190fb570598faa49fef69be8e5e70'
EXPECTED_SHA256='196734c32cca8e509627c30cc8df3ded2e578a15d7654e476fbdc85f7f1e2850'
ROOT=Path(__file__).resolve().parents[1]


def sha256(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for chunk in iter(lambda:f.read(1<<20),b''):h.update(chunk)
    return h.hexdigest()


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--weights',type=Path,required=True,help='official torchvision .pth downloaded from '+SOURCE_URL)
    p.add_argument('--out-dir',type=Path,default=ROOT/'models',help='output folder (default: models/)')
    a=p.parse_args(argv)
    if sha256(a.weights)!=SOURCE_SHA256:
        sys.exit('The weights file does not match the official SHA-256 %s. Download it again from %s'%(SOURCE_SHA256,SOURCE_URL))
    import torch,cv2,numpy as np
    from torchvision.models.segmentation import deeplabv3_mobilenet_v3_large
    a.out_dir.mkdir(parents=True,exist_ok=True)
    net=deeplabv3_mobilenet_v3_large(weights=None,weights_backbone=None,aux_loss=True)
    net.load_state_dict(torch.load(a.weights,map_location='cpu',weights_only=True));net.aux_classifier=None;net.eval();torch.set_num_threads(4)

    class Person(torch.nn.Module):
        def __init__(self):super().__init__();self.net=net
        def forward(self,x):return self.net(x)['out'].softmax(1)[:,15:16]

    model=Person().eval();image=torch.randn(1,3,520,704)
    out=a.out_dir/'person-deeplabv3-mobilenet-v3.onnx'
    with torch.inference_mode():
        torch.onnx.export(model,image,out,opset_version=17,input_names=['image'],output_names=['person'],dynamo=False)
        expected=model(image).numpy()
    dnn=cv2.dnn.readNet(str(out));dnn.setInput(image.numpy());actual=dnn.forward()
    error=float(np.max(np.abs(expected-actual)));assert error<1e-4,error
    digest=sha256(out)
    record={'source':SOURCE_URL,'source_sha256':SOURCE_SHA256,'sha256':digest,'input':[1,3,520,704],
            'output':'person class 15 probability','opset':17,'torch_opencv_max_abs_difference_random_tensor':error,
            'training':False,'torch_version':torch.__version__,'bytes':out.stat().st_size}
    print(json.dumps(record,indent=2))
    if digest!=EXPECTED_SHA256:
        sys.exit('Converted model SHA-256 %s differs from the pinned %s. Use torch 2.8.0 and torchvision 0.23.0.'%(digest,EXPECTED_SHA256))
    print('Wrote',out)


if __name__=='__main__':main()
