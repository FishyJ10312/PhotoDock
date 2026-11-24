# PhotoDock 完整项目交接 · Claude 接手入口

交接日期：2026-11-24（Australia/Sydney）。当前源码 0.4.62；最近冻结并验收的本机候选 build473（base / Apple Silicon / macOS 14+）。目标是尽快发布安全可靠的摄影师工具，同时继续发展差异化计算摄影。本文是工程交接，不是宣传稿。

## 1. 产品与已经确定的方向

PhotoDock 是本地优先的摄影工作台：

- 无感收片：相机经局域网 FTP 无线接收、断线续传、安全归档、去重；快速拷卡和候选 Sony SDK 只读扫卡、保护/评级筛选。
- 存储：用户选择本机/已挂载外置盘原片目录和可选 NAS 第二份副本；按日期及 Photos/Videos 分类；只读重新关联已搬动的原片。
- 选片：图库、大图、100% 放大、快捷键翻片、双图对比、星级/批量评级、Lightroom Classic XMP 自动保存（保留调色且不写 RAW）。
- 计算暗房：计算长曝光、流水/云层融合、偶发人物清除、合照手工替换、画笔/矩形选区、主图、放大修正、羽化、具名多草稿、比较和 PNG 导出。后续希望做动作序列、专业 16 位原尺寸、RAW 合成。

已选择 B 方案「石墨暗房」：中性深灰、暖琥珀、照片与工具为视觉重心。沿用现有统一下拉控件、原生文件夹选择器、胶片条及暗房布局；不要重做一套框架或换主题。图库每页 60 个，按稳定入库游标分页，日期/类型/评级独立筛选；接收队列按接收日期分组，拍摄日期与接收日期不同。

首发为 macOS Apple Silicon 14+ 站外 DMG。可靠本机收片、拷卡、浏览评级、XMP、基础合成/手工选区可以先验收；复杂自动清除尚未达标，不对外承诺。Python 后端、HTML/CSS/vanilla JS、SQLite、Swift 原生宿主的现有架构继续维护。

## 2. 接手顺序（每轮）

1. 读本文件、version.py、packaging/RELEASE_GOALS.md 和最近验收记录；检查实际工作树与版本，保留用户已有和未发布修改。
2. 选择一个有实际摄影价值的验收目标。先复现失败，固定条件及预期；保留首个失败。正常实现和可逆本机验证不需重复向用户请示。
3. 在独立临时数据目录、随机本地端口使用生成夹具或来源和许可明确的公开素材。针对性回归→实际端到端工作流→资源或效果评测→完整回归。不要反复跑同一个没变化的方案。
4. 记录实现、失败和通过项、实测范围、性能、剩余阻碍；打包使用新 build 号，保留旧候选。Git 小提交/PR 协作，提交前审核范围。下一项从第 5 节开始。

硬约束：原片、源卡、配置、凭据、现有星级、草稿和用户照片库保持不动；源照片只读。只清有明确所有权证据的临时断片，保留无法证实归属的文件。私人照片不得用于未经授权的训练或算法输入。没有训练证据不声称训练提升。实际更新运行服务前重新核对接收、合成、扫描、导入、备份及后台任务为空闲，更新后核对真正的运行版本、冻结源码、全部设置、原片路径/字节/SHA、评级、草稿；停止服务不称已在线更新。实体相机、真实 NAS、付费、破坏性修改、签名凭据、公开发布必须由用户参与或明确授权。

用户已授权普通开发、修复、生成素材测试、可逆本机迭代及 GitHub 协作；这不等于同意公开源代码许可、模型分发或正式发行。

## 3. 当前可用性和证据（不要混淆）

| 功能 | 当前事实 |
|---|---|
| FTP | A7M5 真机接收过 JPG/ARW/MP4；普通断线、关机再开机自动继续已观察到，18 张批次成功。换电池丢队列、最终候选的卡端逐字节对账仍待。 |
| 相机兼容 | Canon/Nikon 指引及模拟协议回归完成，按机型标未实测。Sony SDK 2.02.00 只读适配器已开发；扫卡、保护、星级、换电池补扫待真机。base 不含私有 SDK/helper。 |
| 大卡 | build471 实际 DMG + 只读 APFS 生成镜像 1,000 手选文件（72,203,374 B），暂停/卸载/拒绝错误卷/重挂正确卷/完整 SHA/大小核对，漏/多/重复/残片全0；总耗时325.22→138.364s，RSS147.53MiB。真卡、exFAT 和相机速度未证实。 |
| 大图浏览 | 114 张 A7M5 RAW HQ 的嵌入 JPEG 已验证横竖方向、100% 和跨页翻片；机内 JPEG 并非传感器 RAW 精确开发。 |
| LR | 单张和批量星级自动写 XMP，保留 RAW 和已有调色。历史两张真实 RAW 副本在 LR 读到3/5星和正确筛选；新版配对导入到 LR 的真实 RAW 全流程尚需回读。 |
| 配对 XMP | build472：同目录唯一 RAW+XMP 随改名后的实际归档名，冲突不覆盖，固定选片及源变化保护。只读 APFS 80/80 对 RAW 和 XMP 的完整 SHA 与大小正确、80 评级正确、重挂设备号变化后恢复、重复导入80识别。8×32MiB生成容器通过；951 测试通过。 |
| NAS XMP | build473：原片/XMP 状态分离，首次旁车与内容寻址历史版；NAS 相邻已有不同文件时另存新版本。实际 DMG 本机模拟8×8MiB生成 RAW 与有效 XMP、8相邻保持、两次实际评级、10历史版本；离线、错目录拒绝、同大小目标 RAW 损坏撤销成功状态、恢复通过。首次4.168s，整轮11.339s，RSS157.73MiB；无额外片段。不是 SMB 或实拍 RAW 解码。 |
| 合成 | Berlin 喷泉公开视频抽帧已有自动对齐和真实流水融合证据；手工合照替换、画笔追踪、矩形羽化、100% 对照、多命名草稿和 PNG 导出已有实现。基础8位、最长边4000px；真原尺寸高位深尚待。 |
| 复杂去重影 | 极小人物、完整骑行者/婴儿车腿脚轮架车架与阴影、背景接缝未达上线。固定实拍整体0/53通过。 |
| 当前候选 | 0.4.62 build473 base，963/963 全量软件测试通过（449.003s）；115 冻结源码文件、64个 Mach-O 组件、发行材料、DMG 校验通过；实际浏览器详情/768px 无横溢。尚未 Developer ID 签名、公证或公开发行。 |

2026-11-24 本机重新观察：115 冻结源码哈希与 build473 清单一致；127.0.0.1:8765 运行的是既有 0.4.62 B7 实例（PID84224），空闲且 FTP 暂停，build473 未替换它。这是交接时状态，未来必须刷新核查。应用显示版本、内部构建号、QA 研究号与实际运行实例各自独立。

## 4. 架构和重要契约

| 模块（相对仓库根目录） | 责任 |
|---|---|
| app.py | HTTP 路由、本机会话、资源与接口组合、独立数据/端口选项 |
| core.py, receiver.py, fragments.py | Library SQLite、FTP 收件、持久 receipt、归档、备份、安全断片清理 |
| card_import.py, import_service.py, import_ledger.py, import_progress.py | 只读扫描与复制、源版本/卷身份、固定选片、任务状态/账本、分页、暂停重挂、进度 |
| media_metadata.py | EXIF/TIFF/BMFF/Sony XML 日期元数据，有界读取；未知日期不冒称今天 |
| backup.py, xmp_backup.py | 有租约复制子进程、无进展超时、完整校验、目标身份，XMP 独立版次和历史 |
| asset_catalog.py, asset_relink.py, raw_preview.py, review_image.py | 图库分页、详情、定位、只读大小+SHA重关联、嵌入JPEG和大图 |
| review_workspace.py, named_drafts.py, rating_io.py | 星级修订、批量意图、多草稿、旧页面冲突保护 |
| xmp_auto.py, xmp_sync.py, xmp_sidecar.py | 自动保存队列、同步核对、保留XML其他字节、失败重试 |
| imaging.py, stacking.py, pixels.py, composition_control.py, export_bundle.py | 合成任务、时间融合、色彩、取消、配方、输出 |
| perspective_alignment.py, camera_perspective.py, alignment_geometry.py, native_alignment.py, seam_repair.py, detail_fusion.py | 相机几何、透视、边界、细节 |
| people_mask.py, person_worker.py, people_motion.py, person_context.py, small_people.py, rider_guard.py, attached_shadows.py, brush_mask.py, brush_tracking.py, deghost.py, clean_background.py（证据复核研究模块已移到 research/evidence_review.py，不进运行时） | 人物分割、跨帧、手工控制、背景可见性、阴影与清除 |
| sony_sdk.py, sdk/sony_readonly.mm, sdk/build_helper.py | 自有只读适配源码；私有厂家 SDK 二进制、头文件包、授权材料不随协作库 |
| desktop/PhotoDockApp.swift, desktop_runtime.py, native/FolderPicker.swift | 菜单栏/后台、正常启退、登录开关、Finder选择/新建目录 |
| web/ | B视觉、公共下拉、图库/暗房/导入/草稿/画笔；本地 Basecoat/Lucide 原许可 |
| packaging/, tests/, qa/ | 构建、无FFmpeg固定依赖、原生身份、分发材料审核、验收、生成回归及研究 |

重要契约：

- 归档一般为 year/date/Photos 或 Videos，SHA前缀保留原名。同名异内容不得覆盖；不迁移既有文件。资产ID和内容SHA是身份，星级/草稿依附ID；新schema需兼容原库。import_tasks/import_items 为选片台账，xmp_backups 为派生副本记录。
- 源卡版本及 UUID/设备/inode 核对；macOS 原生卷属性优化，失败退回 diskutil。冻结手选 bitset，重接不能擅自扩大。只读源→属主明确暂存→刷盘、长度、完整SHA→持久收件→核验归档后才计完成。
- NAS 仅 Finder 已挂载可写目录，无需保存或转移 NAS 登录凭据。失去连接/错误目录不写，重挂身份重新核对。本机原片和 NAS 状态分开，不能把旧备份记录称为当前在线。
- XMP：只配同目录唯一支持的专有RAW，DNG的外置XMP、FTP/SDK外置配对不在当前范围。复制原样、不覆盖已编辑不同内容。NAS 首次建相邻旁车+同级 .photodock-xmp-versions 历史文件（资产ID+完整XMP SHA）；更新另存，不能称NAS相邻版已同步。用户可明确取历史版恢复同名 XMP。每次核对旁车；新XMP、RAW版本变化或24h重新核对两份RAW完整SHA。确认目标RAW损坏撤销备份成功。每批最多10个RAW，外部LR改写靠轮询，PhotoDock实际评级写入唤醒；不作双向同步。
- 打开文件详情、列表/统计仅查数据库，不阻塞式探测 NAS 或读整张照片。长期校验放后端有界任务，支持停止/重试。所有测试使用隔离数据。

## 5. 拍摄批次核对报告导出（P0，已实现首版，见 batch_report.py / web/batch_report.js / tests/test_batch_report.py）

2026-11-24 首版：入口在收件箱“接收日期”展开底部、导入任务“导入文件记录”对话框、照片库批量勾选面板；接口 /api/reports/summary、/export、/verify/{start,status,cancel}。生成夹具回归 19 项；Linux 云端隔离库端到端（上传→报告→重新核验→下载 CSV/JSON，1280/768/390px 无横溢），5,000 行 CSV 生成 0.34s。尚未在 macOS 真机、真实 NAS、真实大卡上验收；报告生成时持有库锁（20,000 行上限约 1–2s）。剩余：真机 A7M5 批次和源清单对账实测、超大批次分页导出、多语言表头。原始任务说明如下。

摄影师完成活动后需要一份可证明「哪些收到、哪些备份、哪些需重试」的交付清单。沿用 receipt_history.py、import_ledger.py、asset_catalog.py、xmp_backup.py 和 packaging/verify_capture_batch.py。

1. 固定导出范围（接收日期、导入任务或明确选中资产）；标明接收日/拍摄日；CSV 和机器可读 JSON。针对文件名安全处理，避免 CSV 公式执行、路径或 HTML 注入。
2. 列原始名、实际归档名/路径、大小、完整SHA、来源方式、拍摄/接收日期、归档/重复/失败状态、NAS原片与XMP独立证据、核验时间、旁车历史路径。记录不代表此刻磁盘在线。
3. 有源卡清单时按来源、大小及SHA对账缺项/额外/重复来源/错分类；只有FTP收件历史时明确「已收到的范围，不证明整卡收齐」。不能捏造缺失0。
4. 若做实际重新核验，单独有界后台任务，进度取消、原片只读、不堵塞接收；给异常用户清楚下一步。
5. 回归同名异内容、改名、顺序/分页、RAW+XMP、旧日期、重复/漏项、同大小损坏、离线、手选冻结、取消/重试、CSV安全、大清单与同时收片。保存首失败和实际导出，对照旧行为。

其后顺序：对齐失败可定位那一帧、100% 检查、用户确认排除重算而保留草稿；原尺寸/16位 TIFF（方向、ICC、渐变、高光、独立软件回读、内存真实验收）；保守推进计算暗房实验，成熟后动作序列合成。

## 6. 长曝光算法续研，不能放宽的验收

意图区分：想保留水流/云层连续拖影 vs 清除偶发路人、骑行者、婴儿车、阴影。固定原 A（骑行经过停车）/B（婴儿车喷泉）各24帧、主图0、原顺序/选区/笔画/手修，53整块目标、26固定窗口。没有背景可见证据的区域仍算失败，不通过换主图或模糊掩盖。

最新未合入研究 QA0626：分层背景运动候选完整0/53；B最坏有三候选来源接缝49.32→44.49码仍超2；B23整窗50,700px中29,987无运动支持；A共同来源缺口23,184→35,411退步；B定义流水8,860px逐值相同。不能称训练或画质上线突破。

接续：

- 先冻结原有合格映射和实际RGB，不撤销旧合格背景；重复纹理72px误对应保留原失败、固定查询及独立证据。消除局部对齐、视差和可见背景连接缺口。
- 根据实际可见背景锚点区分地面、车体和建筑的独立运动层，不用人物光流扭曲背景或无支持远距离外推。对应≤0.5px、独立往返≤0.3px。
- 完整主体及阴影：逐部件标注腿脚、车轮、车架/杆间孔洞、后续帧新露出区域、硬影和保护背景；DAVIS/CDNet/SOBA 等公开资料按许可使用；开发与独立留出按来源严格分开，已调参不再称盲测。已有标签不是无影RGB真值。
- 三个不同、真实可见、无人无影原始来源，像素间共同来源连续、整块内外接缝≤2 sRGB码；停放车、背景纹理和流水保护，53/53+26窗同位置100%前后PNG，再测新留出实拍、耗时、RSS。未知计失败，不以局部变淡、变化像素数量、羽化或模糊代替完整清除。

别重复已经失败的直接密集光流取背景、局部明暗拟合、强行路径外推及只修头部/局部漏点。原机器研究记录：qa/v0613-shared-surfaces 到 qa/v0626-visible-background-layers，特别是最后一组 RESULTS.md / DATA-SCOPE.md / NEXT-STAGE.md / REPLAY.md。协作库可包含共享研究源码和文字记录，巨大实拍媒体、矩阵/预测缓存及模型权重另行合规恢复，不直接复制私人材料。

## 7. 开发环境、测试和打包

推荐 Python3.12、Node（UI回归）、macOS Command Line Tools/Swift。新克隆安装开发依赖：

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-raw.txt
sh native/build-folder-picker.sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -v -s tests
```

隔离启动（注意不使用现有生产资料库）：

```sh
pd_qa_dir=$(mktemp -d)
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python app.py --data "$pd_qa_dir" --port 0 --desktop-control
```

使用打印出的 localhost 端口，默认不启动真实FTP、不连接相机。通过实际端到端操作验证，正常退出接口 /api/desktop/stop 需实例ID和空闲验证。launch.command 是旧便捷入口，不是隔离QA命令。

上次实际冻结解释器在本机 packaging/cache/runtime-no-ffmpeg-final-v0563/python/bin/python3，963 项测试通过；不把旧结果当新克隆通过。新环境有依赖/模型/数据缺失时据实记录，按锁定来源准备，不删失败测试。无权重 base 版保留手工控制，自动识别应诚实展示不可用。

协作库不传模型权重；涉及真实 PersonMasker 推理及要求模型文件存在的合成回归需要在本机另准备符合 models/person-model.json 与 models/yolox-provenance.json 完整 SHA 的两份权重。原机器已有本地文件，同一台机器可在获得相应许可的前提下仅本地复制，保持 Git 排除，或按 models/README.md 与 qa/export_person_model_v0423.py 的官方来源和固定转换方式准备。新克隆包含生成视频测试夹具和 Swift 文件夹选择器的 plist 模板，运行上述 native 脚本后再测原生选择器。

交接时源代码协作副本的111项核心流程回归、21项原生选择器/视频夹具回归通过；首次无模型完整测试缺原生组件、模型和测试夹具，保留原失败。补齐可共享夹具并在隔离副本本机恢复固定SHA模型后，原失败对应27项复测全部通过（非再次全量963）。具体见协作库 docs/handoff/ 下的 CLEAN_CLONE_VALIDATION.md、BASELINE_SHA256.json、QA_BASELINE_EVIDENCE.json。真实 SDK helper 未随仓库分发，其测试会跳过。

打包读 packaging/BUILD.md、THIRD_PARTY_STATUS.md、RELEASE_MATERIALS.md。新 build 号≥474，按锁定来源准备 CPython/轮子和无FFmpeg OpenCV：

```sh
python3 packaging/build_macos.py \
  --runtime packaging/cache/my-runtime/python \
  --output dist/PhotoDock-next-base-AppleSilicon \
  --build-number 474 --dependency-profile no-ffmpeg --without-person-models
```

验证 verify_identity.py、实际包内启动和退出、冻结源码、组件架构/minOS/许可、DMG校验及配套材料。开发 pip 依赖可能含 FFmpeg，不能将它的通过当分发许可。

## 8. 公开 Beta 放行的剩余门槛

| 项目 | 必要实测及验收 |
|---|---|
| A7M5/卡 | 用户提供相机、读卡器与源清单，JPG/ARW/MP4、普通断电/换电池、断网及重挂和手选；最终候选约1,000真实卡文件逐字节SHA/大小，漏、额外、误报、重复成片均0。SDK保护/星级单独测试私有版。 |
| NAS | 真实绿联 SMB 慢速大视频持续进展、断开/重连、目标身份、排他原子提交及多客户端调色冲突，RAW/XMP独立核账。 |
| Lightroom | 经过新版配对导入、评级及NAS恢复的真实RAW在独立空白LR目录回读星级及原调色。 |
| 首装/升级 | 第二台干净Apple Silicon Mac 正常安装权限及启退；用户主动登录启动后重登/重启；旧库隔离副本升级和回退，核对源文件、设置、评级、草稿。 |
| 签名/许可 | 用户决定自有代码许可/署名，Developer ID Application、公证凭据留在钥匙串；最终签名、公证Accepted、装订并核对实际包SHA及第三方材料。私有SDK和未确认权重不分发。 |

详见 packaging/RELEASE_GOALS.md、BETA_ACCEPTANCE.md、USER_SIGNING_SETUP.md。软件模拟不能替代真实硬件。复杂去重影达第6节全部门槛后才扩大宣传。协作仓库不是公开发行物。

## 9. 原机器证据、共享范围与恢复

完整历史在原工作区 qa/morning-handoff.md；qa/release-build469..473/RESULTS.md 及 full-regression.log；qa/v0600-lightroom-xmp/RESULTS.md（部分私人证据，只读本机）；qa/v0602-fountain-alignment/、qa/v0605-synthesis-release/、qa/v0626-visible-background-layers/。原机器 build473 DMG 位于 dist/，SHA-256 c7c572010602054c9aaf4bd5c5ad932db6de82817047a0b31823c55788f7d0de；发行材料ZIP SHA-256 664560631d89d353cd4afc4552661bf19afbbabd94b255bb5931bbe5b82e313a。不是正式发布文件。

原项目约90GB，含约74GB QA。GitHub 只共享审查通过的源码、测试、必要生成夹具、可共享研究代码/文字和构建/许可材料；不要整体复制 data、数据库、设置/凭据、原片、私有SDK、模型、下载/构建缓存和安装包。协作中的研究路径可能仍指向原机器数据，按许可恢复后再运行，不应把缺失文件当算法失败。自有代码的公开开源许可没有确定，保持私有协作。

拿到本文+协作源码后直接按第2节进行，第5节第一项为下一轮。若只收到本文，要求用户提供经审查的源码仓库或ZIP，不从零重写。
