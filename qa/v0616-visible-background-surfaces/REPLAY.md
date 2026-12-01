# QA0616只读复核与新目录重放

当前目录保留首次失败、v2最低实拍和v3收敛拒绝后的最终实拍，不覆盖生成文件。所有算法输入是已冻结的公开原帧；不读私人RGB。

## 当前目录可重复的软件复核

```sh
P='PROJECT_ROOT/packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3'
PYTHONDONTWRITEBYTECODE=1 "$P" -m unittest -v test_role_surfaces test_colour_boundary test_photometric_completion
```

预期9个不同软件控制通过。不是9次实拍成功。8个生成场景见 `controls-photometric-converged/result.json`；其旧方法失败在 `controls-legacy.log`。首版两个真实位移查询丢失、旧点角色读取和未收敛拒绝的代码/日志均保留。已用于算法修正，不能再称独立盲测。

## 全新重放

在现有 `qa/` 下建立全新同级目录，只复制本目录顶层 `.py`、`protocol-before-controls.json` 和 `background-roles-before-real.json`，不复制旧结果。使用上面的固定Python环境，所有调用加 `PYTHONDONTWRITEBYTECODE=1`，依次运行：

1. `probe_controls.py --method legacy`：预期退出1，光度变化控制失败。
2. `probe_controls.py --method photometric --output controls-photometric-converged`：8个生成场景通过。
3. 运行上述9个软件控制。
4. `prepare_real_roles.py`：源图内容角色/原查询与可见集合先冻结到 `roles/`，方法身份也先冻结。
5. `probe_real_minimum.py --roles roles --output real-minimum-converged`：3个预定原帧对，目标范围新支持预期0，脚本完成不等于成片成功。
6. `audit_gaps.py --minimum real-minimum-converged --output gap-audit-converged`：四类缺口、全部53原范围身份/原结果与26窗口保持。
7. `render_evidence.py`：生成控制与真实不变成片明确分开。

`verify_parent.py`强制核验QA0615的731冻结项及QA0614原A/B输入身份。方法/角色变更后必须用新的准备及输出目录，不能覆写先前结果。`tested-first-real/`绑定首次v2实拍源；当前最终采用v3收敛拒绝，旧失败不改写。

`preserve.py before/after`只用于同轮原片完整SHA、设置/11业务表/118运行文件保留；不代替算法验证，也不代表硬件通过。`finish_iteration.py`只作本轮记录收尾，不在重放目录运行或修改根README。

## 成片门保持失败

本轮未达到新的RGB/遮罩重放条件，所以未重跑不变成片，实际接缝沿用身份核验后的封存记录A29.48298/B17.23071码，仍失败≤2码。旧53范围、原阴影不确定性和四水窗都保留；不可把生成控制、上方建筑局部合格、脚本退出0或候选背景数量当作完整清除上线通过。
