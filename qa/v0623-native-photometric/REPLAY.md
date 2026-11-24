# QA0623复核

根目录 `PROJECT_ROOT`。Python为 `packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3`，命令设置 `PYTHONDONTWRITEBYTECODE=1`。

首次输出单次写入，不要覆盖。复跑应使用新的QA目录并保留原只读公共输入与源SHA；不能调用私人图库当实验图片。

1. `protocol-before-measurements.json` → `prepare_queries.py` → `query-plan-frozen.json`。查询不看GT，保留全部814个补全像素和原保护框中的全部RF候选，阴影固定每帧1024点。
2. `native_visible_patch_quantized_first.py` / `test_native_patch_controls_first.py` / `native-controls-first.log` 是首次失败。`native_visible_patch.py` 使用精确双线性观察；`test_native_patch_resolved.py` 在相同解析明暗／位移控制上比较旧新，并保留原高频失败，不改收敛门。
3. `freeze_camera_poses.py` 先对相同最近六帧独立冻结双向相机矩阵与曝光观察；任何全局失败保留，不使用身份回退。`camera-poses/frozen-poses.json` 绑定原生helper。
4. `run_native_points.py body` / `shadow` / `protection` 分别产生全部查询与每来源原因。记录位置、逆回环、中心独立残差和线性梯度，不能只留过门点。来源阴影预测只作排除，不把低分当无影GT。
5. 三组全部冻结后，`fuse_verified_conflicts.py` 只否决有实测静态背景冲突的原候选；未知阴影保留为未确认，不能全删以使负例归零。随后 `evaluate_native_results.py` 才读GT，应退出 **2**。
6. `post-evaluation-cause-audit.json` 是评分后诊断，五个坐标和来源标签没进测量。阴影GT查在候选坐标上，不能冒称独立对应真值。`projective-footprint-model-first.json` 是已知形变控制，非新的实拍成绩。
7. `render_comparisons.py` 保持全部四个原窗口100%，另给第四窗400%最近邻检查。首次绘图前后同时标绿的错误图原样保留，修正不改遮罩或指标。

`STOP.md` 是本轮结论，后续不继续扩大此局部平移分支。`preservation-before.json`、`preservation-after.json`记录157原片、38历史失联、用户状态与118运行文件；`frozen-files.json`绑定全部源、控制、首失败、实拍和停止记录。没有服务升级或最终RGB清除输出。
