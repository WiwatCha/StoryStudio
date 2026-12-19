// Story Studio launcher: starts the local server from inside the app, shows it in a window, stops it on quit.
// Everything stays on this Mac: the server listens on 127.0.0.1 only.
import AppKit
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    var window: NSWindow!
    var web: WKWebView!
    var server: Process?
    var port = 8795
    var awake: NSObjectProtocol?
    let res = Bundle.main.resourceURL!
    let home = ProcessInfo.processInfo.environment["STUDIO_HOME"].map { URL(fileURLWithPath: $0) }
        ?? FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("Story Studio")
    var term: DispatchSourceSignal?

    func applicationDidFinishLaunching(_ n: Notification) {
        buildMenu()
        signal(SIGTERM, SIG_IGN)  // a TERM (logout, kill) quits through applicationWillTerminate, which stops the server
        term = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
        term?.setEventHandler { NSApp.terminate(nil) }
        term?.resume()
        let cfg = WKWebViewConfiguration()
        cfg.preferences.setValue(true, forKey: "developerExtrasEnabled")
        web = WKWebView(frame: .zero, configuration: cfg)
        web.navigationDelegate = self
        web.uiDelegate = self
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1440, height: 920),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Story Studio"
        window.contentView = web
        window.setFrameAutosaveName("StoryStudioMain")
        window.center()
        window.makeKeyAndOrderFront(nil)
        web.loadHTMLString(page("กำลังเปิด Story Studio…"), baseURL: nil)
        // keep the Mac awake while a model is drawing (the old start.command used caffeinate)
        awake = ProcessInfo.processInfo.beginActivity(options: [.idleSystemSleepDisabled], reason: "Story Studio is running")
        startServer()
    }

    func page(_ text: String) -> String {
        "<html><body style='font:16px -apple-system;display:grid;place-items:center;height:90vh;color:#555;background:#f6f3ee'>\(text)</body></html>"
    }

    func freePort(from start: Int) -> Int {
        for p in start..<(start + 50) {
            let s = socket(AF_INET, SOCK_STREAM, 0); defer { Darwin.close(s) }
            var a = sockaddr_in(); a.sin_family = sa_family_t(AF_INET); a.sin_port = in_port_t(UInt16(p).bigEndian)
            a.sin_addr.s_addr = inet_addr("127.0.0.1")
            let ok = withUnsafePointer(to: &a) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                Darwin.bind(s, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) } } == 0
            if ok { return p }
        }
        return start
    }

    func startServer() {
        try? FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
        port = freePort(from: 8795)
        let p = Process()
        p.executableURL = res.appendingPathComponent("python/bin/python3")
        p.arguments = ["-m", "uvicorn", "--factory", "studio.app:create_default", "--host", "127.0.0.1",
                       "--port", String(port), "--app-dir", res.appendingPathComponent("app/backend").path]
        var env = ProcessInfo.processInfo.environment
        env["STUDIO_HOME"] = home.path
        env["STUDIO_PARENT_PID"] = String(getpid())  // the server stops itself if this app is gone
        env["STUDIO_FFMPEG"] = res.appendingPathComponent("bin/ffmpeg").path
        env["STUDIO_UV"] = res.appendingPathComponent("bin/uv").path
        env["PYTHONPATH"] = res.appendingPathComponent("site").path
        env["PYTHONNOUSERSITE"] = "1"
        env["PATH"] = res.appendingPathComponent("bin").path + ":/usr/bin:/bin:/usr/sbin:/sbin"
        p.environment = env
        let logs = home.appendingPathComponent("logs")
        try? FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
        let log = logs.appendingPathComponent("server.log")
        FileManager.default.createFile(atPath: log.path, contents: nil)
        if let h = try? FileHandle(forWritingTo: log) { p.standardOutput = h; p.standardError = h }
        p.terminationHandler = { [weak self] proc in
            DispatchQueue.main.async {
                guard let self, self.server != nil else { return }  // nil: we asked it to stop
                self.server = nil
                let last = ((try? String(contentsOf: log, encoding: .utf8)) ?? "").split(separator: "\n").last.map(String.init) ?? ""
                let text = proc.terminationStatus == 3 ? last  // another server holds the stories: say which and how
                    : "เซิร์ฟเวอร์หยุดทำงาน (รหัส \(proc.terminationStatus)) ดูรายละเอียดที่ \(log.path) แล้วเปิดแอปใหม่"
                self.web.loadHTMLString(self.page(text), baseURL: nil)
            }
        }
        do { try p.run() } catch {
            web.loadHTMLString(page("เปิดเซิร์ฟเวอร์ไม่ได้: \(error.localizedDescription)"), baseURL: nil); return
        }
        server = p
        waitReady(tries: 240)
    }

    func waitReady(tries: Int) {
        let url = URL(string: "http://127.0.0.1:\(port)/api/meta")!
        URLSession.shared.dataTask(with: url) { [weak self] data, _, _ in
            guard let self else { return }
            DispatchQueue.main.async {
                if let d = data, String(decoding: d, as: UTF8.self).contains("sizes") {
                    self.web.load(URLRequest(url: URL(string: "http://127.0.0.1:\(self.port)/")!))
                } else if tries > 0, self.server != nil {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { self.waitReady(tries: tries - 1) }
                } else if self.server != nil {
                    self.web.loadHTMLString(self.page("เซิร์ฟเวอร์ไม่ตอบ ลองปิดแล้วเปิดแอปใหม่"), baseURL: nil)
                }
            }
        }.resume()
    }

    // Links to other sites (licences, Hugging Face) open in the user's browser; downloads of exports too.
    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let u = a.request.url, let host = u.host, host != "127.0.0.1", u.scheme?.hasPrefix("http") == true {
            NSWorkspace.shared.open(u); decisionHandler(.cancel); return
        }
        if a.shouldPerformDownload || a.navigationType == .linkActivated && a.request.url?.path.hasPrefix("/files/") == true {
            if let u = a.request.url { NSWorkspace.shared.open(u) }
            decisionHandler(.cancel); return
        }
        decisionHandler(.allow)
    }

    func webView(_ w: WKWebView, createWebViewWith c: WKWebViewConfiguration, for a: WKNavigationAction, windowFeatures f: WKWindowFeatures) -> WKWebView? {
        if let u = a.request.url { NSWorkspace.shared.open(u) }  // target=_blank
        return nil
    }

    func webView(_ w: WKWebView, runOpenPanelWith p: WKOpenPanelParameters, initiatedByFrame f: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel(); panel.allowsMultipleSelection = p.allowsMultipleSelection
        panel.begin { completionHandler($0 == .OK ? panel.urls : nil) }
    }

    func webView(_ w: WKWebView, runJavaScriptConfirmPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let a = NSAlert(); a.messageText = m; a.addButton(withTitle: "ตกลง"); a.addButton(withTitle: "ยกเลิก")
        completionHandler(a.runModal() == .alertFirstButtonReturn)
    }

    func webView(_ w: WKWebView, runJavaScriptAlertPanelWithMessage m: String, initiatedByFrame f: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let a = NSAlert(); a.messageText = m; a.runModal(); completionHandler()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ s: NSApplication) -> Bool { true }

    func applicationWillTerminate(_ n: Notification) {
        // TERM lets the server put a running job back in the queue and stop its model cleanly
        guard let p = server else { return }
        server = nil
        p.terminate()
        let deadline = Date().addingTimeInterval(15)
        while p.isRunning && Date() < deadline { RunLoop.current.run(until: Date().addingTimeInterval(0.1)) }
        if p.isRunning { kill(p.processIdentifier, SIGKILL) }
        if let a = awake { ProcessInfo.processInfo.endActivity(a) }
    }

    func buildMenu() {
        let main = NSMenu()
        let app = NSMenuItem(); main.addItem(app)
        let am = NSMenu()
        am.addItem(withTitle: "เปิดโฟลเดอร์ข้อมูล", action: #selector(openData), keyEquivalent: "")
        am.addItem(.separator())
        am.addItem(withTitle: "ออกจาก Story Studio", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        app.submenu = am
        let edit = NSMenuItem(); main.addItem(edit)
        let em = NSMenu(title: "แก้ไข")
        em.addItem(withTitle: "เลิกทำ", action: Selector(("undo:")), keyEquivalent: "z")
        em.addItem(withTitle: "ตัด", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        em.addItem(withTitle: "คัดลอก", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        em.addItem(withTitle: "วาง", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        em.addItem(withTitle: "เลือกทั้งหมด", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        edit.submenu = em
        let view = NSMenuItem(); main.addItem(view)
        let vm = NSMenu(title: "มุมมอง")
        vm.addItem(withTitle: "โหลดใหม่", action: #selector(reload), keyEquivalent: "r")
        view.submenu = vm
        NSApp.mainMenu = main
    }

    @objc func reload() { web.reload() }
    @objc func openData() { NSWorkspace.shared.open(home) }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.activate(ignoringOtherApps: true)
app.run()
