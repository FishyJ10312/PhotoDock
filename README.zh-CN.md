# PhotoDock

PhotoDock 是一个本地优先的摄影工作台，运行在 Apple Silicon 的 macOS 上。它能通过局域网无线接收相机照片、导入存储卡、校验并归档原片、在 NAS 上保留第二份副本、浏览和打星（同步写入 Lightroom Classic XMP），还能把多张照片合成为计算长曝光等效果。

所有处理都在你自己的 Mac 上完成。PhotoDock 默认不上传照片，也不拿照片做训练。随附的 Margin 装帧工具有可选的 AI 配框，默认关闭；只有你开启后，才会把要装帧照片的缩略图发给你选的模型。

[English](README.md)

> **状态：尚未正式发布。** 目前没有签名和公证过的安装包，只能从源码运行。如果照片还没有备份，请先看下面的「功能现状」。

## 功能

- **无线收片**：内置 FTP 接收，支持 JPEG、RAW 和视频，断线后自动续传并去重。
- **拷卡**：只读快速拷卡，选片范围固定，可暂停和续传，能识别重新插入的卡，逐个文件做完整 SHA-256 校验。RAW 原有的 XMP 一起拷入。
- **归档和备份**：原片按日期和类型放进你选的目录，可选在已挂载的 NAS 上再存一份。原片被挪动后可以按大小和校验值重新关联。
- **选片**：图库网格、100% 放大、快捷键翻片、双图对比、星级、旗标和色标。星级写入 Lightroom Classic 的 XMP，不改 RAW，也不动已有调色。
- **拍摄批次核对报告**：按拍摄批次导出 CSV，列出哪些已归档、哪些已有校验过的第二份、哪些还要处理。
- **计算暗房**：手持或三脚架连拍合成长曝光（自动对齐、曝光和白平衡匹配、原尺寸 16 位 TIFF 输出），画笔和矩形选区，合照救片（用 Apple Vision 找出闭眼，逐人换上睁眼的脸）。输入支持 JPEG、PNG、TIFF、HEIF 和 Sony ARW。
- **装帧（Margin，合并中）**：给照片加边框、胶片框和中文水印后批量另存，原图不动。Margin 已带着完整提交记录并入 `margin/` 目录，目前仍作为独立应用构建（Apple Silicon 和 Intel Mac、Windows），之后会做成 Photo Quay 里的装帧页。

## 功能现状

| 功能 | 现状 |
|---|---|
| FTP 收片、拷卡、归档、打星、XMP | 可用。用 Sony A7M5 和生成的测试卡验证过。真实 NAS（SMB）和实卡完整对账还没做。 |
| 长曝光（流水、云、夜景） | 限定范围试用。用公开 RAW 连拍验证过。 |
| 合照闭眼救片 | 限定范围试用。用公开合影视频抽帧验证过，还没有用真实连拍验证。 |
| 自动清除路人和阴影 | **实验功能，不能用。** 项目自己的 53 个目标测试 0/53 通过。 |
| Sony 相机 SDK 扫卡 | 需要自己向 Sony 申请 SDK。尚未在真机上验证。 |
| 佳能、尼康 FTP | 只有连接指引和模拟测试。 |

## 运行环境

- Apple Silicon Mac，macOS 14 或更高
- Python 3.12
- Xcode 命令行工具（用于编译原生文件夹选择器和 Vision 组件）

## 从源码运行

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-raw.txt
sh native/build-folder-picker.sh

# 试用时请用一个临时数据目录
pd_data=$(mktemp -d)
.venv/bin/python app.py --data "$pd_data" --port 0
```

打开程序打印出来的 `http://127.0.0.1:…` 地址。测试时不要指向你真正的照片库。

## 没有包含的模型和 SDK

仓库里没有模型权重，也没有相机厂商 SDK。

- **人像分割（torchvision DeepLabV3 MobileNetV3）**：实验性的路人清除会用到。请用 `qa/export_person_model_v0423.py` 自己转换官方权重，详见 [models/README.md](models/README.md)。这份权重能否再分发还没有确认，所以 PhotoDock 不附带它。
- **小人物检测（OpenCV Zoo YOLOX-S，Apache-2.0）**：可选。按 [models/yolox-provenance.json](models/yolox-provenance.json) 里固定的版本下载。
- **Sony Camera Remote SDK**：请按 Sony 的条款自行获取，再用 `sdk/build_helper.py --sdk-zip …` 编译只读组件。

## 安全

见 [SECURITY.md](SECURITY.md)。FTP 接收用的是明文 FTP，只在你信任的网络里使用。

## 许可证

PhotoDock 自有代码（包括 `margin/` 下 Margin 的自有代码）采用 [Apache License 2.0](LICENSE)。第三方组件保留各自的许可证，见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
