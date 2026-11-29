# QA0631 复跑

前提：macOS；photodock-v1 的打包运行时 `packaging/cache/runtime-ready/bin/python3.12`（3.12.14 / numpy 2.2.6 / OpenCV 5.0.0）；PhotoDock 源码在 `a14adfd`（或任何长曝光 clean 路径没变的版本）；人像模型留在 photodock-v1/models，不要复制。

```sh
R=<photodock-v1>/packaging/cache/runtime-ready/bin/python3.12
SBI=/tmp/claude-501/sbi            # zips/ 放 11 个压缩包，seq/<Name>/ 和 seq/GT/ 是解压结果
B=https://sbmi2015.na.icar.cnr.it/MODLab/BckgInit
# 1. 下载（需用户同意）；解压前先用 zipinfo 检查，没有绝对路径和 ..
for f in GT/GT.zip Sequences/{Toscana,HallAndMonitor,CAVIAR1,CAVIAR2,PeopleAndFoliage,HumanBody2,IBMtest2,Candela_m1.10,Board,CaVignal}.zip; do curl -fL -o $SBI/zips/$(basename $f) $B/$f; done
shasum -a 256 -c results/SBI_ZIPS_SHA256.txt   # 在 zips/ 里执行
for z in $SBI/zips/*.zip; do n=$(basename $z .zip); mkdir -p $SBI/seq/$n; unzip -q -n $z -d $SBI/seq/$n; done
# 2. 真实 Composer（独立临时库；人像模型只在本进程内改 MODEL_PATH）
PYTHONDONTWRITEBYTECODE=1 $R -I sbi_run.py <PhotoDock 源码> $SBI <photodock-v1>/models $SBI/out
# 3. 打分和对比图
$R -I score_sbi.py $SBI $SBI/out/runs.json results
```

- 取样规则写死在 `sbi_run.py` 里：在 used frames 中均匀取 15 帧，不足 15 帧就全取；第 1 张作主图。align=False，format=png。
- 系统解码器和 Vision 都不需要；不开模型的分支在 Claude 沙箱里也能跑。开人像模型的分支本轮是在沙箱外跑的。
- 本轮 `results/runs.json` 记录了每个任务实际用的帧、输出路径、耗时和 fusion_report 摘要。
- 期望值以 `results/scores.json` 为准。不开人像模型时结果是确定的；开人像模型的结果取决于模型推理后端。
