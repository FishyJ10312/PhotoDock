import AppKit
import Foundation

// A narrow, on-demand panel. No database, credentials, or media are loaded.
func finish(_ value: [String: Any], code: Int32 = 0) -> Never {
    let data = try! JSONSerialization.data(withJSONObject: value, options: [.sortedKeys])
    FileHandle.standardOutput.write(data)
    FileHandle.standardOutput.write(Data([10]))
    exit(code)
}
guard CommandLine.arguments.count == 2,
      let data = CommandLine.arguments[1].data(using: .utf8),
      let request = (try? JSONSerialization.jsonObject(with: data)) as? [String: String],
      let target = request["target"],
      ["library", "nas", "relink", "source"].contains(target) else {
    finish(["error": "文件夹选择参数无效"], code: 1)
}
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
app.finishLaunching()
let titles = ["library": "选择原片存储位置", "nas": "选择第二份副本的位置", "relink": "定位移动后的原片", "source": "选择存储卡或导入文件夹"]
let panel = NSOpenPanel()
panel.title = "PhotoDock · " + titles[target]!
panel.message = "选择一个文件夹。取消不会更改 PhotoDock 的设置。"
panel.prompt = "选择文件夹"
panel.canChooseDirectories = true
panel.canChooseFiles = false
panel.allowsMultipleSelection = false
panel.canCreateDirectories = ["library", "nas"].contains(target)
if let path = request["path"], !path.isEmpty {
    panel.directoryURL = URL(fileURLWithPath: path, isDirectory: true)
}
app.activate(ignoringOtherApps: true)
if panel.runModal() == .OK, let url = panel.url {
    finish(["path": url.path])
}
finish(["cancelled": true])
