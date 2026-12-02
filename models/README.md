# Local pretrained person segmentation

## Installing the model yourself

PhotoDock does not ship these weights, because their redistribution terms are
not confirmed. To use the experimental passer-by removal, convert them on your
own Mac:

```sh
python3.12 -m venv .convert-venv
.convert-venv/bin/pip install torch==2.8.0 torchvision==0.23.0 onnx numpy opencv-python-headless==5.0.0.93
curl -LO https://download.pytorch.org/models/deeplabv3_mobilenet_v3_large-fc3c493d.pth
.convert-venv/bin/python qa/export_person_model_v0423.py --weights deeplabv3_mobilenet_v3_large-fc3c493d.pth
```

The script checks the download against the official SHA-256 and writes
`models/person-deeplabv3-mobilenet-v3.onnx`, which `.gitignore` keeps out of
Git. PhotoDock refuses to load a file whose SHA-256 differs from the one pinned
below. The conversion tools are not needed to run PhotoDock.

## Details

PhotoDock uses the official torchvision **DeepLabV3 MobileNetV3 Large, COCO_WITH_VOC_LABELS_V1** weights, person class 15. [Model documentation](https://docs.pytorch.org/vision/stable/models/generated/torchvision.models.segmentation.deeplabv3_mobilenet_v3_large.html). [Official weights](https://download.pytorch.org/models/deeplabv3_mobilenet_v3_large-fc3c493d.pth).

This is inference with an existing pretrained network, not training or fine-tuning by PhotoDock. No private user images are uploaded or used for learning. The official weights use a COCO subset with Pascal VOC categories; none of the benchmark's ground-truth images or masks were used for learning.

`person-model.json` records source and output hashes, input dimensions, ONNX opset, conversion versions and numerical parity. Local offline conversion wraps the torchvision output in softmax and selects person probability. Fixed input 704×520; letterbox preserves aspect ratio. The source SHA-256 is `fc3c493d68e89cc31ef488c803d5d7dd2f3190fb570598faa49fef69be8e5e70`; converted ONNX SHA-256 is `196734c32cca8e509627c30cc8df3ded2e578a15d7654e476fbdc85f7f1e2850`, 44,093,724 bytes. Random-tensor PyTorch/OpenCV maximum probability difference: 3.139e-7. This parity check is not model accuracy.

Runtime uses existing OpenCV in a short-lived isolated worker process, one compute thread; no PyTorch installation or network download is required. Parent verifies the pinned model SHA before starting. A bounded temporary file protocol transfers only downscaled tensors/probabilities. Timeouts/native worker exits fail the composition while leaving reception running; normal/error exits close the worker and clear its temporary files. This also avoids the reproducible OpenCV 5 macOS parallel DNN Resize crash observed during HTTP export. Masks from final isolated inference were identical on all ten local development scenes.

Included `torchvision-LICENSE` is the upstream BSD-3-Clause code notice from torchvision v0.23.0. It does not grant new rights to COCO/VOC or the separate scene benchmark media. Preserve official model provenance and review all relevant data/model terms before any future public packaging; this task only installs the model locally. `qa/export_person_model_v0423.py` in the main checkout is the reproducible offline conversion script; its isolated build tools are not runtime dependencies.

Known limitations: small/distant people, objects carried by people, shadows, reflections, segmentation misses and sustained occlusion. No face recognition or generative inpainting. The model may fail outside the tested domain.

## Optional small-person detection in v0.4.25

Official [OpenCV Zoo YOLOX-S](https://github.com/opencv/opencv_zoo/tree/47534e27c9851bb1128ccc0102f1145e27f23f98/models/object_detection_yolox), COCO pretrained, Apache-2.0 directory license (`yolox-LICENSE`). Model `person-detector-yolox.onnx` is byte-for-byte the official `object_detection_yolox_2022nov.onnx`, 35,858,002 bytes, SHA-256 `c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063`. Verified against the Git LFS pointer at pinned commit; `yolox-provenance.json` preserves origin. No retraining or conversion.

Only runs when the photographer selects small-person enhancement, on images with long side >=1200. RGB 0–255 float32, 640 square letterbox filled with 114; nine overlapping 42% crops, person class only, confidence .3, NMS .45, additional targets at most 12% of image long side. Up to 48 local semantic refinements per frame; excess count recorded. Detected compact components use 2–12px body-relative margins rather than a whole-image margin. Targets <=160px high with detector confidence >=.4 and >=15% local semantic support also exclude their compact body box to cover missed limbs. This can sacrifice background averaging immediately around a person and does not solve hidden background, shadows or sculpture confusion.

The original segmentation and detection networks both execute in the existing isolated worker, never the FTP process; detector loads lazily after SHA validation. Default-off behavior uses the old segmentation path and does not require loading the extra network. Previews and full exports have different working resolutions, so small-person boundaries may differ. No COCO metric is claimed as PhotoDock removal accuracy.

## Rider-attached cycles in v0.4.27

Small-person enhancement also runs one full-image YOLOX pass for COCO bicycle (1) and motorcycle (3). A cycle box needs confidence >=.6, area <=35% of the image, and a connected strong person component (probability >.6 from whole-image or gated local refinement) in its upper centre. At most 16 cycle candidates. Confirmed compact vehicle bounds plus a 2–12px margin are excluded from fusion, including wheel holes, while other frames supply real background. No new weights, training, classes of cars, or unbounded object removal.

This is semantic and spatial agreement, not a trained rider-relationship classifier: a nearby person can be mistaken for a rider, very large cycles may be skipped, reflections/shadows or missed vehicles can remain. Default-off small-person enhancement preserves the previous path; local clear/subject protection remain available. Real validation currently covers one passing motorcycle in the reused Pexels sequence; bicycle geometry tests are synthetic, not bicycle-camera field validation.

## Reference parked-cycle guard and local rider contours in v0.4.28

Before masking each non-reference frame, Composer passes its validated background affine transform into the masker. First-frame cycle detections with confidence >=.5, the existing size cap and no confirmed rider become reference anchors. Lower-confidence reference boxes are checked for rider occupancy using the same strong-person geometry; low score alone cannot turn an occupied cycle into a parked anchor. Later rider-confirmed boxes still need >=.6 confidence; the guard blocks vehicle extension where the aligned footprint has IoU >=.55 and centre shift <=12% of anchor width/height. In v0.4.28 only compact boxes were retained, never original images. Base person masks are unaffected. A vehicle moving away is released; a first-frame occupied vehicle and later arrivals are not anchored.

After this guard, each accepted cycle receives one context-crop semantic pass with the existing DeepLab network (at most 16 additional passes). It adds person probability >.2 with a 2–12px contour margin, recovering arms outside the cycle rectangle. No new trained model, downloaded weights or class of cars. Models remain isolated from the FTP process. Existing user switches, ROIs and subject protection apply.

Four new public-video sequences (48 frames; three native 4K, one decoded 1440p) are development evidence, not photo-burst hardware validation or independent accuracy estimates. A riverside sleeve ghost disappears; passing pedestrians caused four erroneous parked-cycle extensions in the old street sequence and one remains. The remaining detection merges multiple parked footprints. Cafe and fountain entire outputs are unchanged. Small distant-person spot checks are not precision/recall; tiny targets, hidden bodies, shadows, parked-cycle reference misses and base person segmentation false positives remain. A newly ridden but not yet departed parked cycle can be protected temporarily. See qa/v0428-field/index.html and the retained failed alignment scouts.

## Merged parked footprints in v0.4.29

When the original single-anchor geometry check fails, an additional fallback requires at least two distinct reference footprints, each contributing >=8% unique candidate area, with total union coverage >=70%. Nested detections cannot count twice. It then compares source-frame RGB with the reference after the existing validated affine alignment, excluding the existing person masks and invalid warp borders. At least 256 thumbnail pixels and 30% of the candidate must be visible. Per-channel median exposure drift must be <=12/255; corrected maximum-channel error p90 <=16/255, and <=1% of visible pixels may exceed24/255. These are conservative engineering thresholds, not learned or calibrated accuracy probabilities.

A reference RGB thumbnail and person-exclusion map (long side <=1280) are retained only in memory when at least two anchors exist; they are released with the per-job masker. No image is persisted, uploaded or used for learning. Current thumbnail/warp work is lazy and shared by all fallback candidates in a frame. The original single-anchor decision and base person masks are unchanged.

On the same previous four public-video development sequences, the last merged parked-cycle false extension is now rejected; riverside, cafe and fountain whole outputs are unchanged. This does not establish general zero false positives. Low-contrast changes, fully masked overlap, missing references and the original geometric-guard limitations remain. A moving cyclist directly overlapping parked bicycles still needs independent real validation; generated new-wheel/colour controls are not a substitute.
