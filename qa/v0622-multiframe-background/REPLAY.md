# QA0622 复核

根目录 `PROJECT_ROOT`。研究 Python 为 `packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3`；每次设置 `PYTHONDONTWRITEBYTECODE=1`。

输出全部要求不存在；直接重跑会停止，不能覆盖首轮。复跑应复制本轮脚本到新的 QA 目录，保持旧公共输入的只读引用与 SHA，不复制私人照片作实验。

1. `protocol-before-candidate.json`、`initial-red.json`、`staged-rules-before-predictions.json`：固定四个细边退步帧、三个已知阴影正例、六个固定停车／流水负例以及最近六个不同原帧。
2. `test_multiframe_evidence.py`：10 项初始控制；`run_fixed_cases.py` 对应首次映射格式错误，仅保留故障证据，不能评分为成功。
3. `test_pair_observation.py`：真实完整观察函数复现旧错误并通过新格式；`run_fixed_cases_mapfix.py` 生成 `predictions-mapfix/`；全部冻结后才执行 `evaluate_fixed_cases.py mapfix`，应退出 2。
4. `mixed-cohort-first-red.json`、`test_mixed_cohort.py`、`mixed-cohort-before-inference.json`：保留重复暗观测错误否决三明亮观测的反例；`run_fixed_cases_mixed_cohort.py` 输出至独立目录，目标、源帧和门槛不变；`evaluate_fixed_cases.py mixed-cohort` 应退出 2。
5. `completion_conflict.py`、`refuse_completion.py` 仅重用已冻结的相机／运动证据和原生提案，不看后续 GT、不重复 RGB 计算。`test_completion_conflict.py` 记录原选区、静态冲突与显式保护；`completion-conflict-first-evaluation.json` 是冻结四张预测后才读标签的真实评分。
6. `shadow-rejection-diagnostic.json` 是评分后诊断，标签没有进入推理。旧 `clear_views` 数的是同色组，不能当已经认证无阴影；本轮没有最终清除 RGB。
7. `preservation-after.log` 的严格失败和 `preservation-after-diagnostic.json` 原样保留；`availability-transition-verification.json` 解释 T7 43→157 可读变化及不变的资产／设置／草稿／内容校验。禁止为了通过保留检查修改路径、设置或原片。

首轮背景代码以 `background_evidence_pre_mixed_cohort_fix.py` 留存，当前 `background_evidence.py` 是混合曝光修复版。首轮错误 observer / driver 和修正版本均分名保留，不能拿新代码冒充首次代码。冻结清单覆盖版本与结果，运行产品没有修改。
