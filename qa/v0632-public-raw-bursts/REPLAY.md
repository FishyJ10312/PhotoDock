# QA0632 · 公开 RAW 连拍复现步骤

验收结论见 [packaging/ACCEPTANCE-HDRplus-public.md](../../packaging/ACCEPTANCE-HDRplus-public.md)。素材不入库；每个来源单独放在一个新的空临时目录，脚本放在仓库里，通过参数传路径。

## 1. 下载（只读）

- Google HDR+ 精选子集（CC BY-SA 4.0）：`https://storage.googleapis.com/hdrplusdata/20171106_subset/bursts/<连拍>/payload_N000.dng` 起逐张下载，或 `gsutil -m cp -r gs://hdrplusdata/20171106_subset/bursts/<连拍> .`。本轮用了 8 组：0047_20160609_110125_873、0047_20160609_133132_746、33TJ_20150612_201525_012、33TJ_20150723_184246_613、5066_20151225_152852_273、5066_20160413_171343_904、6G7M_20150328_170747_463、JN34_20150328_181324_374。
- Siril 星空教程素材：文章里的 `https://pixls.us/files/Siril_Tutorial-20190416T142820Z-001.zip` 已 404；改用作者在 discuss.pixls.us 帖子 10996 一楼给出的 Google Drive 文件夹，只取 Lights/ 的 10 张 RAF（FUJIFILM X-T2）和 License.txt。
- 记录每个文件的 SHA-256。目录结构为 `SRC/<连拍名>/<RAW 文件>`。

## 2. 运行

```sh
python -I qa/v0632-public-raw-bursts/convert_raw.py SRC TIF        # PhotoDock 不收 DNG/CR2/NEF 等，先固定参数显影为 16 位 TIFF
python -I qa/v0632-public-raw-bursts/run_composer.py TIF run.json  # 真实 Composer，独立临时资料库，前后核对 SHA-256
# 三脚架素材（星空）加 --align=off 或 --align=both
python -I qa/v0632-public-raw-bursts/measure.py TIF run.json OUT   # 降噪倍数、细节保留、100% 裁切
```

- `run_composer.py` 每组跑：连续拖影 + 16 位 TIFF + 曝光匹配；连续拖影 + 16 位 TIFF；连续拖影 + JPEG；≥5 张时清除偶发物体；人像模型存在时再加“识别人像并清除”。ARW 可不经转换直接放进 `TIF/<连拍名>/`。
- 指标没有真值：噪声在主图静止平坦区测，细节在静止纹理区测带通能量比。它衡量合成质量，不衡量清除路人是否干净。
