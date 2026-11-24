# QA0625复核与重放

默认读取冻结结果，不重复相同模型调用。实际算法输出在 `dense-first/`，完整有效汇总在 `real-corrected-evaluation/canonical-result.json`。`result.json` 保留最初全量评分，其六对整体误差／足迹不变，角色归属经 `canonical_role_audit.py` 恢复为原预定查询ID，见 `role-membership-correction.json`。`real-first-evaluation/` 是因A保留区路径错误中止的部分运行，不能作为新实拍结论；首失败源码／日志及窄矩阵浮点问题均保留。

## 复核顺序

1. 核验 `frozen-files.json`、QA0624的61项冻结、`fixed-plan-before-inference.json` 和全部原帧／模型SHA。
2. 核验12个预测的SHA，确认它们先冻结再评分，未读取独立测量或遮罩做推理。
3. 查看六对所有观测、最大误差、全部277低回环冲突及未匹配／未测得ID，不能只比较均值。传统观测不是物理真值。
4. 查看完整A/B请求域的前景、保留、阴影建议足迹与三候选数；实际干净背景授权仍0。
5. 对照 `comparisons-corrected/` 的五个原固定窗口和全部六对图表；初版图形保留，不将几何诊断叫清除成片。

若新方法／修复确实需要复跑，另建同级QA目录，保留所有第一次结果与新时间／代码／输入指纹，不覆盖本轮。推理使用现有 `qa/sam2-runtime-v0448/.venv/bin/python`，torch2.5.1／torchvision0.20.1；准备／评测使用 `packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3` 的NumPy／Pillow／OpenCV环境。所有调用设置 `PYTHONDONTWRITEBYTECODE=1`，不用原片做算法输入。

准备、固定独立挑战、推理、评测和绘图是顺序依赖，不能平行读取未冻结预测。初次推理12方向184.58s含落盘、不含加载；所有像素原生采样，4K和1080分别报告，不把资源数当应用内存改善。

`test_native_evidence.py`五个控制在第一次已通过；投影修改只涉及 `project`，实际5196点 `test_large_native_projection.py` 留有红／绿记录。旧版及修复后helper的SHA、评测脚本SHA见 `measurement-harness-correction.json`；不屏蔽真正浮点错误。不要反复跑相同绿色测试计数。

`preserve.py`仅本地完整SHA／状态核验，拒绝覆盖既有记录；不是硬件验收。当前服务没有更新，后续合入前仍需实时检查传输、合成、扫描、导入及原片／设置／草稿指纹。
