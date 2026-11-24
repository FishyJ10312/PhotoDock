# 你需要准备什么：PhotoDock 的 macOS 签名与公证

2026-11-02核对Apple官方要求。目标是通过DMG在Mac App Store之外分发；不要求先上架App Store。当前本机没有有效代码签名身份，候选只做了本地临时签名。工具已可用：`notarytool`帮助命令正常，不必为了这一步先重装开发环境。

## 1. 有效的Apple Developer Program会员

用开启双重认证的Apple Account加入个人或组织计划。个人项目可以按个人身份申请；组织申请另有法人实体、D-U-N-S等要求。标准会费为每年99美元，实际按地区当地货币显示。注册、身份核验、付款及Apple协议由你本人完成。

[会员要求与费用](https://developer.apple.com/programs/enroll/)

## 2. 这台Mac上可用的Developer ID Application证书和对应私钥

在开发者账号的Certificates, Identifiers & Profiles中新建Developer ID Application。创建这类证书通常需要Account Holder角色。按照Apple指引在这台Mac的钥匙串访问中生成CSR，再上传CSR、下载`.cer`并导入。

关键是钥匙串“我的证书”里能展开看到对应私钥。只有`.cer`文件而没有配套私钥，仍不能签名。如果证书是在另一台Mac创建的，应由你通过安全方式迁移含私钥的身份；不要把`.p12`、私钥或导入密码发到聊天或放入项目。

本次是拖入Applications的app/DMG，准备 **Developer ID Application** 即可；不是App Store的Apple Distribution证书。只有未来改成`.pkg`安装器时才另需Developer ID Installer。不要撤销现有证书来试错。

[官方创建步骤与两种证书的用途](https://developer.apple.com/help/account/certificates/create-developer-id-certificates/)

准备好后我可在本机通过只读身份检查确认它可签名，不需要你导出私钥。

## 3. Team ID和公证钥匙串配置

在开发者账号Membership details找到Team ID。公证认证可以用同一开发者账号的app-specific password，也可以用有权限的App Store Connect API key；个人项目建议先用前者。

你在Apple Account的“登录与安全→App专用密码”生成一个专用密码，然后在**你自己的终端**运行下面的命令，将占位邮箱和Team ID替换成自己的值：

```sh
xcrun notarytool store-credentials PhotoDockNotary --apple-id '你的开发者邮箱' --team-id '你的TeamID'
```

命令会安全提示输入app-specific password，省略`--password`可避免密码进入命令历史；输入时不显示字符是正常的。它会向Apple验证账号后存入本机钥匙串，不上传PhotoDock。不要输入Apple Account的主密码，也不要在聊天里提供密码或API私钥。

完成后只需告诉我“已准备好”，以及使用的配置名（上例是`PhotoDockNotary`）和Team ID即可。配置名和Team ID不是密码。使用API key的人需另外准备Key ID、适用的Issuer ID及本机私钥，但没有必要同时准备两套认证。

[Apple公证认证与钥匙串流程](https://developer.apple.com/documentation/security/customizing-the-notarization-workflow) · [工具迁移与Team ID说明](https://developer.apple.com/documentation/technotes/tn3147-migrating-to-the-latest-notarization-tool)

## 我能继续完成的部分

在证书、公证配置和发行范围就绪后：核对并冻结最终包，在新副本中按由内向外顺序签名，使用Hardened Runtime和可信时间戳；验证实际Python/图像库与原生流程；提交指定的最终发行包到Apple公证，检查Accepted结果并装订票据；重新生成SHA、源码声明材料及下载包。

签名不是公证通过；公证也不是全部功能和硬件测试通过。第一次上传前会给出具体最终包及其内容，因为该动作把软件交给Apple处理。当前没有自动执行付费、账号协议、证书创建或外部上传。

## 仍需你决定或参与的发布事项

- PhotoDock自身的公开许可和署名：建议首个GitHub开源版用MIT（仅限自有代码）；Apache-2.0也是可选项。未替你给整个项目授予开放许可，第三方及模型仍遵循各自条款。
- DeepLab转换权重：官方尚未给出本次审查能明确引用的独立再分发许可。完整功能候选保留；若优先发布基础版，建议另做不捆绑该实验权重的公开包，不把下载链接当许可。
- 按 `BETA_ACCEPTANCE.md` 完成真实相机/大卡/NAS、登录重启与另一台Mac测试。此清单不要求将你的照片上传给任何第三方。
