/* Model-specific documentation review: 2026-10-13. Protocol regression is not hardware testing. */
(function(global){
 const profiles={
  "sony": {
    "model": "SONY A7M5",
    "status": "已实测 · 照片 / RAW / 短视频自动接收",
    "ftp": "verified",
    "auto_photo": true,
    "auto_video": true,
    "steps": [
      "相机连接家庭 Wi-Fi，电脑保持运行。",
      "在网络菜单的 FTP 传输设置中注册服务器，填入下方地址和登录信息。",
      "选择普通 FTP、开启被动模式。",
      "FTP 功能 → 自动 FTP 传输：开；静态与动态影像目标均选全部。",
      "未入队旧片需在相机中选择未传文件。"
    ],
    "limit": "JPEG 关机再开机自动补传已实测。RAW 与视频已收片并核对落盘校验值，尚未完成大视频中断、换电池测试。",
    "url": "https://helpguide.sony.net/di/ftp_2540/v1/en/index.html"
  },
  "canon": {
    "model": "Canon EOS R5 Mark II",
    "status": "官方指引已核对 · 接收端已回归 · 机身未实测",
    "ftp": "documented",
    "auto_photo": true,
    "auto_video": false,
    "steps": [
      "电脑与相机接入同一可互访的路由器 Wi-Fi，先在 Photo Quay 开启接收。",
      "通信功能 → 传输图像到 FTP 服务器 → 添加连接设备 → 新设置，完成 Wi-Fi 连接。",
      "选择 FTP，照填下方服务器和端口；地址只填局域网 IP，不填 http:// 或 127.0.0.1。",
      "被动模式启用、代理关闭，登录方式选登录密码，照填用户名与密码。",
      "目标文件夹选根目录；目录结构建议默认，同名覆盖关闭。实际归档位置由 Photo Quay 管理。",
      "保存连接后，进入图像选择／传输，先选 1 张 JPEG 传输并检查电脑端记录。"
    ],
    "limit": "仅对应 EOS R5 Mark II 的官方流程。尚未用该机身连接 Photo Quay；自动队列、关机恢复、双卡和大视频均待实测。FTPS / SFTP 尚不支持。",
    "url": "https://cam.start.canon/en/C017/manual/html/UG-06_Network_0060.html",
    "reviewed": "2026-10-13",
    "hardware_tested": false,
    "sections": [
      {
        "title": "拍摄后自动传照片",
        "items": [
          "FTP 传输设置 → 自动传输：启用；要同时传原始文件与 JPEG，在要传输的图像中选择 RAW+JPEG。",
          "旧照片用图像选择／传输 → 全部图像 → 选择未传输图像，再执行传输；电脑不会主动扫描存储卡。"
        ]
      },
      {
        "title": "视频与文件格式",
        "items": [
          "视频录制结束后在图像选择／传输中选传；不承诺自动传视频，也不要用播放界面的 SET 快传视频。",
          "接收端支持 JPG、CR3、HIF、MP4、CRM 落盘。RAW／HEIF／视频接收不等于可预览或完整解码；XML／CPF／WAV 附件尚不接收。"
        ]
      },
      {
        "title": "断网恢复与关机",
        "items": [
          "官方说明支持连接恢复后重试；但取消传输或关闭相机会停止自动重试。开机后请检查队列，必要时选择失败／未传输图像。",
          "Photo Quay 接受整文件重发并按内容去重，不支持从字节断点接续；实际机身能否自动改为整文件重发仍待测试。"
        ]
      },
      {
        "title": "连上了却没有收到",
        "items": [
          "检查端口是否照填、被动模式是否开启；允许电脑的 Photo Quay 接收连接和被动数据端口通过局域网防火墙。",
          "停止录像／预录制再传；核对 RAW+JPEG 的发送选择及相机错误详情。连接成功后，请在相机上确认所有文件都已上传。"
        ]
      }
    ],
    "sources": [
      {
        "label": "佳能 FTP 设置与重试说明",
        "url": "https://cam.start.canon/en/C017/manual/html/UG-06_Network_0060.html"
      },
      {
        "label": "佳能文件格式规格",
        "url": "https://cam.start.canon/en/C017/manual/html/UG-10_Reference_0110.html"
      }
    ]
  },
  "nikon": {
    "model": "Nikon Z8",
    "status": "官方指引已核对 · 接收端已回归 · 机身未实测",
    "ftp": "documented",
    "auto_photo": true,
    "auto_video": false,
    "steps": [
      "电脑与相机接入同一可互访的路由器 Wi-Fi，先在 Photo Quay 开启接收。",
      "网络菜单 → 连接到 FTP 服务器 → 网络设定 → 创建配置文件 → 连接向导，选择搜索 Wi-Fi 网络并接入路由器。",
      "相机 IP 选自动获得；服务器类型选 FTP，照填下方电脑局域网 IP 和端口。",
      "选择输入用户 ID，照填用户名与密码，目标文件夹选主文件夹（根目录）。",
      "保存后编辑该配置的 FTP 项：PASV 模式开启、匿名登录关闭、代理关闭。",
      "连接后播放 1 张 JPEG，按 i → 选择以上传（FTP）；检查电脑端记录。"
    ],
    "limit": "仅对应 Nikon Z8 的官方流程。尚未用该机身连接 Photo Quay；照片自动上传、视频选传、关机恢复、双卡均待实测。其他尼康机型不能据此标为兼容。",
    "url": "https://onlinemanual.nikonimglib.com/z8/en/nwm_connect_to_ftp_server_354.html",
    "reviewed": "2026-10-13",
    "hardware_tested": false,
    "sections": [
      {
        "title": "拍摄后自动传照片",
        "items": [
          "连接到 FTP 服务器 → 选项 → 自动上传：开启；上传后删除：关闭。",
          "RAW+JPEG／RAW+HEIF 的发送组合分别核对单卡与双卡设置。自动上传仅标记新拍照片；旧照片可用上传文件夹或播放界面选传。"
        ]
      },
      {
        "title": "视频与文件格式",
        "items": [
          "视频需在播放界面按 i → 选择以上传（FTP）；官方选择上传页面注明大于 4 GB 的视频不能选传，请先测短片。",
          "接收端支持 JPG、NEF、HIF、MP4、MOV、NEV 落盘；上传 RAW 视频的选项决定发送 RAW 与 MP4 或仅 MP4，不要把代理片收到当成 RAW 已收到。RAW／HEIF／视频解码与预览另验，WAV 附件尚不接收。"
        ]
      },
      {
        "title": "断网恢复与关机",
        "items": [
          "选项 → 保持连接：开启。官方说明在连接错误后约 15 秒开始反复重连，待机耗电会增加。",
          "同名覆盖建议关闭。机身重连、关机后队列与整文件重发仍待 Photo Quay 实测；接收端不支持字节断点续传。"
        ]
      },
      {
        "title": "连上了却没有收到",
        "items": [
          "确认选的是连接到 FTP 服务器，不是连接到计算机／SnapBridge；核对 PASV、登录信息和当前端口。",
          "只收到 JPEG 或 MP4 时检查 RAW 发送组合；检查视频是否超过机身选传限制，以及相机是否仍有等待上传标记。"
        ]
      }
    ],
    "sources": [
      {
        "label": "尼康 Wi-Fi 连接向导",
        "url": "https://onlinemanual.nikonimglib.com/z8/en/ftp_servers_connecting_via_wireless_lan_92.html"
      },
      {
        "label": "尼康自动上传与 RAW 选项",
        "url": "https://onlinemanual.nikonimglib.com/z8/en/nwm_connect_to_ftp_server_354.html"
      },
      {
        "label": "尼康选传与视频大小限制",
        "url": "https://onlinemanual.nikonimglib.com/z8/en/selecting_pictures_for_upload_55.html"
      }
    ]
  },
  "fujifilm": {
    "model": "FUJIFILM X-H2S + FT-XH",
    "status": "需要 FT-XH 附件 · 等待相机实测",
    "ftp": "documented",
    "auto_photo": true,
    "auto_video": null,
    "steps": [
      "安装 FT-XH 文件传输器，在网络/USB 设置中创建 FTP 传输连接。",
      "选择普通 FTP，填入下方服务器、端口、用户名和密码。",
      "启用 PASV，目标选 ROOT FOLDER。",
      "FTP OPTIONAL SETTING → AUTO IMAGE TRANSFER ORDER：开启。",
      "先测 JPEG / RAF；同名文件的机内命名策略与断线重传需单独验证。"
    ],
    "limit": "不能把此流程套用于所有富士机身。视频自动上传未确认；关机继续上传取决于机身的 IMAGE TRANSFER WHILE POWER OFF 设置。",
    "url": "https://fujifilm-dsc.com/en/manual/x-h2s_connection/overview_usage/ftp_upload/index.html"
  },
  "panasonic": {
    "model": "LUMIX · 暂未开放 FTP 适配",
    "status": "需要确认具体机型与传输接口",
    "ftp": "unconfirmed",
    "auto_photo": null,
    "auto_video": null,
    "steps": [
      "当前核对的 S1R II 官方上传流程面向 Frame.io。",
      "Frame.io 上传不能直接连接本机的 FTP 接收端。",
      "下一步需按具体机型研究 USB / 联机拍摄或目录导入方案。"
    ],
    "limit": "暂不显示可直接照填的 LUMIX FTP 设置步骤，也不把 Wi-Fi / 云上传当作本软件兼容证据。",
    "url": "https://eww.pavc.panasonic.co.jp/dscoi/DC-S1RM2/html/DC-S1RM2_DVQP3245_eng/0147.html"
  }
};
 if(typeof module!=='undefined'&&module.exports)module.exports=profiles;else global.PhotoDockCameras=profiles;
})(globalThis);
