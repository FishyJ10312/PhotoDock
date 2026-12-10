// macOS14+ menu-bar host with a native console window. This file owns UI/process lifetime only: no camera
// discovery, source-photo reads, settings migration, or automatic login changes.
import AppKit
import CryptoKit
import Foundation
import ServiceManagement
import WebKit
import Darwin

private enum HostError: LocalizedError {
    case message(String)
    var errorDescription: String? { if case .message(let value) = self { return value }; return nil }
}

// Foundation's file-URL presentation can preserve /tmp while Python resolves
// it to /private/tmp. The wire identity must hash the same POSIX real path.
private func realDirectoryPath(_ url: URL) -> String? {
    guard let resolved = Darwin.realpath(url.path, nil) else { return nil }
    defer { free(resolved) }
    return String(cString: resolved)
}

private struct LaunchOptions {
    var dataRoot: URL?
    var logRoot: URL?
    var python: URL
    var backend: URL
    var port = 8765
    var receive = true
    var openBrowser = true
    var printConfiguration = false
    var exitAfter: TimeInterval?
    var explicitDataRoot = false

    init(arguments: [String], bundle: Bundle) throws {
        let resources = bundle.resourceURL ?? bundle.bundleURL.appendingPathComponent("Resources")
        python = resources.appendingPathComponent("runtime/bin/python3")
        backend = resources.appendingPathComponent("backend/app.py")
        var index = 0
        func argument(_ name: String) throws -> String {
            index += 1
            guard index < arguments.count else { throw HostError.message("\(name) 缺少参数") }
            return arguments[index]
        }
        while index < arguments.count {
            let flag = arguments[index]
            switch flag {
            case "--data-root":
                dataRoot = URL(fileURLWithPath: try argument(flag), isDirectory: true).standardizedFileURL.resolvingSymlinksInPath()
                explicitDataRoot = true
            case "--log-root": logRoot = URL(fileURLWithPath: try argument(flag), isDirectory: true).standardizedFileURL
            case "--python": python = URL(fileURLWithPath: try argument(flag)).standardizedFileURL
            case "--backend-root": backend = URL(fileURLWithPath: try argument(flag), isDirectory: true).appendingPathComponent("app.py").standardizedFileURL
            case "--port":
                guard let value = Int(try argument(flag)), (1024...65535).contains(value) else { throw HostError.message("本地端口应为1024–65535") }
                port = value
            case "--no-receive": receive = false
            case "--no-open": openBrowser = false
            case "--print-config": printConfiguration = true
            case "--exit-after":
                guard let value = Double(try argument(flag)), value >= 1, value <= 300 else { throw HostError.message("测试退出时间应为1–300秒") }
                exitAfter = value
            default:
                if !flag.hasPrefix("-psn_") { throw HostError.message("未知启动参数：\(flag)") }
            }
            index += 1
        }
        if exitAfter != nil && (receive || !explicitDataRoot || port == 8765) {
            throw HostError.message("自动退出仅用于显式测试资料库、独立端口和 --no-receive")
        }
    }
}

private final class PrivateLog {
    let url: URL
    private let lock = NSLock()
    private let handle: FileHandle
    init(root: URL) throws {
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true,
            attributes: [.posixPermissions: 0o700])
        url = root.appendingPathComponent("desktop.log")
        if !FileManager.default.fileExists(atPath: url.path) {
            guard FileManager.default.createFile(atPath: url.path, contents: nil,
                attributes: [.posixPermissions: 0o600]) else { throw HostError.message("无法创建日志文件") }
        }
        let properties = try url.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
        guard properties.isRegularFile == true, properties.isSymbolicLink != true else { throw HostError.message("日志路径不是普通文件") }
        handle = try FileHandle(forWritingTo: url)
        _ = fcntl(handle.fileDescriptor, F_SETFD, FD_CLOEXEC)
        try handle.seekToEnd()
    }
    func write(_ text: String) {
        let line = ISO8601DateFormatter().string(from: Date()) + " " + text + "\n"
        lock.lock(); defer { lock.unlock() }
        if let data = line.data(using: .utf8) { try? handle.write(contentsOf: data) }
    }
    deinit { try? handle.close() }
}

private final class LibraryHostLock {
    private var descriptor: Int32 = -1
    func acquire(root: URL) throws -> Bool {
        let path = root.appendingPathComponent(".photodock-desktop.lock").path
        descriptor = Darwin.open(path, O_CREAT | O_RDWR | O_NOFOLLOW | O_CLOEXEC, mode_t(0o600))
        guard descriptor >= 0 else { throw HostError.message("无法取得资料库的后台锁") }
        var info = stat()
        guard fstat(descriptor, &info) == 0, (info.st_mode & S_IFMT) == S_IFREG,
              info.st_uid == getuid(), info.st_nlink == 1 else {
            release(); throw HostError.message("资料库后台锁的文件身份无效")
        }
        if flock(descriptor, LOCK_EX | LOCK_NB) != 0 {
            release(); return false
        }
        return true
    }
    func release() {
        if descriptor >= 0 { _ = flock(descriptor, LOCK_UN); _ = Darwin.close(descriptor); descriptor = -1 }
    }
    deinit { release() }
}

private struct BackendIdentity {
    let instance: String
    let pid: Int
    let version: String
    let rootHash: String
    init?(_ object: [String: Any], port: Int) {
        guard object["protocol"] as? Int == 1, object["product"] as? String == "PhotoDock",
              let instance = object["instance_id"] as? String, !instance.isEmpty, instance.count <= 128,
              let pid = object["pid"] as? Int, pid > 0,
              object["http_port"] as? Int == port,
              let version = object["version"] as? String, !version.isEmpty, version.count < 64,
              let rootHash = object["root_identity"] as? String, rootHash.count == 64,
              rootHash.allSatisfy({ "0123456789abcdef".contains($0) }) else { return nil }
        self.instance = instance; self.pid = pid; self.version = version; self.rootHash = rootHash
    }
}

private struct BackendStatus {
    let phase: String
    let receiving: Bool
    let clients: Int
    let transfers: Int
    let compositions: Int
    let imports: Int
    let scans: Int
    let canStop: Bool
    let busy: Bool
    let storageAttention: Bool
    let reasons: [String]
    init?(_ object: [String: Any]) {
        guard let phase = object["phase"] as? String, ["running", "stopping", "closed"].contains(phase),
              let receiving = object["receiver_running"] as? Bool,
              let clients = object["connected_clients"] as? Int, clients >= 0,
              let transfers = object["active_transfers"] as? Int, transfers >= 0,
              let compositions = object["active_compositions"] as? Int, compositions >= 0,
              let imports = object["active_imports"] as? Int, imports >= 0,
              let scans = object["active_scans"] as? Int, scans >= 0,
              let busy = object["busy"] as? Bool, let canStop = object["can_stop"] as? Bool,
              let attention = object["storage_attention"] as? Bool,
              let reasons = object["busy_reasons"] as? [String] else { return nil }
        self.phase = phase; self.receiving = receiving; self.clients = clients
        self.transfers = transfers; self.compositions = compositions; self.imports = imports
        self.scans = scans; self.busy = busy; self.canStop = canStop
        storageAttention = attention; self.reasons = reasons
    }
}

// Limits partial output lines without allowing a damaged backend to grow RAM.
private final class OutputLines {
    private var buffer = Data()
    private let lock = NSLock()
    private let consume: (String) -> Void
    init(consume: @escaping (String) -> Void) { self.consume = consume }
    func append(_ data: Data) {
        lock.lock()
        buffer.append(data)
        var lines: [String] = []
        while let end = buffer.firstIndex(of: 10) {
            lines.append(String(decoding: buffer[..<end], as: UTF8.self))
            buffer.removeSubrange(...end)
        }
        if buffer.count > 262_144 {
            buffer.removeAll(keepingCapacity: false)
            lines.append("[已省略异常超长的后台输出行]")
        }
        lock.unlock()
        for line in lines { consume(line) }
    }
}

@MainActor private final class PhotoDockDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private enum Ownership { case none, child, recovered, legacy }
    private let options: LaunchOptions
    private var log: PrivateLog?
    private let hostLock = LibraryHostLock()
    private var dataRoot: URL?
    private var canonicalRootPath: String?
    private var process: Process?
    private var input: Pipe?
    private var output: Pipe?
    private var errors: Pipe?
    private var outputLines: OutputLines?
    private var errorLines: OutputLines?
    private var ownership: Ownership = .none
    private var identity: BackendIdentity?
    private var status: BackendStatus?
    private var statusItem: NSStatusItem!
    private let menu = NSMenu()
    private let headline = NSMenuItem(title: "正在启动 Photo Quay…", action: nil, keyEquivalent: "")
    private let detail = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private let openItem = NSMenuItem(title: "打开 Photo Quay", action: #selector(openConsole), keyEquivalent: "o")
    private let retryItem = NSMenuItem(title: "重试启动", action: #selector(retry), keyEquivalent: "r")
    private let loginItem = NSMenuItem(title: "登录时启动", action: #selector(toggleLogin), keyEquivalent: "")
    private let chooseItem = NSMenuItem(title: "选择资料库…", action: #selector(selectLibrary), keyEquivalent: "")
    private let cancelQuitItem = NSMenuItem(title: "取消退出等待", action: #selector(cancelQuit), keyEquivalent: "")
    private let quitItem = NSMenuItem(title: "退出 Photo Quay", action: #selector(requestQuit), keyEquivalent: "q")
    private var timer: Timer?
    private var isProbing = false
    private var starting = false
    private var terminationPending = false
    private var stopRequested = false
    private var commandCounter: UInt64 = 0
    private var pendingCommand = false
    private var lastResponse = Date.distantPast
    private var lastCommandSent = Date.distantPast
    private var lastStopID: String?
    private var recoveredExit: DispatchSourceProcess?
    private var errorText = ""
    private var startDate: Date?
    private var lastLoggedState = ""
    private var session: URLSession!
    private let selectedRootKey = "PhotoDockSelectedDataRoot"
    private let notificationName = Notification.Name("com.photodock.desktop.open-console")
    private var consoleWindow: ConsoleWindowController?

    init(options: LaunchOptions) { self.options = options; super.init() }
    private var console: URL { URL(string: "http://127.0.0.1:\(options.port)/")! }
    private var expectedVersion: String? {
        (Bundle.main.object(forInfoDictionaryKey: "PhotoDockBackendVersion") as? String)
            ?? (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String)
    }
    private var rootHash: String? {
        // Canonicalized once at selection, avoiding a filesystem lookup on
        // every status refresh (especially if an external volume goes away).
        (canonicalRootPath ?? dataRoot?.path).map {
            SHA256.hash(data: Data($0.utf8)).map { String(format: "%02x", $0) }.joined()
        }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        setupMenu()
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 3
        configuration.timeoutIntervalForResource = 4
        configuration.connectionProxyDictionary = [:]
        configuration.urlCache = nil
        session = URLSession(configuration: configuration)
        do {
            let root = options.logRoot ?? FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask)[0]
                .appendingPathComponent("Logs/PhotoDock", isDirectory: true)
            log = try PrivateLog(root: root)
            log?.write("Menu-bar host started; login registration is unchanged.")
        } catch { showError("无法打开后台日志：\(error.localizedDescription)") }
        DistributedNotificationCenter.default().addObserver(self, selector: #selector(reopenNotification), name: notificationName, object: nil)
        if let explicit = options.dataRoot {
            dataRoot = explicit
        } else if let saved = UserDefaults.standard.string(forKey: selectedRootKey) {
            let selected = URL(fileURLWithPath: saved, isDirectory: true).standardizedFileURL.resolvingSymlinksInPath()
            if validExistingLibrary(selected) { dataRoot = selected }
        }
        if dataRoot == nil { chooseLibrary() }
        if dataRoot != nil { initializeLibrary() }
        timer = Timer(timeInterval: 2, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.tick() }
        }
        if let timer = timer { RunLoop.main.add(timer, forMode: .common) }
        if let seconds = options.exitAfter {
            let exitTimer = Timer(timeInterval: seconds, repeats: false) { _ in
                MainActor.assumeIsolated { NSApp.terminate(nil) }
            }
            RunLoop.main.add(exitTimer, forMode: .common)
        }
    }

    private func setupMenu() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem.button?.image = NSImage(systemSymbolName: "camera.aperture", accessibilityDescription: "Photo Quay 相机接收")
        statusItem.button?.image?.isTemplate = true
        statusItem.menu = menu; menu.delegate = self; menu.autoenablesItems = false
        headline.isEnabled = false; detail.isEnabled = false
        menu.addItem(headline); menu.addItem(detail); menu.addItem(.separator())
        for item in [openItem, retryItem, chooseItem] { item.target = self; menu.addItem(item) }
        let browserItem = NSMenuItem(title: "在浏览器中打开", action: #selector(openInBrowser), keyEquivalent: "")
        browserItem.target = self; menu.insertItem(browserItem, at: menu.index(of: openItem) + 1)
        menu.addItem(.separator())
        let logs = NSMenuItem(title: "打开日志…", action: #selector(openLogs), keyEquivalent: "")
        logs.target = self; menu.addItem(logs)
        loginItem.target = self; menu.addItem(loginItem)
        let settings = NSMenuItem(title: "管理登录启动…", action: #selector(openLoginSettings), keyEquivalent: "")
        settings.target = self; menu.addItem(settings)
        menu.addItem(.separator())
        cancelQuitItem.target = self; cancelQuitItem.isHidden = true; menu.addItem(cancelQuitItem)
        quitItem.target = self; menu.addItem(quitItem)
        updateMenu()
    }

    private func chooseLibrary() {
        let alert = NSAlert()
        alert.messageText = "选择 Photo Quay 资料库"
        alert.informativeText = "已经使用过 Photo Quay？请选择原来的 data 文件夹，保留原片目录、连接设置和任务。新建资料库使用独立位置，不会搬动旧照片或连接信息。"
        alert.addButton(withTitle: "选择已有资料库…")
        alert.addButton(withTitle: "新建独立资料库")
        alert.addButton(withTitle: "稍后选择")
        NSApp.activate(ignoringOtherApps: true)
        switch alert.runModal() {
        case .alertFirstButtonReturn:
            let panel = NSOpenPanel()
            panel.title = "选择包含 settings.json 和 library.sqlite3 的 data 文件夹"
            panel.canChooseDirectories = true; panel.canChooseFiles = false
            panel.allowsMultipleSelection = false; panel.canCreateDirectories = false
            if panel.runModal() == .OK, let selected = panel.url {
                let root = selected.standardizedFileURL.resolvingSymlinksInPath()
                guard validExistingLibrary(root) else { showError("所选目录不是现有 Photo Quay 资料库；原文件未改变。", alert: true); return }
                dataRoot = root
            }
        case .alertSecondButtonReturn:
            let root = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
                .appendingPathComponent("PhotoDock/data", isDirectory: true).resolvingSymlinksInPath()
            if FileManager.default.fileExists(atPath: root.path), validExistingLibrary(root) {
                let confirm = NSAlert()
                confirm.messageText = "此处已有 Photo Quay 资料库"
                confirm.informativeText = "将使用 Application Support 中已有的资料库，保留它的设置和文件。"
                confirm.addButton(withTitle: "使用此资料库"); confirm.addButton(withTitle: "取消")
                if confirm.runModal() != .alertFirstButtonReturn { return }
            } else if FileManager.default.fileExists(atPath: root.path),
                      ((try? FileManager.default.contentsOfDirectory(atPath: root.path).filter {
                          ![".photodock-desktop.lock", ".photodock-backend.lock"].contains($0)
                      }.isEmpty) == false) {
                showError("独立资料库位置已有其他文件，请先检查该目录。未改动已有内容。", alert: true); return
            }
            dataRoot = root
        default: break
        }
        if let root = dataRoot, !options.explicitDataRoot {
            UserDefaults.standard.set(root.path, forKey: selectedRootKey)
        }
    }

    private func validExistingLibrary(_ root: URL) -> Bool {
        ["settings.json", "library.sqlite3"].allSatisfy { name in
            let properties = try? root.appendingPathComponent(name).resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
            return properties?.isRegularFile == true && properties?.isSymbolicLink != true
        }
    }

    private func initializeLibrary() {
        guard let root = dataRoot else { updateMenu(); return }
        do {
            if FileManager.default.fileExists(atPath: root.path), !validExistingLibrary(root) {
                let items = try FileManager.default.contentsOfDirectory(atPath: root.path)
                    .filter { ![".photodock-desktop.lock", ".photodock-backend.lock"].contains($0) }
                guard items.isEmpty else { throw HostError.message("资料库结构不完整或目录已有其他文件；没有重置设置或创建替代资料库。") }
            }
            try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            guard let canonical = realDirectoryPath(root) else { throw HostError.message("无法核对资料库的规范路径；未启动后台。") }
            canonicalRootPath = canonical
            let canonicalURL = URL(fileURLWithPath: canonical, isDirectory: true)
            dataRoot = canonicalURL
            guard try hostLock.acquire(root: canonicalURL) else {
                DistributedNotificationCenter.default().postNotificationName(notificationName, object: rootHash, userInfo: nil, deliverImmediately: true)
                log?.write("Existing menu-bar host owns this library; duplicate host exits without touching its backend.")
                NSApp.terminate(nil); return
            }
            probeAndStart()
        } catch { showError(error.localizedDescription) }
    }

    private func request(_ path: String, method: String = "GET", body: Data? = nil,
                         token: String? = nil, completion: @escaping (Data?, HTTPURLResponse?, Error?) -> Void) {
        var request = URLRequest(url: console.appendingPathComponent(path))
        request.httpMethod = method; request.httpBody = body
        request.cachePolicy = .reloadIgnoringLocalCacheData
        if body != nil { request.setValue("application/json", forHTTPHeaderField: "Content-Type") }
        if let token = token { request.setValue(token, forHTTPHeaderField: "X-PhotoDock-Token") }
        session.dataTask(with: request) { data, response, error in
            DispatchQueue.main.async {
                guard (data?.count ?? 0) <= 2_097_152 else { completion(nil, response as? HTTPURLResponse, HostError.message("本地服务响应异常过大")); return }
                completion(data, response as? HTTPURLResponse, error)
            }
        }.resume()
    }

    private func probeAndStart() {
        guard !isProbing, !starting, process == nil, !terminationPending else { return }
        isProbing = true; errorText = ""; headline.title = "正在检查本地服务…"; updateMenu()
        request("api/desktop/status") { [weak self] data, response, error in
            guard let self = self else { return }; self.isProbing = false
            if let error = error as? URLError, error.code == .cannotConnectToHost {
                self.startBackend(); return
            }
            if let response = response, response.statusCode == 200, let data = data,
               let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
               let found = BackendIdentity(object, port: self.options.port) {
                self.attach(found, object: object); return
            }
            if error == nil, response != nil {
                self.probeLegacy(); return
            }
            self.showError("无法确认本地端口是否空闲。请检查日志后重试；没有停止已有进程。")
        }
    }

    private func attach(_ found: BackendIdentity, object: [String: Any]) {
        if found.rootHash == rootHash, expectedVersion == nil || found.version == expectedVersion {
            ownership = .recovered; identity = found
            watchRecoveredProcess(found)
            status = (object["status"] as? [String: Any]).flatMap(BackendStatus.init)
            errorText = ""; lastResponse = Date(); updateMenu()
            log?.write("Reconnected to a matching Photo Quay desktop instance; no new backend started.")
            if options.openBrowser && !terminationPending { openConsole() }
        } else {
            ownership = .legacy; identity = nil; status = nil
            showError("已有 Photo Quay 使用其他资料库或版本。可打开现有控制台；请正常退出原入口后重试。")
        }
    }

    private func probeLegacy() {
        request("") { [weak self] data, response, _ in
            guard let self = self else { return }
            guard response?.statusCode == 200, let data = data,
                  String(decoding: data, as: UTF8.self).contains("name=\"photodock-token\"") else {
                self.showError("本地端口已由其他服务占用。请为 Photo Quay 选择其他端口或自行检查该服务；没有结束任何进程。")
                return
            }
            self.ownership = .legacy; self.identity = nil; self.status = nil
            self.errorText = "已有 Photo Quay 正在运行，由原来的入口管理。"
            self.updateMenu()
            if self.options.openBrowser { self.openConsole() }
        }
    }

    private func startBackend() {
        guard let root = dataRoot, process == nil, !starting, !terminationPending else { return }
        guard FileManager.default.isExecutableFile(atPath: options.python.path),
              FileManager.default.fileExists(atPath: options.backend.path) else {
            showError("应用运行组件不完整，请重新安装 Photo Quay。日志中可查看本机信息。")
            log?.write("Missing bundled Python or backend; no system Python or pip fallback attempted.")
            return
        }
        let child = Process(); let incoming = Pipe(); let outgoing = Pipe(); let stderr = Pipe()
        child.executableURL = options.python
        child.arguments = ["-E", "-s", "-B", options.backend.path, "--data", canonicalRootPath ?? root.path, "--port", String(options.port), "--desktop-control"] + (options.receive ? ["--receive"] : [])
        child.currentDirectoryURL = options.backend.deletingLastPathComponent()
        var environment = ProcessInfo.processInfo.environment
        for key in Array(environment.keys) where key.hasPrefix("DYLD_") ||
            ["PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONUSERBASE", "PYTHONINSPECT", "PYTHONBREAKPOINT"].contains(key) {
            environment.removeValue(forKey: key)
        }
        environment["PYTHONDONTWRITEBYTECODE"] = "1"; environment["PYTHONUNBUFFERED"] = "1"
        environment["PYTHONNOUSERSITE"] = "1"
        environment["PATH"] = options.python.deletingLastPathComponent().path + ":/usr/bin:/bin:/usr/sbin:/sbin"
        child.environment = environment; child.standardInput = incoming; child.standardOutput = outgoing; child.standardError = stderr
        let stdoutLines = OutputLines { [weak self] line in DispatchQueue.main.async { self?.handleOutput(line) } }
        let stderrLines = OutputLines { [weak self] line in DispatchQueue.main.async { self?.log?.write("backend: " + line) } }
        outgoing.fileHandleForReading.readabilityHandler = { handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil } else { stdoutLines.append(data) }
        }
        stderr.fileHandleForReading.readabilityHandler = { handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil } else { stderrLines.append(data) }
        }
        child.terminationHandler = { [weak self] process in
            DispatchQueue.main.async { self?.backendExited(process) }
        }
        process = child; input = incoming; output = outgoing; errors = stderr
        outputLines = stdoutLines; errorLines = stderrLines
        ownership = .child; starting = true; startDate = Date(); status = nil; identity = nil
        errorText = ""; stopRequested = false
        do { try child.run(); log?.write("Bundled backend started pid=\(child.processIdentifier). No camera discovery requested.") }
        catch { cleanupProcess(); showError("无法启动 Photo Quay：\(error.localizedDescription)") }
        updateMenu()
    }

    private func handleOutput(_ line: String) {
        let prefix = "PHOTODOCK_DESKTOP "
        guard line.hasPrefix(prefix) else { log?.write("backend: " + line); return }
        guard let data = String(line.dropFirst(prefix.count)).data(using: .utf8),
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
            showError("后台协议响应无效，请查看日志。"); return
        }
        guard let found = BackendIdentity(object, port: options.port),
              found.rootHash == rootHash, expectedVersion == nil || found.version == expectedVersion,
              let child = process, found.pid == Int(child.processIdentifier),
              identity == nil || identity?.instance == found.instance else {
            log?.write("Identity mismatch: expected_root_hash=\(rootHash ?? "none") received_root_hash=\(object["root_identity"] as? String ?? "invalid") expected_version=\(expectedVersion ?? "unspecified") received_version=\(object["version"] as? String ?? "invalid") expected_pid=\(process?.processIdentifier ?? 0) received_pid=\(object["pid"] as? Int ?? 0)")
            showError("后台身份或版本核对失败；未发出停止或重试命令。请查看日志。"); return
        }
        identity = found
        if let value = object["status"] as? [String: Any], let parsed = BackendStatus(value) {
            status = parsed; lastResponse = Date(); pendingCommand = false; errorText = ""
        }
        if object["event"] as? String == "ready" {
            starting = false; errorText = ""
            log?.write("Backend ready; identity and library hash verified.")
            if options.openBrowser && !terminationPending { openConsole() }
        }
        if object["accepted"] as? Bool == true { stopRequested = true; errorText = "" }
        if let stopID = lastStopID, object["id"] as? String == stopID {
            lastStopID = nil
            if object["error"] as? String == "busy" { stopRequested = false }
            else if object["accepted"] as? Bool != true {
                stopFailed("后台暂时无法安全退出。接收与处理保持运行，请查看日志后重试。")
                return
            }
        }
        updateMenu(); continueQuitIfPossible()
    }

    private func command(_ name: String) {
        guard let input = input, ownership == .child, process?.isRunning == true else { return }
        if name == "status", pendingCommand || stopRequested { return }
        if name == "stop", lastStopID != nil || stopRequested { return }
        commandCounter += 1
        let identifier = "native-\(commandCounter)"
        let value: [String: Any] = ["id": identifier, "command": name]
        if name == "stop" { lastStopID = identifier }
        do {
            var data = try JSONSerialization.data(withJSONObject: value); data.append(10)
            try input.fileHandleForWriting.write(contentsOf: data)
            pendingCommand = true; lastCommandSent = Date()
        } catch { lastStopID = nil; showError("与后台连接中断；后台可能仍在接收。请重试检查，程序不会强制结束它。") }
    }

    private func pollRecovered() {
        guard !isProbing else { return }; isProbing = true
        request("api/desktop/status") { [weak self] data, response, error in
            guard let self = self else { return }; self.isProbing = false
            guard error == nil, response?.statusCode == 200, let data = data,
                  let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                  let found = BackendIdentity(object, port: self.options.port),
                  found.instance == self.identity?.instance, found.rootHash == self.rootHash,
                  found.pid == self.identity?.pid, found.version == self.identity?.version,
                  let state = object["status"] as? [String: Any], let status = BackendStatus(state) else {
                if self.stopRequested && self.terminationPending {
                    self.errorText = ""; self.updateMenu(); return // Wait for observed process exit, not a failed HTTP poll.
                }
                self.showError("无法核对已有后台状态；它可能仍在运行。不会强制结束任何进程。")
                return
            }
            self.status = status; self.lastResponse = Date(); self.errorText = ""
            self.updateMenu(); self.continueQuitIfPossible()
        }
    }

    private func stopRecovered() {
        guard !isProbing, let identity = identity else { return }; isProbing = true
        // Token stays in this closure and is never persisted, displayed or logged.
        request("") { [weak self] data, response, _ in
            guard let self = self else { return }
            guard response?.statusCode == 200, let data = data,
                  let html = String(data: data, encoding: .utf8),
                  let expression = try? NSRegularExpression(pattern: #"<meta\s+name="photodock-token"\s+content="([A-Za-z0-9_-]+)"\s*/?>"#),
                  let match = expression.firstMatch(in: html, range: NSRange(html.startIndex..., in: html)),
                  let range = Range(match.range(at: 1), in: html) else {
                self.isProbing = false; self.showError("无法验证现有后台会话，请在控制台正常退出后重试。"); return
            }
            let token = String(html[range])
            let body = try? JSONSerialization.data(withJSONObject: ["expected_instance_id": identity.instance])
            self.request("api/desktop/stop", method: "POST", body: body, token: token) { [weak self] data, response, _ in
                guard let self = self else { return }; self.isProbing = false
                // The GET identity is verified before requesting this session's
                // token, and POST authenticates that token + expected instance.
                // This endpoint returns a stop result, not another identity.
                if let data = data, let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                   object["ok"] as? Bool == true,
                   object["accepted"] as? Bool == true, response?.statusCode == 200 {
                    self.stopRequested = true; self.errorText = ""; self.updateMenu()
                } else if response?.statusCode == 409, let data = data,
                          let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                          object["error"] as? String == "busy" {
                    self.stopRequested = false; self.updateMenu()
                } else { self.stopFailed("现有后台未接受安全退出请求；它保持运行，请查看日志后重试。") }
            }
        }
    }

    private func stopFailed(_ message: String) {
        stopRequested = false; lastStopID = nil
        if terminationPending {
            terminationPending = false
            NSApp.reply(toApplicationShouldTerminate: false)
        }
        showError(message)
    }

    private func watchRecoveredProcess(_ found: BackendIdentity) {
        recoveredExit?.cancel()
        let source = DispatchSource.makeProcessSource(identifier: pid_t(found.pid), eventMask: .exit, queue: .main)
        source.setEventHandler { [weak self] in
            guard let self = self, self.identity?.instance == found.instance else { return }
            self.recoveredExit?.cancel(); self.recoveredExit = nil
            if self.terminationPending { NSApp.reply(toApplicationShouldTerminate: true) }
            else {
                self.ownership = .none; self.identity = nil; self.status = nil
                self.showError("后台已退出，可点击重试启动。")
            }
        }
        recoveredExit = source; source.resume()
    }

    private func tick() {
        if ownership == .child, process?.isRunning == true {
            if starting, let began = startDate, Date().timeIntervalSince(began) > 30 {
                showError("后台启动尚未完成。可查看日志，或稍后重试检查；不会启动第二个后台。")
            }
            if !pendingCommand { command("status") }
            else if !stopRequested && Date().timeIntervalSince(lastCommandSent) > 6 {
                let message = "后台尚未响应。请查看日志；不会重复启动或强制停止后台。"
                if errorText != message { showError(message) }
            }
        } else if ownership == .recovered { pollRecovered() }
        continueQuitIfPossible(); updateMenu()
    }

    private func continueQuitIfPossible() {
        guard terminationPending, !stopRequested else { return }
        guard ownership == .child || ownership == .recovered else { NSApp.reply(toApplicationShouldTerminate: true); return }
        if status?.canStop == true {
            if ownership == .child { command("stop") } else { stopRecovered() }
        }
    }

    private func backendExited(_ child: Process) {
        guard process === child else { return }
        let code = child.terminationStatus
        log?.write("Backend exited status=\(code); no forced termination used.")
        cleanupProcess()
        // The real owned process has exited. A previous Quit request no longer
        // depends on receiving a stop acknowledgement (it may have exited from
        // another authenticated desktop controller or lost its final pipe line).
        if terminationPending { NSApp.reply(toApplicationShouldTerminate: true) }
        else { showError(code == 0 ? "后台已停止，可点击重试启动。" : "后台异常退出（\(code)），请查看日志后重试。") }
    }

    private func cleanupProcess() {
        output?.fileHandleForReading.readabilityHandler = nil
        errors?.fileHandleForReading.readabilityHandler = nil
        try? input?.fileHandleForWriting.close()
        try? output?.fileHandleForReading.close()
        try? errors?.fileHandleForReading.close()
        process = nil; input = nil; output = nil; errors = nil
        outputLines = nil; errorLines = nil; identity = nil; status = nil
        starting = false; pendingCommand = false; lastStopID = nil; ownership = .none
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if ownership == .none || ownership == .legacy { return .terminateNow }
        terminationPending = true; updateMenu()
        continueQuitIfPossible()
        return .terminateLater
    }
    func applicationWillTerminate(_ notification: Notification) {
        timer?.invalidate(); recoveredExit?.cancel(); hostLock.release()
        log?.write("Menu-bar host exited. External/unknown services were not stopped.")
        // In a crash/OS termination EOF intentionally leaves the backend alive.
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool { openConsole(); return false }
    func menuWillOpen(_ menu: NSMenu) { updateMenu() }

    private func updateMenu() {
        let state: String
        if terminationPending {
            state = stopRequested ? "正在安全退出…" : "等待接收与处理结束后退出…"
            detail.title = status?.busy == true ? "请先在控制台结束传输／暂停导入任务" : "正在核对后台是否空闲"
        } else if !errorText.isEmpty {
            state = errorText
            detail.title = ownership == .legacy ? "由现有入口管理；菜单栏不会结束它" : "打开日志查看详情，或点击重试"
        } else if starting || isProbing {
            state = "正在启动 Photo Quay…"; detail.title = "网页关闭后，后台仍会继续运行"
        } else if let status = status {
            state = status.phase != "running" ? "后台正在收尾…" : status.receiving ? "无线接收已开启" : "无线接收已暂停"
            detail.title = status.storageAttention ? "存储需要处理，请打开控制台" : "连接 \(status.clients) · 传输 \(status.transfers) · 合成 \(status.compositions) · 导入 \(status.imports)"
        } else if dataRoot == nil {
            state = "尚未选择资料库"; detail.title = "请选择已有资料库或新建独立资料库"
        } else { state = "后台尚未启动"; detail.title = "点击重试启动" }
        headline.title = state
        openItem.isEnabled = ownership != .none || identity != nil
        retryItem.title = process?.isRunning == true ? "重新检查状态" : "重试连接／启动"
        retryItem.isEnabled = !isProbing && !terminationPending
        chooseItem.isEnabled = process == nil && ownership == .none && !isProbing
        cancelQuitItem.isHidden = !terminationPending || stopRequested
        quitItem.isEnabled = !terminationPending
        statusItem.button?.toolTip = state
        statusItem.button?.image = NSImage(systemSymbolName: errorText.isEmpty ? "camera.aperture" : "exclamationmark.circle", accessibilityDescription: "Photo Quay：" + state)
        statusItem.button?.image?.isTemplate = true
        switch SMAppService.mainApp.status {
        case .enabled: loginItem.state = .on; loginItem.title = "登录时启动"
        case .requiresApproval: loginItem.state = .mixed; loginItem.title = "登录时启动（等待系统允许）"
        case .notRegistered: loginItem.state = .off; loginItem.title = "登录时启动"
        case .notFound: loginItem.state = .off; loginItem.title = "登录时启动（请先安装应用）"
        @unknown default: loginItem.state = .off; loginItem.title = "登录时启动（状态未知）"
        }
        loginItem.isEnabled = !options.explicitDataRoot && !terminationPending
        if state != lastLoggedState { log?.write("State: " + state); lastLoggedState = state }
    }

    private func showError(_ text: String, alert: Bool = false) {
        errorText = text; log?.write("Error: " + text); updateMenu()
        if alert {
            let dialog = NSAlert(); dialog.messageText = "Photo Quay"; dialog.informativeText = text
            dialog.addButton(withTitle: "好"); NSApp.activate(ignoringOtherApps: true); dialog.runModal()
        }
    }
    @objc private func openConsole() {
        if consoleWindow == nil {
            consoleWindow = ConsoleWindowController(console: console, onClose: { NSApp.setActivationPolicy(.accessory) })
            setupMainMenu()
            NSApp.applicationIconImage = Self.dockIcon()
        }
        NSApp.setActivationPolicy(.regular)
        consoleWindow?.show()
    }
    // Drawn at runtime so the Dock shows a real icon without a bundled .icns.
    private static func dockIcon() -> NSImage {
        NSImage(size: NSSize(width: 512, height: 512), flipped: false) { rect in
            let tile = rect.insetBy(dx: 50, dy: 50)
            let path = NSBezierPath(roundedRect: tile, xRadius: 92, yRadius: 92)
            NSGraphicsContext.saveGraphicsState()
            let shadow = NSShadow(); shadow.shadowBlurRadius = 18; shadow.shadowOffset = NSSize(width: 0, height: -8)
            shadow.shadowColor = NSColor.black.withAlphaComponent(0.3); shadow.set()
            NSGradient(starting: NSColor(calibratedRed: 0.29, green: 0.62, blue: 1, alpha: 1),
                       ending: NSColor(calibratedRed: 0.0, green: 0.36, blue: 0.86, alpha: 1))?.draw(in: path, angle: -90)
            NSGraphicsContext.restoreGraphicsState()
            let config = NSImage.SymbolConfiguration(pointSize: 230, weight: .medium)
                .applying(NSImage.SymbolConfiguration(paletteColors: [.white]))
            if let symbol = NSImage(systemSymbolName: "camera.aperture", accessibilityDescription: nil)?.withSymbolConfiguration(config) {
                let size = symbol.size
                symbol.draw(in: NSRect(x: rect.midX - size.width / 2, y: rect.midY - size.height / 2, width: size.width, height: size.height))
            }
            return true
        }
    }
    @objc private func openInBrowser() { _ = NSWorkspace.shared.open(console) }
    @objc private func reloadConsole() { consoleWindow?.reload() }
    private func setupMainMenu() {
        let main = NSMenu()
        func submenu(_ title: String, _ items: [NSMenuItem]) {
            let holder = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            let sub = NSMenu(title: title); items.forEach(sub.addItem); holder.submenu = sub; main.addItem(holder)
        }
        func item(_ title: String, _ action: Selector?, _ key: String, _ modifiers: NSEvent.ModifierFlags = .command, target: AnyObject? = nil) -> NSMenuItem {
            let entry = NSMenuItem(title: title, action: action, keyEquivalent: key)
            entry.keyEquivalentModifierMask = modifiers; entry.target = target; return entry
        }
        submenu("Photo Quay", [
            item("关于 Photo Quay", #selector(NSApplication.orderFrontStandardAboutPanel(_:)), ""),
            .separator(),
            item("隐藏 Photo Quay", #selector(NSApplication.hide(_:)), "h"),
            item("隐藏其他", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option]),
            item("全部显示", #selector(NSApplication.unhideAllApplications(_:)), ""),
            .separator(),
            item("退出 Photo Quay", #selector(requestQuit), "q", target: self),
        ])
        submenu("编辑", [
            item("撤销", Selector(("undo:")), "z"),
            item("重做", Selector(("redo:")), "z", [.command, .shift]),
            .separator(),
            item("剪切", #selector(NSText.cut(_:)), "x"),
            item("拷贝", #selector(NSText.copy(_:)), "c"),
            item("粘贴", #selector(NSText.paste(_:)), "v"),
            item("全选", #selector(NSText.selectAll(_:)), "a"),
        ])
        submenu("显示", [
            item("重新载入", #selector(reloadConsole), "r", target: self),
            item("在浏览器中打开", #selector(openInBrowser), "", target: self),
            .separator(),
            item("进入全屏幕", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control]),
        ])
        let window = [
            item("最小化", #selector(NSWindow.performMiniaturize(_:)), "m"),
            item("缩放", #selector(NSWindow.performZoom(_:)), ""),
            .separator(),
            item("关闭窗口", #selector(NSWindow.performClose(_:)), "w"),
        ]
        submenu("窗口", window)
        NSApp.mainMenu = main
        NSApp.windowsMenu = main.items.last?.submenu
    }
    @objc private func openLogs() {
        if let file = log?.url { NSWorkspace.shared.activateFileViewerSelecting([file]) }
    }
    @objc private func retry() {
        errorText = ""
        if process?.isRunning == true {
            if pendingCommand { showError("后台仍在等待响应，请查看日志；不会积压命令或重复启动。") }
            else { command("status") }
            return
        }
        ownership = .none; identity = nil; status = nil
        if dataRoot == nil { chooseLibrary(); if dataRoot != nil { initializeLibrary() } }
        else { probeAndStart() }
    }
    @objc private func selectLibrary() {
        guard process == nil, ownership == .none else { return }
        hostLock.release(); dataRoot = nil; canonicalRootPath = nil; chooseLibrary()
        if dataRoot != nil { initializeLibrary() }; updateMenu()
    }
    @objc private func requestQuit() { NSApp.terminate(nil) }
    @objc private func cancelQuit() {
        guard terminationPending, !stopRequested else { return }
        terminationPending = false; NSApp.reply(toApplicationShouldTerminate: false); updateMenu()
    }
    @objc private func reopenNotification(_ notification: Notification) {
        if notification.object as? String == rootHash { openConsole() }
    }
    @objc private func toggleLogin() {
        guard !options.explicitDataRoot else { return }
        do {
            switch SMAppService.mainApp.status {
            case .enabled, .requiresApproval: try SMAppService.mainApp.unregister()
            default: try SMAppService.mainApp.register()
            }
            updateMenu()
            if SMAppService.mainApp.status == .requiresApproval {
                showError("登录启动等待系统允许。请在“管理登录启动”中确认。", alert: true)
            }
        } catch { showError("未能更改登录启动：\(error.localizedDescription)", alert: true) }
    }
    @objc private func openLoginSettings() { SMAppService.openSystemSettingsLoginItems() }
}

// The console in its own Mac window: the same local page, shown in WebKit with
// native window chrome. Pages outside the local console open in the browser.
@MainActor private final class ConsoleWindowController: NSObject, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    private let console: URL
    private let onClose: () -> Void
    private let window: NSWindow
    private let webView: WKWebView
    private var loaded = false

    init(console: URL, onClose: @escaping () -> Void) {
        self.console = console; self.onClose = onClose
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        configuration.preferences.setValue(true, forKey: "developerExtrasEnabled")
        // Lets the page leave room for the traffic lights; user scripts are not subject to the page CSP.
        configuration.userContentController.addUserScript(WKUserScript(
            source: "document.documentElement.classList.add('native-window')",
            injectionTime: .atDocumentStart, forMainFrameOnly: true))
        webView = WKWebView(frame: .zero, configuration: configuration)
        webView.setValue(false, forKey: "drawsBackground")
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1360, height: 860),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        super.init()
        window.title = "Photo Quay"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.isReleasedWhenClosed = false
        window.minSize = NSSize(width: 980, height: 640)
        window.tabbingMode = .disallowed
        window.delegate = self
        let effect = NSVisualEffectView()
        effect.material = .underWindowBackground; effect.blendingMode = .behindWindow; effect.state = .followsWindowActiveState
        window.contentView = effect
        webView.translatesAutoresizingMaskIntoConstraints = false
        webView.navigationDelegate = self; webView.uiDelegate = self
        webView.allowsMagnification = false
        effect.addSubview(webView)
        let drag = WindowDragStrip()
        drag.translatesAutoresizingMaskIntoConstraints = false
        effect.addSubview(drag)
        NSLayoutConstraint.activate([
            webView.leadingAnchor.constraint(equalTo: effect.leadingAnchor),
            webView.trailingAnchor.constraint(equalTo: effect.trailingAnchor),
            webView.topAnchor.constraint(equalTo: effect.topAnchor),
            webView.bottomAnchor.constraint(equalTo: effect.bottomAnchor),
            drag.leadingAnchor.constraint(equalTo: effect.leadingAnchor, constant: 90),
            drag.trailingAnchor.constraint(equalTo: effect.trailingAnchor),
            drag.topAnchor.constraint(equalTo: effect.topAnchor),
            drag.heightAnchor.constraint(equalToConstant: 14),
        ])
        if !window.setFrameUsingName("PhotoDockConsole") { window.center() }
        window.setFrameAutosaveName("PhotoDockConsole")
    }

    func show() {
        if !loaded { loaded = true; webView.load(URLRequest(url: console)) }
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
    }
    func reload() { if loaded { webView.reload() } else { show() } }
    func windowWillClose(_ notification: Notification) { onClose() }

    private func isConsole(_ url: URL?) -> Bool {
        guard let url = url else { return false }
        if url.scheme == "blob" || url.scheme == "about" || url.scheme == "data" { return true }
        return url.host == console.host && url.port == console.port
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, preferences: WKWebpagePreferences,
                 decisionHandler: @escaping @MainActor (WKNavigationActionPolicy, WKWebpagePreferences) -> Void) {
        if navigationAction.shouldPerformDownload { decisionHandler(.download, preferences); return }
        if !isConsole(navigationAction.request.url) {
            if let url = navigationAction.request.url { NSWorkspace.shared.open(url) }
            decisionHandler(.cancel, preferences); return
        }
        decisionHandler(.allow, preferences)
    }
    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping @MainActor (WKNavigationResponsePolicy) -> Void) {
        let disposition = (navigationResponse.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition") ?? ""
        decisionHandler(!navigationResponse.canShowMIMEType || disposition.lowercased().hasPrefix("attachment") ? .download : .allow)
    }
    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { download.delegate = self }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { showLoadError(error) }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { showLoadError(error) }
    private func showLoadError(_ error: Error) {
        if (error as NSError).code == NSURLErrorCancelled { return }
        let alert = NSAlert(); alert.messageText = "无法打开 Photo Quay 控制台"
        alert.informativeText = error.localizedDescription + "\n后台可能仍在启动，可以在“显示”菜单中重新载入。"
        alert.beginSheetModal(for: window)
    }

    // target=_blank / window.open: local pages stay here, others go to the browser.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url {
            if isConsole(url) { webView.load(navigationAction.request) } else { NSWorkspace.shared.open(url) }
        }
        return nil
    }
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping @MainActor ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.canChooseFiles = true
        panel.beginSheetModal(for: window) { response in completionHandler(response == .OK ? panel.urls : nil) }
    }
    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping @MainActor () -> Void) {
        let alert = NSAlert(); alert.messageText = "Photo Quay"; alert.informativeText = message; alert.addButton(withTitle: "好")
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }
    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping @MainActor (Bool) -> Void) {
        let alert = NSAlert(); alert.messageText = "Photo Quay"; alert.informativeText = message
        alert.addButton(withTitle: "好"); alert.addButton(withTitle: "取消")
        alert.beginSheetModal(for: window) { completionHandler($0 == .alertFirstButtonReturn) }
    }
    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping @MainActor (String?) -> Void) {
        let alert = NSAlert(); alert.messageText = "Photo Quay"; alert.informativeText = prompt
        let field = NSTextField(string: defaultText ?? ""); field.frame = NSRect(x: 0, y: 0, width: 280, height: 24)
        alert.accessoryView = field; alert.addButton(withTitle: "好"); alert.addButton(withTitle: "取消")
        alert.beginSheetModal(for: window) { completionHandler($0 == .alertFirstButtonReturn ? field.stringValue : nil) }
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String,
                  completionHandler: @escaping @MainActor (URL?) -> Void) {
        let panel = NSSavePanel(); panel.nameFieldStringValue = suggestedFilename
        panel.beginSheetModal(for: window) { result in
            guard result == .OK, let url = panel.url else { completionHandler(nil); return }
            try? FileManager.default.removeItem(at: url)  // the user confirmed replacing it in the save panel
            completionHandler(url)
        }
    }
    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        let alert = NSAlert(); alert.messageText = "下载未完成"; alert.informativeText = error.localizedDescription
        alert.beginSheetModal(for: window)
    }
}

// A thin strip above the page's toolbar that drags the window like a title bar.
private final class WindowDragStrip: NSView {
    override var mouseDownCanMoveWindow: Bool { true }
    override func mouseDown(with event: NSEvent) {
        if event.clickCount == 2 { window?.performZoom(nil) } else { window?.performDrag(with: event) }
    }
}

@main private struct PhotoDockApplication {
    @MainActor static func main() {
        signal(SIGPIPE, SIG_IGN)
        do {
            let options = try LaunchOptions(arguments: Array(CommandLine.arguments.dropFirst()), bundle: .main)
            if options.printConfiguration {
                let canonical = options.dataRoot.flatMap(realDirectoryPath)
                let identity = canonical.map { SHA256.hash(data: Data($0.utf8)).map { String(format: "%02x", $0) }.joined() }
                let value: [String: Any] = ["protocol": 1, "python": options.python.path,
                    "backend": options.backend.path, "data_root": canonical ?? options.dataRoot?.path ?? NSNull(),
                    "root_identity": identity ?? NSNull(),
                    "bundle_backend_version": Bundle.main.object(forInfoDictionaryKey: "PhotoDockBackendVersion") as? String ?? NSNull(),
                    "http_port": options.port, "receive": options.receive,
                    "login_item_status": SMAppService.mainApp.status.rawValue,
                    "login_registration_changed": false, "launches_backend": false]
                let data = try JSONSerialization.data(withJSONObject: value, options: [.prettyPrinted, .sortedKeys])
                print(String(decoding: data, as: UTF8.self)); return
            }
            let app = NSApplication.shared
            let delegate = PhotoDockDelegate(options: options)
            app.delegate = delegate
            withExtendedLifetime(delegate) { app.run() }
        } catch {
            FileHandle.standardError.write(Data(("Photo Quay：\(error.localizedDescription)\n").utf8)); exit(2)
        }
    }
}
