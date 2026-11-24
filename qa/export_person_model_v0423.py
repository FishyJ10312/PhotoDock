"""Offline conversion of official torchvision weights, no learning or training."""
from pathlib import Path
import hashlib,json,sys
import torch,cv2,numpy as np
from torchvision.models.segmentation import deeplabv3_mobilenet_v3_large
ROOT=Path(__file__).resolve().parents[1];STAGE=ROOT.parent/'photodock-v0423-staging';DEST=STAGE/'models';DEST.mkdir(exist_ok=True)
p=ROOT/'qa/v0423-clear/model-probe/deeplabv3_mobilenet_v3_large-fc3c493d.pth'
net=deeplabv3_mobilenet_v3_large(weights=None,weights_backbone=None,aux_loss=True);net.load_state_dict(torch.load(p,map_location='cpu',weights_only=True));net.aux_classifier=None;net.eval();torch.set_num_threads(4)
class Person(torch.nn.Module):
 def __init__(self):super().__init__();self.net=net
 def forward(self,x):return self.net(x)['out'].softmax(1)[:,15:16]
model=Person().eval();image=torch.randn(1,3,520,704)
out=DEST/'person-deeplabv3-mobilenet-v3.onnx'
with torch.inference_mode():
 torch.onnx.export(model,image,out,opset_version=17,input_names=['image'],output_names=['person'],dynamo=False)
 expected=model(image).numpy()
dnn=cv2.dnn.readNet(str(out));dnn.setInput(image.numpy());actual=dnn.forward();error=float(np.max(np.abs(expected-actual)));assert error<1e-4,error
record={'source':'https://download.pytorch.org/models/deeplabv3_mobilenet_v3_large-fc3c493d.pth','source_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'sha256':hashlib.sha256(out.read_bytes()).hexdigest(),'input':[1,3,520,704],'output':'person class 15 probability','opset':17,'torch_opencv_max_abs_difference_random_tensor':error,'training':False,'torch_version':torch.__version__,'bytes':out.stat().st_size}
(DEST/'person-model.json').write_text(json.dumps(record,indent=2)+'\n');print(record)
