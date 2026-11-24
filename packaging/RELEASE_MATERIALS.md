# 发行材料的范围与重建依据

2026-11-02。此目录和 ZIP 是本机准备材料，尚未批准对外分发，不是完整法律审查结论。

## 已包含

- `app-files-sha256.json` 绑定独立扫描通过的实际基础应用，拒绝扫描后被替换的文件或符号链接。
- `component-inventory.json` 列出实际Python包及全部63个原生组件的文件、依赖和对应通知，不执行包内代码。
- `notices/` 保留实际包中原始许可证、COPYRIGHT、COPYING、NOTICE 文件及原目录；`notices.json` 记录逐文件校验值。包括运行时自带 pip 的原始声明，没有只统计直接 Python 依赖。
- `sources/` 包含固定版本 LibRaw、LibRaw-cmake、IJG JPEG、JasPer、Little CMS 和官方 OpenCV Python 源码归档。来源 URL、版本/commit 和 SHA 见 `rebuild/packaging/release-sources.json`。
- `rebuild/packaging/vendor-notices/` 绑定 rawpy 轮子中四个原生库的输入 SHA。打包过程对 JPEG 修改 RPATH 后的实际库 SHA 另记于 `app-build-manifest.json`，不能把签名/重定位后的文件误判为未经改动的上游文件。
- `rebuild/packaging/opencv-build.json`、`build_opencv.py` 保留两处源码变动与 CMake 配置；没有改动 OpenCV 图像算法。

## rawpy / LibRaw 依据

rawpy v0.25.1 固定 commit `4ed3417f5ab63627038ebbb2616ba46b3ec7e130` 的 macOS 构建脚本：
https://github.com/letmaik/rawpy/blob/4ed3417f5ab63627038ebbb2616ba46b3ec7e130/.github/scripts/build-macos.sh

该版本 gitlink 固定 LibRaw `9646d776c7c61976080a8f2be67928df0750493e`（0.21.4）及 LibRaw-cmake `6e26c9e73677dc04f9eb236a97c6a4dc225ba7e8`。对应源码和原始 LICENSE 在归档内；原轮子的 rawpy MIT 和 LibRaw LGPL 2.1 文本仍随应用保留。本次补回 LibRaw COPYRIGHT 和三个独立库的原文声明，不声称已完成 LibRaw 内部所有来源条款的逐项审查。

JPEG 9d、JasPer 4.2.5、Little CMS 2.11 源码归档 SHA 与该上游脚本一致。实际库版本查询对上；Little CMS 2.11 的 `include/lcms2.h` 仍定义 `LCMS_VERSION 2100`，因此不能仅凭运行库返回 2100 将其标成另一版本。原轮子的 GPL2/GPL3 demosaic 可选包均未启用。

rawpy 全源码归档包含测试照片，本材料只提供完整归档的固定 URL/SHA，不将这些照片自动纳入发行。可从上面的固定脚本检查原始构建顺序；这些第三方预编译轮子没有在本轮重新编译。上游脚本另引用 multibuild 等工具，不能宣称本材料已证明其逐字节可重建，或已满足所有对应源码义务。

## OpenCV 重建

在单独工作目录中按原目录布局放置 `rebuild/packaging/`。使用单独 Python 3.12 构建解释器；构建工具轮子按 `opencv-build.json` 的精确文件名和 SHA 获取到缓存目录，版本不匹配会被拒绝。未把构建工具轮子重复放入此材料包。

先运行 `python3 packaging/build_opencv.py --help`，指定 `--python` 为独立构建解释器、`--archive` 为本包 OpenCV 源码归档、`--tools` 为已核验工具轮子目录、`--work` 和 `--output` 为新目录。构建器离线校验所有输入，应用本地版本后缀和诊断路径脱敏两处修改，关闭 FFmpeg/GStreamer 及外部 AVIF 自动发现，保留 AVFoundation。

库和权重的通知只说明当前文件与来源，不自动授权 PhotoDock 整包采用同一个许可证。

## 尚未完成

1. 本轮补齐CPython附属库与LibRaw X3F/DCB通知并绑定实际输入；按 DISTRIBUTION_REVIEW.md 在最终签名版本复查对应源码和库替换要求。
2. YOLOX已找到明确覆盖模型文件的目录许可；DeepLab独立权重再分发条件仍未确认。材料不包含权重，完整功能候选仍包含两者，仍有发布阻塞。
3. PhotoDock 自身项目许可证及公开仓库范围；内部 QA 与用户库不得进入公开包。
4. Developer ID、Hardened Runtime 下的实际功能检查、公证与装订；步骤见 `SIGNING.md`，尚未执行。
5. 另一台 Mac、登录重启、真实相机大批量、实卡及 NAS 验收。

这些项目未完成前，材料 ZIP 和临时签名 DMG 均只作为可审查的本机候选。

本轮新增发行物中的 `Notices/distribution/`：16份Python/附属库许可、4份LibRaw与内嵌代码许可、2份模型说明和1份索引；连同其manifest进入材料包。材料另含用户签名准备、实际依赖审查与版本说明。旧包不改写，新候选build467仅补充声明和打包校验，代码/权重行为保持。
