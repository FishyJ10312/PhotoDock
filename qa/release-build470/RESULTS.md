# PhotoDock 0.4.62 build470 收片验收

2026-11-18。该候选用于接续 A7M5、读卡器与 NAS 验收。本机可用设备为两块 T7，签名身份查询返回 0 个有效身份。实机、第二台 Mac 与签名公证仍待安排。

## 导入进度

从 build469 的实际挂载包导入同一套生成文件时，已有 **63 份归档**，任务仍显示 **完成 0/1,000**。归档台账的完成数原本在整批复制结束后更新。build470 在文件交接处定期核对已提交的收件记录，验证归档内容后才更新文件数和字节数。最后仍执行整批核对。独立测试让第二张停在复制阶段，旧版显示 0/2，新版显示 1/2。[挂载包复现](../release-build469/hardware-rehearsal/progress-before.json) · [精确回归的失败记录](../release-build469/hardware-rehearsal/progress-test-before.log) · [89 项相关测试](../release-build469/hardware-rehearsal/progress-regression.log)

全量源码回归 939 项通过，435.743 秒。[全量回归日志](full-regression.log)

## 只读挂载卷演练

实际运行 DMG 内的后台和导入工作进程，来源是含生成照片和短片的本机 APFS 镜像。

| 检查 | 观察结果 |
|---|---|
| 当天筛选与手选 | 1,012 个媒体文件中，旧日期和未知日期各一份不参与当天选片。1,010 个可选项中手选 1,000 个，刻意留下 10 个当天文件。 |
| 批次中进度 | 复制仍在进行时已报告 26 个校验完成，归档目录记录为 27 个。随后暂停并等待后台释放来源。 |
| 卸载及来源身份 | 卸载后继续请求回到暂停。同一路径挂载名称相同但卷 UUID 不同的镜像，任务拒绝它。重挂原镜像后继续原选片。 |
| 最终核账 | 1,000 份归档的大小与 SHA‑256 逐份匹配。0 漏传、0 重复、0 额外文件、0 暂存片段。日期及 Photos/Videos 分类正确，源卷的全部文件与测试前校验值一致。 |
| 资源基线 | 总计 72,203,374 字节。扫描 0.561 秒，含暂停和重挂的整轮 325.22 秒。每 0.5 秒采样后台和子进程 RSS 总和，最高 153.31 MiB。该数值是生成小文件、本机镜像和并行软件回归条件下的观测值。 |

[结果与日志](card-run.log) · [演练脚本](../release-build469/hardware-rehearsal/rehearse_card.py)

## 本机 FTP 中断与补发

挂载包里的 FTP 接收器绑定本机回环地址。RAW 测试文件传到一半时显式重置数据连接，服务返回 426，归档数与收件记录均为 0。重新连接补发 JPEG、RAW 夹具和视频，三份各自的大小与 SHA‑256 匹配。再发同一份 RAW 计作一条重复收件，归档仍为三份。成功补发后，已确认归属的残片被清除，另放的一份无关临时夹具完整。RAW 使用生成的 TIFF 容器验证收件与归档。[回环结果](ftp-mixed.json)

## 真机准备和交付

只读对账脚本已验证归档改名、同内容来源去重、同大小字节损坏、漏传、多传、重复副本和错误分类。请按实机清单准备小批混合样本，再测真卡拔插和绿联 SMB。[对账工具](../../packaging/verify_capture_batch.py) · [对账夹具](../release-build469/hardware-rehearsal/batch-audit-check.json) · [实机清单](../../packaging/BETA_ACCEPTANCE.md)

[build470 本机候选 DMG](../../dist/PhotoDock-0.4.62-build470-base-macOS-arm64.dmg) · [配套发行材料](../../dist/PhotoDock-0.4.62-build470-release-materials.zip) · [版本和载荷差异](package-delta.json)。相对 build469，应用内唯一变化的后端源文件为导入服务。DMG、包内组件和配套材料均已重新核对。
