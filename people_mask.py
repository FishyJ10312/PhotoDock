"""Offline, pinned person segmentation; no face recognition, upload or training.

Model: torchvision DeepLabV3 MobileNetV3 COCO_WITH_VOC_LABELS_V1.
See models/README.md for provenance, conversion and third-party notices.
"""
from pathlib import Path
import hashlib,os,selectors,subprocess,sys,tempfile,time
import cv2
import numpy as np
from PIL import Image

MODEL_SHA256='196734c32cca8e509627c30cc8df3ded2e578a15d7654e476fbdc85f7f1e2850'
MODEL_PATH=Path(__file__).resolve().parent/'models/person-deeplabv3-mobilenet-v3.onnx'

class PersonMasker:
    def __init__(self,path=None,*,small_people=False,shadow_support=False):
        path=Path(path) if path is not None else MODEL_PATH
        self.process=None;self.temp=None;self.timeout=60.;self.detector_verified=False
        self.cycle_guard=None;self.reference_transform=None;self.rider_refinements=0;self.rider_vehicles=0;self.enable_detail=small_people;self.detail_frames=0;self.detail_boxes=0;self.detail_limited=0
        self.person_context_attempts=0;self.person_context_added_pixels=0
        self.cycle_context_proposals=0;self.cycle_context_rechecks=0;self.cycle_context_rescued=0;self.cycle_context_matches=[]
        self.tiny_neighborhood_totals={}
        self.enable_shadow_support=shadow_support;self.last_shadow_support=()
        try:
            with path.open('rb') as f:
                h=hashlib.sha256()
                for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
            if h.hexdigest()!=MODEL_SHA256:raise ValueError('人体模型校验失败，请恢复随软件提供的模型文件')
        except OSError as error:raise ValueError('缺少本地人体模型；请恢复模型文件或关闭“识别人像并清除”') from error
        try:
            self.temp=tempfile.TemporaryDirectory(prefix='photodock-person-')
            self.process=subprocess.Popen([sys.executable,str(Path(__file__).with_name('person_worker.py')),str(path.resolve()),self.temp.name,str(MODEL_PATH.with_name('person-detector-yolox.onnx'))],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            self._reply('ready')
        except Exception:
            self.close();raise

    def _reply(self,expected):
        deadline=time.monotonic()+self.timeout;reply=bytearray()
        with selectors.DefaultSelector() as poll:
            poll.register(self.process.stdout,selectors.EVENT_READ)
            while b'\n' not in reply and len(reply)<128:
                left=deadline-time.monotonic()
                if left<=0 or not poll.select(left):raise ValueError('人体识别超时；无线接收仍可继续，请减少照片或关闭人像识别后重试')
                block=os.read(self.process.stdout.fileno(),128-len(reply))
                if not block:raise ValueError('人体识别进程异常退出；无线接收仍可继续，请重新生成')
                reply.extend(block)
        if bytes(reply)!=(expected+'\n').encode():raise ValueError('人体识别未完成；无线接收仍可继续，请重新生成')

    def close(self):
        proc=self.process;self.process=None
        cleanup_error=None
        if proc is not None:
            try:
                if proc.stdin:
                    try:proc.stdin.close()
                    except (OSError,ValueError) as error:cleanup_error=error
                try:proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
            finally:
                if proc.stdout:
                    try:proc.stdout.close()
                    except (OSError,ValueError) as error:cleanup_error=cleanup_error or error
        if self.temp is not None:
            self.temp.cleanup();self.temp=None
        if cleanup_error is not None:
            raise OSError('识别进程已退出，部分管道资源未能正常关闭') from cleanup_error

    def probability(self,rgb):
        if rgb.ndim!=3 or rgb.shape[2]!=3 or rgb.dtype!=np.uint8:
            raise ValueError('人体识别需要 8 位 RGB 图像')
        h,w=rgb.shape[:2];scale=min(704/w,520/h);sw,sh=max(1,round(w*scale)),max(1,round(h*scale))
        x,y=(704-sw)//2,(520-sh)//2
        small=np.asarray(Image.fromarray(rgb).resize((sw,sh),Image.Resampling.BILINEAR),dtype=np.float32)/255
        tensor=np.zeros((1,3,520,704),np.float32)
        tensor[0,:,y:y+sh,x:x+sw]=((small-[.485,.456,.406])/[.229,.224,.225]).transpose(2,0,1)
        if self.process is None or self.temp is None:raise ValueError('人体识别已结束，请重新生成')
        prob=self._infer(tensor,b'predict\n')
        if prob.shape!=(1,1,520,704) or not np.isfinite(prob).all():
            raise ValueError('人体模型输出无效，本次未生成成片')
        prob=cv2.resize(prob[0,0,y:y+sh,x:x+sw],(w,h),interpolation=cv2.INTER_LINEAR)
        return prob

    def _infer(self,tensor,command):
        try:
            folder=Path(self.temp.name)
            np.save(folder/'input.npy',tensor,allow_pickle=False)
            self.process.stdin.write(command);self.process.stdin.flush()
            self._reply('ok')
            return np.load(folder/'output.npy',allow_pickle=False)
        except Exception as error:
            self.close()
            if isinstance(error,ValueError):raise
            raise ValueError('人体识别未完成；无线接收仍可继续，请重新生成') from error

    def _detect(self,rgb,classes=(0,)):
        from small_people import detector_tensor,decode_boxes,DETECTOR_SHA256
        if not self.detector_verified:
            path=MODEL_PATH.with_name('person-detector-yolox.onnx')
            try:
                if hashlib.sha256(path.read_bytes()).hexdigest()!=DETECTOR_SHA256:
                    raise ValueError('小人物模型校验失败，请恢复随软件提供的模型文件')
            except OSError as error:raise ValueError('缺少本地小人物模型，请恢复模型文件') from error
            self.detector_verified=True
        tensor,scale=detector_tensor(rgb)
        return decode_boxes(self._infer(tensor,b'detect\n'),scale,classes=classes)

    def set_reference_transform(self,mat):
        # Composer supplies validated source-to-main affine or perspective geometry.
        self.reference_transform=mat

    def predict(self,rgb):
        self.last_shadow_support=()
        prob=self.probability(rgb)
        h,w=rgb.shape[:2]
        radius=max(2,round(max(h,w)*.008))
        mask=cv2.dilate((prob>.2).astype(np.uint8),np.ones((radius*2+1,radius*2+1),np.uint8)).astype(bool)
        if not self.enable_detail or max(h,w)<1200:
            if getattr(self,'enable_shadow_support',False):
                from attached_shadows import person_foot_support
                self.last_shadow_support=person_foot_support(prob>.6,mask)
            return mask
        from small_people import detail_windows,merge_small_boxes,refinement_crop,refinement_mask,scale_aware_base_mask,rider_vehicle_mask,confirmed_rider_boxes,rider_refinement_crop
        boxes=[]
        for x0,y0,x1,y1 in detail_windows(h,w):
            for x,y,bw,bh,score in self._detect(rgb[y0:y1,x0:x1]):
                # Partial boxes at crop cuts are covered by overlapping windows.
                if (x0 and x<1) or (y0 and y<1):continue
                if (x1<w and x+bw>x1-x0-1) or (y1<h and y+bh>y1-y0-1):continue
                boxes.append([x+x0,y+y0,bw,bh,score])
        boxes,limited=merge_small_boxes(boxes,h,w)
        mask=scale_aware_base_mask(prob,boxes)
        strong_person=prob>.6
        from person_context import person_context_crop,weak_cycle_proposal,best_cycle_match,box_iou,MAX_PERSON_CONTEXTS,MAX_CYCLE_RECHECKS,MAX_CYCLE_PROPOSALS
        from tiny_neighborhood import confirmed_seed,append_neighborhood
        tiny_seeds={}
        context_calls=0
        for box in boxes:
            crop=refinement_crop(box,h,w);x0,y0,x1,y1=crop
            local=self.probability(rgb[y0:y1,x0:x1])
            refined=refinement_mask(local,box,crop)
            mask[y0:y1,x0:x1]|=refined
            strong_person[y0:y1,x0:x1]|=(local>.6)&refined
            seed=confirmed_seed(local,box,crop,h,w)
            if seed is not None:tiny_seeds[seed]=list(seed)
            # Keep the old refinement first. A wider context may only add real
            # source exclusions, never replace or shrink the original mask.
            context=person_context_crop(box,refined,crop,h,w) if context_calls<MAX_PERSON_CONTEXTS else None
            if context is not None:
                context_calls+=1;self.person_context_attempts=getattr(self,'person_context_attempts',0)+1
                cx0,cy0,cx1,cy1=context
                wider=self.probability(rgb[cy0:cy1,cx0:cx1])
                extra=refinement_mask(wider,box,context)
                target=mask[cy0:cy1,cx0:cx1]
                self.person_context_added_pixels=getattr(self,'person_context_added_pixels',0)+int((extra&~target).sum())
                target|=extra;strong_person[cy0:cy1,cx0:cx1]|=(wider>.6)&extra
                seed=confirmed_seed(wider,box,context,h,w)
                if seed is not None:tiny_seeds[seed]=list(seed)
        tiny_stats,tiny_confirmed=append_neighborhood(rgb,mask,strong_person,list(tiny_seeds.values()),
            self._detect,self.probability,context_remaining=MAX_PERSON_CONTEXTS-context_calls)
        totals=dict(getattr(self,'tiny_neighborhood_totals',{}))
        for key,value in tiny_stats.items():totals[key]=totals.get(key,0)+value
        self.tiny_neighborhood_totals=totals
        # One full-image pass sees cycles cut by the small-person windows.
        # Only bicycles/motorcycles with separate strong human semantics qualify.
        cycle_boxes=self._detect(rgb,classes=(1,3))
        # Weak global detections are proposals only. Acceptance uses the real
        # local score, mapped overlap and existing strong-human geometry.
        cycle_boxes=list(cycle_boxes[:MAX_CYCLE_PROPOSALS]);cycle_calls=0
        for index,proposal in enumerate(cycle_boxes):
            if not weak_cycle_proposal(strong_person,proposal):continue
            self.cycle_context_proposals=getattr(self,'cycle_context_proposals',0)+1
            if cycle_calls>=MAX_CYCLE_RECHECKS:continue
            context=rider_refinement_crop(proposal,h,w);cx0,cy0,cx1,cy1=context
            cycle_calls+=1;self.cycle_context_rechecks=getattr(self,'cycle_context_rechecks',0)+1
            local_boxes=self._detect(rgb[cy0:cy1,cx0:cx1],classes=(1,3))
            matched=best_cycle_match(local_boxes,context,proposal,strong_person)
            if matched is not None:
                cycle_boxes[index]=matched;self.cycle_context_rescued=getattr(self,'cycle_context_rescued',0)+1
                records=list(getattr(self,'cycle_context_matches',[]))
                records.append({'frame':self.detail_frames,'proposal_score':float(proposal[4]),'local_score':float(matched[4]),'iou':box_iou(matched,proposal,h,w)})
                self.cycle_context_matches=records[-32:]
        from rider_guard import ParkedCycleGuard
        if getattr(self,'cycle_guard',None) is None:self.cycle_guard=ParkedCycleGuard()
        cycle_boxes=self.cycle_guard.filter(strong_person,cycle_boxes,getattr(self,'reference_transform',None),rgb=rgb,excluded=mask)
        vehicle_mask,accepted=rider_vehicle_mask(strong_person,cycle_boxes)
        mask|=vehicle_mask;self.rider_vehicles=getattr(self,'rider_vehicles',0)+accepted
        for box in confirmed_rider_boxes(strong_person,cycle_boxes):
            x0,y0,x1,y1=rider_refinement_crop(box,h,w)
            local=self.probability(rgb[y0:y1,x0:x1])
            radius=max(2,min(12,round(box[3]*.02)))
            refined=cv2.dilate((local>.2).astype(np.uint8),np.ones((2*radius+1,2*radius+1),np.uint8)).astype(bool)
            mask[y0:y1,x0:x1]|=refined
            self.rider_refinements=getattr(self,'rider_refinements',0)+1
        self.detail_frames+=1;self.detail_boxes+=len(boxes);self.detail_limited+=limited
        if getattr(self,'enable_shadow_support',False):
            from attached_shadows import person_foot_support
            self.last_shadow_support=person_foot_support(strong_person,mask,boxes+tiny_confirmed)
        return mask

    def recipe(self):
        return {'name':'DeepLabV3 MobileNetV3 Large','weights':'COCO_WITH_VOC_LABELS_V1',
                'sha256':MODEL_SHA256,'person_probability_threshold':.2,'margin_fraction_long_side':.008,
                'input':'aspect-preserving letterbox 704x520, ImageNet normalization',
                'execution':'isolated local OpenCV CPU, one worker thread','trained_by_photodock':False,
                'small_people':{'enabled':self.enable_detail,'detector':'OpenCV Zoo YOLOX-S, COCO, Apache-2.0',
                    'sha256':'c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063',
                    'minimum_long_side':1200,'windows':'3x3 overlapping 42% crops',
                    'maximum_person_height_fraction_long_side':.12,'confidence':.3,
                    'refinement':'local context DeepLab; confirmed <=160px bodies or strongly confirmed <=240px bodies include compact detector box; 2-12px margin',
                    'confirmed_small_component_margin':'3% body height, 2-12px; avoids discarding exposed background',
                    'local_context_recheck':{'maximum_person_calls_per_frame':8,'person_height_limit_pixels':100,'weak_original_body_coverage_below':.85,'minimum_context_side':320,'person_attempts':getattr(self,'person_context_attempts',0),'added_source_pixels':getattr(self,'person_context_added_pixels',0),'merge':'OR with original source-frame mask; never remove old exclusions','counter_scope':'attempts and added exclusion samples across source frames, not accuracy','maximum_cycle_calls_per_frame':4,'maximum_cycle_proposals':16,'weak_cycle_score_range':[.5,.6],'minimum_actual_local_cycle_score':.6,'minimum_mapped_iou':.5,'maximum_mapped_centre_shift_fraction':.12,'cycle_human_confirmation':'original strong-person geometry before recheck and on actual mapped local box','cycle_proposals':getattr(self,'cycle_context_proposals',0),'cycle_rechecks':getattr(self,'cycle_context_rechecks',0),'cycle_rescued':getattr(self,'cycle_context_rescued',0),'cycle_matches':getattr(self,'cycle_context_matches',[]),'parking_guard':'all rechecked boxes still pass the original parked-cycle guard','trained_by_photodock':False},
                    'tiny_neighborhood':{'enabled':self.enable_detail,'maximum_native_windows_per_frame':4,'native_window_side':768,'maximum_detector_boxes_per_window':64,'maximum_new_pool_boxes':48,'maximum_extra_probability_calls_per_frame':8,'maximum_wide_context_calls_per_frame_shared_with_original':8,'seed':'existing <=100px detector score>=.4 and actual local semantic body fraction>=.15','selection':'greedy confirmed-anchor density and uncovered anchors; independent appended NMS pool','merge':'OR into original source mask and strong semantics; never replace original boxes','counts':dict(getattr(self,'tiny_neighborhood_totals',{})),'counter_scope':'cumulative inference calls and added source samples, not detection/removal accuracy','limitations':'no seed means no extra windows; partial internal crops rejected; wide calls use only remaining original budget; limited per-window detection and probability budgets can miss dense crowds','trained_by_photodock':False},
                    'rider_vehicles':{'classes':['bicycle','motorcycle'],'minimum_detector_confidence':.6,'strong_person_threshold':.6,'human_confirmation':'connected upper-centre component >=2.5% vehicle area, >=8% width and >=15% height','maximum_frame_area_fraction':.35,'maximum_candidates':16,'accepted':getattr(self,'rider_vehicles',0),'local_rider_refinements':getattr(self,'rider_refinements',0),'parked_guard':self.cycle_guard.recipe() if getattr(self,'cycle_guard',None) else None,'limitation':'spatial agreement can confuse a bystander with a rider; unrecognised vehicles and shadows remain'},
                    'maximum_refinements_per_frame':48,'frames':self.detail_frames,
                    'refined_boxes':self.detail_boxes,'boxes_over_limit':self.detail_limited}}
