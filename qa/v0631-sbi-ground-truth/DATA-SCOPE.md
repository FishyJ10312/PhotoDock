# QA0631 数据范围

## 来源

- SBI 数据集（Scene Background Initialization），页面 https://sbmi2015.na.icar.cnr.it/SBIdataset.html ，维护方是 L. Maddalena 和 A. Petrosino（ICAR-CNR）。
- 使用条款：网页要求"如果使用 SBI 数据集，请引用 [1] [2]"（作者的 SBI/SBMI2015 论文）。网页上没有写明开放许可，各序列的版权仍归原数据集所有（PBI、CAVIAR、Candela、RPI ISL、IBM PeopleVision、MPI Informatik）。因此只能用于**本机研究和方法检查**，不能再分发，也不能用来训练要发布的模型。
- 下载时间 2026-11-29，用户本人在对话中确认可以下载。共 11 个压缩包 499,052,428 B，各自的 SHA-256 见 `results/SBI_ZIPS_SHA256.txt`：GT.zip、Toscana、HallAndMonitor、CAVIAR1、CAVIAR2、PeopleAndFoliage、HumanBody2、IBMtest2、Candela_m1.10、Board、CaVignal。
- 存放在 `/tmp/claude-501/sbi/`，是临时目录，可以删除。原始帧和压缩包没有放进本目录，也没有提交到任何仓库。本目录只保存派生出来的分数、对比图和脚本。

## 数据特点（限制）

| 序列 | 尺寸 | 使用的帧数 | 本轮取样 | 内容 |
|---|---|---|---|---|
| Toscana | 800×600（原片 2272×1704 缩小） | 6 | 6 | 街巷行人，几张照片拍摄时间间隔较大 |
| HallAndMonitor | 352×240 | 296 | 15 | 走廊行人 |
| CAVIAR1 | 384×256 | 610 | 15 | 走廊慢走，有轻微阴影 |
| CAVIAR2 | 384×256 | 460 | 15 | 商店门口进出 |
| PeopleAndFoliage | 320×240 | 341 | 15 | 停着的车，被行人和大片摇动的树叶遮挡 |
| HumanBody2 | 320×240 | 740 | 15 | 室内快速走动 |
| IBMtest2 | 320×240 | 90 | 15 | 室内走廊 |
| Candela_m1.10 | 352×288 | 350 | 15 | 有人进出房间，留下一个包，包大部分时间都在 |
| Board | 200×164 | 228 | 15 | 人在白板前走动 |
| CaVignal | 200×136 | 258 | 15 | 人大部分时间站着，之后才走开 |

- 都是低分辨率的视频帧，有压缩痕迹，大多是监控机位，没有相机 RAW，也没有色彩管理。
- 真值是作者从序列中人工选出的一张空场帧，不在"使用的帧"之内，带有自己的噪声、光照和压缩痕迹，不是理想的无噪背景。
- 本轮在 used frames 范围内均匀取样，第 1 张作主图，没有挑选，也没有排除任何帧。

## 和 B7 / 53 目标的关系

这批数据和固定的骑行者、婴儿车 A/B 两组实拍是独立的，不参与 B7 的任何调参。本轮之后，SBI 也已经"看过了"，以后如果用它调参，就不能再称为盲测。
