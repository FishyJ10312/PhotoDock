# macOS 签名、公证执行单（待执行）

2026-11-02：最近本机只读核查仍没有可用代码签名身份。现有候选仅做本地 ad-hoc 签名；本文件没有执行签名、上传、公证、安装或启用登录项。

准备条件：已核查发行范围与第三方材料，用户提供有效 **Developer ID Application** 身份，完成必要硬件验证，并确认实际待上传的最终包。凭据只经系统钥匙串配置，不写进仓库、脚本、日志或聊天。

## 固定输入并签名

用户先按 [签名准备清单](USER_SIGNING_SETUP.md) 准备会员、证书私钥、Team ID和本机公证配置，勿向聊天发送密码或私钥。

1. 记录将要签名的 build468 DMG、解包 app 全文件 SHA、依赖 profile、版本与构建号。对新副本操作，保留本机测试包及原校验记录。
2. 用最终独立扫描的 Mach-O 清单逐个列出实际内层二进制。按由内向外顺序签名原生库、Python 可执行文件、Swift 宿主，最后签外层 `PhotoDock.app`。使用明确的 Developer ID、secure timestamp；宿主与命令行可执行目标启用 Hardened Runtime。不要用 `--deep` 代替明确的签名依赖顺序。
3. 在实际签名副本上检查 `codesign --verify --deep --strict --verbose=2` 与 `codesign -dvv` 的身份、team、timestamp、flags。`--deep` 在这里仅用于验证。
4. 实际测试 Python/rawpy/OpenCV/ONNX 的动态库加载、后台生命周期、画笔追踪、导入与 FTP；不得把 ad-hoc 结果套给 Hardened Runtime。出现库验证问题时查日志并给出最小修复，不默认添加禁用库验证、可执行内存等宽泛 entitlement。

## 公证及装订

以下是有证书和发布授权后的操作模板，不是已经执行的记录。`<profile>` 是预先配置的钥匙串 profile 名称；`<DMG>` 是本次最终封装且已签名的镜像。

```sh
xcrun notarytool submit '<DMG>' --keychain-profile '<profile>' --wait
xcrun notarytool log '<submission-id>' --keychain-profile '<profile>' notary-log.json
xcrun stapler staple '<DMG>'
xcrun stapler validate '<DMG>'
```

保存 submission ID、完整状态和日志，只有 `Accepted` 才进入装订。上传超时或未知时先查同一个 ID 的状态，不能把超时当成失败后盲目重复上传。若还单独分发 app，须验证该 app 的票据与装订，而非只验证外层 DMG。

## 最终验收

- 对装订后的最终镜像重新计算 SHA，挂载并核对版本、构建号、基础版身份；独立扫描复查没有混入 SDK 或未批准组件。
- 签名会改变 Mach-O、CodeResources 和镜像内容，必须产生新的完整扫描和发行材料。对比并解释所有变化；后台源码、UI、模型、设置默认值应与批准候选一致。
- 在另一台符合最低版本的 Mac 上，通过正常下载路径保留 quarantine，验证 Gatekeeper、首次启动、脱离开发目录运行、登录启动及离线装订效果。无需且不建议关闭系统安全设置。
- 验收通过后再生成最终 SHA、安装说明、功能边界与发布记录。软件测试、公证成功、真实相机/NAS 验证是不同证据。

官方依据（2026-10-30 读取）：
- https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution
- https://developer.apple.com/documentation/security/customizing-the-notarization-workflow
