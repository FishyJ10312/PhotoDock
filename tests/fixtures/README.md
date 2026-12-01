# Generated video fixture

`generated-four-frames.mp4` is a 1,199-byte, 96x64, four-frame MPEG-4 video
created by this project from solid gray arrays (30, 60, 90, 120) at 4 fps.
There are no photographs, people, recordings, audio or external source assets.
SHA-256: `e7658786c8f9e78f86929a36fb987f85a339a90d9e0341fdcc9f3b6019d53979`.

The metadata test copies it into a temporary directory, appends an explicit
creation-date key and still decodes all four frames before checking metadata.
This keeps the real-container test independent of an optional video encoder.
The product imports original video bytes; it does not transcode them.

Creation recipe (QA0563, legacy test runtime only):

```python
writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'mp4v'), 4, (96, 64))
for value in (30, 60, 90, 120):
    writer.write(np.full((64, 96, 3), value, dtype=np.uint8))
writer.release()
```
