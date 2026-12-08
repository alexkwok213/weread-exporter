import SwiftUI
import AppKit

struct WeReadGroup: Decodable, Identifiable {
    var id: String
    var name: String
}

struct Book: Identifiable, Decodable {
    var id: String
    var title: String
    var author: String
    var ready: Bool
    var status: String
    var downloaded: Int
    var expected: Int
    var fingerprint: String
    var exported: Bool
    var epub: String
    var shelf_group: WeReadGroup? = nil
    var source_cached: Bool? = nil
    var export_path: String? = nil
    var cached_at: Double? = nil
    var exported_at: Double? = nil
    var exportFile: String { export_path ?? epub }
}
struct WorkerResponse: Decodable {
    var ok: Bool
    var error: String?
    var kind: String?
    var books: [Book]?
    var skipped: Bool?
    var result: ExportResult?
    var warnings: [String]? = nil
}
struct ExportResult: Decodable {
    var title: String
    var epub: String
    var export_path: String? = nil
    var exported_at: Double? = nil
    var warning: String? = nil
}

enum ExportFormat: String, CaseIterable, Identifiable {
    case epub, markdown, txt, pdf
    var id: String { rawValue }
    var label: String { self == .markdown ? "Markdown（含配图）" : rawValue.uppercased() }
}

enum LibraryFilter: String, CaseIterable, Identifiable {
    case all = "全部", pending = "待导出", waiting = "未就绪", exported = "已导出", failed = "导出失败"
    var id: String { rawValue }
    var icon: String {
        switch self {
        case .all: return "books.vertical"
        case .pending: return "tray.and.arrow.up"
        case .waiting: return "clock"
        case .exported: return "checkmark.circle"
        case .failed: return "exclamationmark.circle"
        }
    }
    func contains(_ book: Book, failed: Set<String>) -> Bool {
        switch self {
        case .all: return true
        case .exported: return book.exported
        case .failed: return !book.exported && failed.contains(book.id)
        case .pending: return !book.exported && book.ready && !failed.contains(book.id)
        case .waiting: return !book.exported && !book.ready && !failed.contains(book.id)
        }
    }
}
enum LibrarySort: String, CaseIterable, Identifiable {
    case pendingFirst = "未导出优先", title = "书名排序", newestCached = "本机加入", recentExport = "最近导出"
    var id: String { rawValue }
}
struct LibraryQuery {
    static func books(_ books: [Book], filter: LibraryFilter, search: String,
                      sort: LibrarySort, failed: Set<String>, groupID: String? = nil) -> [Book] {
        let terms = search.split(whereSeparator: { $0.isWhitespace }).map(String.init)
        return books.filter { book in
            (groupID == nil || book.shelf_group?.id == groupID)
                && filter.contains(book, failed: failed) && terms.allSatisfy {
                (book.title + " " + book.author).localizedStandardContains($0)
            }
        }.sorted { a, b in
            func priority(_ book: Book) -> Int {
                if book.exported { return 3 }
                if failed.contains(book.id) { return 1 }
                return book.ready ? 0 : 2
            }
            if sort == .pendingFirst, priority(a) != priority(b) { return priority(a) < priority(b) }
            if sort == .newestCached, (a.cached_at ?? 0) != (b.cached_at ?? 0) {
                return (a.cached_at ?? 0) > (b.cached_at ?? 0)
            }
            if sort == .recentExport {
                if a.exported != b.exported { return a.exported }
                if (a.exported_at ?? 0) != (b.exported_at ?? 0) { return (a.exported_at ?? 0) > (b.exported_at ?? 0) }
            }
            let order = a.title.localizedStandardCompare(b.title)
            return order == .orderedSame ? a.id < b.id : order == .orderedAscending
        }
    }
}
struct BookFailure: Codable {
    var fingerprint: String
    var message: String
}

struct MacRelease: Decodable {
    struct Asset: Decodable { let name: String }
    let tag_name: String
    let draft: Bool
    let prerelease: Bool
    let assets: [Asset]

    static let project = "https://github.com/alexkwok213/weread-exporter"
    static let current = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0.0.0"

    static func latest(from data: Data) throws -> String? {
        try JSONDecoder().decode([Self].self, from: data).compactMap { release -> String? in
            guard !release.draft, !release.prerelease, release.tag_name.hasPrefix("v") else { return nil }
            let version = String(release.tag_name.dropFirst())
            let parts = version.split(separator: ".", omittingEmptySubsequences: false)
            guard parts.count == 3, parts.allSatisfy({ Int($0) != nil }),
                  release.assets.contains(where: { $0.name == "WeReadExporter-\(version)-macOS-arm64.dmg" })
            else { return nil }
            return version
        }.max { $0.compare($1, options: .numeric) == .orderedAscending }
    }
}

@MainActor
final class ExportModel: ObservableObject {
    @Published var books: [Book] = []
    @Published var busy = false
    @Published var message = "正在读取本机下载…"
    @Published var error = ""
    @Published var permissionNeeded = false
    @Published var auto: Bool {
        didSet {
            preferences.set(auto, forKey: "autoExport")
            guard auto != oldValue else { return }
            resetAutoTracking()
            if !auto && automaticBatch { stopBatch() }
        }
    }
    @Published var output: String
    @Published private(set) var outputFormat: ExportFormat
    @Published private(set) var cacheDataDirectory: String?
    @Published var updateMessage = ""
    @Published var newestVersion: String?
    @Published var showingUpdate = false
    @Published var checkingUpdate = false
    @Published var lastChecked = ""
    @Published var failures: [String: BookFailure] = [:]
    @Published var exportingBookIDs: Set<String> = []
    private var activeRequests = 0
    private let preferences: UserDefaults
    @Published var maxConcurrentExports: Int {
        didSet {
            let limit = min(8, max(1, maxConcurrentExports))
            if maxConcurrentExports != limit { maxConcurrentExports = limit }
            preferences.set(limit, forKey: "maxConcurrentExports")
            if batchRunning { advanceQueue() }
        }
    }
    private var batchStopped = false
    private var automaticBatch = false
    @Published var batchTotal = 0
    @Published var batchCompleted = 0
    @Published var batchRunning = false
    private var queue: [Book] = []
    private var batchFailed = 0
    private var failureKey: String {
        outputFormat == .epub ? "bookFailures|" + output : "bookFailures|\(outputFormat.rawValue)|" + output
    }
    var failedIDs: Set<String> { Set(failures.keys) }
    private var previousReady: [String: String]?
    private var autoCandidates: Set<String> = []
    private var retryAfter: [String: Date] = [:]
    private var timer: Timer?
    private var started = false

    init(preferences: UserDefaults = .standard) {
        self.preferences = preferences
        let savedLimit = preferences.object(forKey: "maxConcurrentExports") as? Int ?? 3
        maxConcurrentExports = min(8, max(1, savedLimit))
        auto = preferences.bool(forKey: "autoExport")
        output = preferences.string(forKey: "outputDirectory") ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Downloads/微信读书导出").path
        outputFormat = ExportFormat(rawValue: preferences.string(forKey: "exportFormat") ?? "") ?? .epub
        cacheDataDirectory = preferences.string(forKey: "cacheDataDirectory")
        loadFailures()
    }
    func loadFailures() {
        failures = preferences.data(forKey: failureKey).flatMap {
            try? JSONDecoder().decode([String: BookFailure].self, from: $0)
        } ?? [:]
    }
    func saveFailures() {
        #if DEBUG
        if fixtureMode { return }
        #endif
        preferences.set(try? JSONEncoder().encode(failures), forKey: failureKey)
    }
    #if DEBUG
    var fixtureMode: Bool {
        ProcessInfo.processInfo.arguments.contains("--ui-fixture") || Bundle.main.bundleIdentifier == "io.github.alexkwok213.WeReadExporter.UITest"
    }
    var fixtureResponse: ((String, String?) -> WorkerResponse)?
    var fixtureBooks: [Book] {
        (1...300).map { n in
            Book(id: "fixture:\(n)", title: String(format: "测试书籍 %03d", n), author: "作者 \(n % 12)",
                 ready: n % 4 != 1, status: n % 4 == 2 ? "已导出" : (n % 4 == 1 ? "正文下载未完成" : "下载完成，可导出"),
                 downloaded: n % 4 == 1 ? 12 : 28, expected: 28, fingerprint: "fixture", exported: n % 4 == 2, epub: "")
        }
    }
    #endif
    func start() {
        guard !started else { return }; started = true
        #if DEBUG
        if fixtureMode {
            books = fixtureBooks
            failures = Dictionary(uniqueKeysWithValues: books.filter { Int($0.id.split(separator: ":").last!)! % 4 == 3 }.map {
                ($0.id, BookFailure(fingerprint: "fixture", message: "测试：配图下载失败，请重试"))
            })
            message = "界面测试 · 300 本模拟书籍"; return
        }
        #endif
        restoreHistoryAndRefresh()
        timer = Timer.scheduledTimer(withTimeInterval: 15, repeats: true) { [weak self] _ in
            Task { @MainActor in if let s = self, s.auto { s.refresh() } }
        }
    }
    func perform(action: String, identity: String? = nil, completion: @escaping (WorkerResponse) -> Void) {
        activeRequests += 1; busy = true
        #if DEBUG
        if fixtureMode {
            let response = fixtureResponse?(action, identity) ?? (action == "scan"
                ? WorkerResponse(ok: true, books: books)
                : (identity == "fixture:3"
                    ? WorkerResponse(ok: false, error: "测试：配图下载失败", kind: "network")
                    : WorkerResponse(ok: true, result: ExportResult(title: books.first { $0.id == identity }?.title ?? "测试书籍", epub: "/tmp/fixture.epub"))))
            DispatchQueue.main.async { self.activeRequests -= 1; self.busy = self.activeRequests > 0; completion(response) }
            return
        }
        #endif
        let destination = output
        let format = outputFormat.rawValue
        let cacheData = cacheDataDirectory
        let resources = Bundle.main.resourceURL!
        DispatchQueue.global(qos: .utility).async {
            let response: WorkerResponse
            do {
                let process = Process()
                process.executableURL = resources.appendingPathComponent("Python/bin/python3")
                var args = ["-I", resources.appendingPathComponent("worker.py").path, action,
                            "--output", destination, "--format", format]
                if let identity { args += ["--id", identity] }
                if let cacheData { args += ["--data", cacheData] }
                // -I intentionally omits the script directory; add the trusted bundled modules explicitly.
                args = ["-I", "-B", "-c", "import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_path(sys.argv.pop(1),run_name='__main__')", resources.path] + Array(args.dropFirst())
                process.arguments = args
                var environment = ProcessInfo.processInfo.environment
                environment["PYTHONHOME"] = nil; environment["PYTHONPATH"] = nil
                process.environment = environment
                let stdout = Pipe()
                process.standardOutput = stdout
                process.standardError = FileHandle.nullDevice
                try process.run()
                let data = stdout.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                if process.terminationStatus != 0 {
                    throw NSError(domain: "Worker", code: Int(process.terminationStatus), userInfo: [NSLocalizedDescriptionKey: "导出程序退出（\(process.terminationStatus)）"])
                }
                response = try JSONDecoder().decode(WorkerResponse.self, from: data)
            } catch {
                response = WorkerResponse(ok: false, error: error.localizedDescription, kind: "runtime")
            }
            DispatchQueue.main.async { self.activeRequests -= 1; self.busy = self.activeRequests > 0; completion(response) }
        }
    }
    func handleError(_ response: WorkerResponse) {
        if permissionNeeded && response.kind != "permission" { return }
        error = response.error ?? "操作失败，请稍后重试"
        permissionNeeded = response.kind == "permission"
        message = "需要处理后重试"
    }
    func restoreHistoryAndRefresh() {
        message = "正在读取本机下载…"
        perform(action: "history") { [weak self] response in
            guard let self else { return }
            if response.ok { self.books = response.books ?? [] }
            self.refresh()
        }
    }
    func refresh() {
        guard !busy && !batchRunning else { return }
        message = "正在读取本机下载…"
        perform(action: "scan") { [weak self] response in
            guard let self else { return }
            guard response.ok else { self.handleError(response); return }
            self.books = response.books ?? []
            self.failures = self.failures.filter { id, failure in
                self.books.contains { $0.id == id && !$0.exported && $0.fingerprint == failure.fingerprint }
            }
            self.saveFailures()
            self.error = (response.warnings ?? []).joined(separator: " ")
            self.permissionNeeded = false
            self.lastChecked = Date().formatted(date: .omitted, time: .standard)
            self.message = self.books.isEmpty ? "尚未发现本机下载的电子书" : ""
            self.updateAutoQueue()
        }
    }
    private func resetAutoTracking() {
        previousReady = nil
        autoCandidates.removeAll()
    }
    private func updateAutoQueue() {
        let ready = books.filter(\.ready)
        defer { previousReady = Dictionary(uniqueKeysWithValues: ready.map { ($0.id, $0.fingerprint) }) }
        // The first successful scan of a view establishes what is already downloaded.
        guard auto, let previousReady else { return }
        let pending = ready.filter { !$0.exported }
        autoCandidates.formIntersection(pending.map(\.id))
        for book in pending where previousReady[book.id] != book.fingerprint {
            autoCandidates.insert(book.id)
        }
        let now = Date()
        let stable = pending.filter { book in
            autoCandidates.contains(book.id) && previousReady[book.id] == book.fingerprint
                && (retryAfter[book.id] ?? .distantPast) <= now
        }
        exportBatch(stable, automatically: true)
    }
    func export(_ book: Book) {
        guard book.ready && !book.exported && !exportingBookIDs.contains(book.id) else { return }
        guard batchRunning ? exportingBookIDs.count < maxConcurrentExports : !busy else { return }
        exportingBookIDs.insert(book.id)
        error = ""; message = "正在导出《\(book.title)》…"
        perform(action: "export", identity: book.id) { [weak self] response in
            guard let self else { return }
            self.exportingBookIDs.remove(book.id)
            if response.ok, let result = response.result {
                self.message = "已导出《\(result.title)》"
                self.retryAfter[book.id] = nil
                self.autoCandidates.remove(book.id)
                self.failures[book.id] = nil
                if let index = self.books.firstIndex(where: { $0.id == book.id }) {
                    self.books[index].exported = true
                    self.books[index].epub = result.epub
                    self.books[index].export_path = result.export_path
                    self.books[index].exported_at = result.exported_at
                    self.books[index].status = result.warning.flatMap { $0.isEmpty ? nil : $0 } ?? "已导出"
                }
            } else if response.kind == "busy" {
                self.handleError(response)
                self.retryAfter[book.id] = Date().addingTimeInterval(15)
                self.batchStopped = true
                self.queue.removeAll()
            } else {
                self.handleError(response)
                self.failures[book.id] = BookFailure(fingerprint: book.fingerprint, message: response.error ?? self.error)
                self.retryAfter[book.id] = Date().addingTimeInterval(120)
                if self.batchRunning { self.batchFailed += 1 }
            }
            self.saveFailures()
            if self.batchRunning {
                self.batchCompleted += 1
                if self.permissionNeeded { self.queue.removeAll() }
                self.advanceQueue()
            }
        }
    }
    func exportBatch(_ candidates: [Book], automatically: Bool = false) {
        guard !busy && !batchRunning && !permissionNeeded else { return }
        var seen: Set<String> = []
        queue = candidates.filter { $0.ready && !$0.exported && seen.insert($0.id).inserted }
        guard !queue.isEmpty else { return }
        automaticBatch = automatically
        batchTotal = queue.count; batchCompleted = 0; batchFailed = 0; batchStopped = false; batchRunning = true
        advanceQueue()
    }
    func advanceQueue() {
        guard batchRunning else { return }
        while !queue.isEmpty && !batchStopped && !permissionNeeded && exportingBookIDs.count < maxConcurrentExports {
            export(queue.removeFirst())
        }
        guard exportingBookIDs.isEmpty else { return }
        batchRunning = false
        automaticBatch = false
        if permissionNeeded || (batchStopped && !error.isEmpty) { return }
        message = batchStopped
            ? "已停止排队，已完成 \(batchCompleted) 本"
            : "批量完成：成功 \(batchCompleted - batchFailed) 本，失败 \(batchFailed) 本"
        error = batchFailed == 0 ? "" : "\(batchFailed) 本导出失败，请到“导出失败”分类查看并重试。"
    }
    func stopBatch() {
        queue.removeAll(); batchStopped = true
        message = "已停止排队，正在导出的书籍会继续完成"
        advanceQueue()
    }
    func chooseOutput() {
        guard !busy && !batchRunning else { return }
        let panel = NSOpenPanel(); panel.canChooseDirectories = true; panel.canChooseFiles = false; panel.canCreateDirectories = true
        panel.prompt = "选择导出位置"
        if panel.runModal() == .OK, let url = panel.url {
            output = url.path; preferences.set(output, forKey: "outputDirectory")
            loadFailures()
            resetAutoTracking()
            retryAfter.removeAll(); books = []
            restoreHistoryAndRefresh()
        }
    }
    func chooseFormat(_ format: ExportFormat) {
        guard format != outputFormat && !busy && !batchRunning else { return }
        outputFormat = format
        preferences.set(format.rawValue, forKey: "exportFormat")
        resetAutoTracking()
        retryAfter.removeAll()
        books = []
        loadFailures()
        #if DEBUG
        if fixtureMode { refresh(); return }
        #endif
        restoreHistoryAndRefresh()
    }
    func chooseCache() {
        guard !busy && !batchRunning else { return }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.message = "请选择包含 Library 和 Documents 的微信读书 Data 文件夹"
        if panel.runModal() == .OK, let url = panel.url {
            setCacheDirectory(url.path)
        }
    }
    func setCacheDirectory(_ path: String?) {
        guard !busy && !batchRunning && path != cacheDataDirectory else { return }
        cacheDataDirectory = path
        preferences.set(path, forKey: "cacheDataDirectory")
        resetAutoTracking()
        retryAfter.removeAll()
        books = []
        restoreHistoryAndRefresh()
    }
    func checkForUpdates() {
        guard !checkingUpdate else { return }
        checkingUpdate = true
        newestVersion = nil
        Task {
            defer { checkingUpdate = false; showingUpdate = true }
            do {
                let url = URL(string: "https://api.github.com/repos/alexkwok213/weread-exporter/releases?per_page=100")!
                let request = URLRequest(url: url, timeoutInterval: 10)
                let (data, response) = try await URLSession.shared.data(for: request)
                guard (response as? HTTPURLResponse)?.statusCode == 200,
                      let latest = try MacRelease.latest(from: data)
                else {
                    updateMessage = "暂时无法获取 Mac 发布信息。你可以打开发布页查看。"
                    return
                }
                if latest.compare(MacRelease.current, options: .numeric) == .orderedDescending {
                    newestVersion = latest
                    updateMessage = "Mac 版 \(latest) 已发布，当前版本为 \(MacRelease.current)。"
                } else {
                    updateMessage = "当前 Mac 版 \(MacRelease.current) 无需更新。"
                }
            } catch {
                updateMessage = "暂时无法连接 GitHub。你可以打开发布页查看。"
            }
        }
    }
    func showReleases() {
        let page = newestVersion.map { "/releases/tag/v" + $0 } ?? "/releases"
        NSWorkspace.shared.open(URL(string: MacRelease.project + page)!)
    }
    func showOutput() {
        let url = URL(fileURLWithPath: output)
        do { try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true); NSWorkspace.shared.open(url) }
        catch { self.error = error.localizedDescription }
    }
    func settings() {
        NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles")!)
    }
    func showApp() { NSWorkspace.shared.activateFileViewerSelecting([Bundle.main.bundleURL]) }
}

private enum ShelfSelection: Hashable {
    case status(LibraryFilter)
    case group(String)
}

struct ContentView: View {
    @ObservedObject var model: ExportModel
    @Binding var sort: LibrarySort
    @State private var selection: ShelfSelection = .status(.all)
    @State private var search = ""
    @State private var selectedBook: Book.ID?

    private var filter: LibraryFilter {
        if case .status(let filter) = selection { return filter }
        return .all
    }

    private var groupID: String? {
        if case .group(let id) = selection { return id }
        return nil
    }

    private var groups: [WeReadGroup] {
        Dictionary(grouping: model.books.compactMap(\.shelf_group), by: \.id)
            .values.compactMap(\.first).sorted {
                let order = $0.name.localizedStandardCompare($1.name)
                return order == .orderedSame ? $0.id < $1.id : order == .orderedAscending
            }
    }

    private var shelfTitle: String {
        if let groupID {
            return groups.first { $0.id == groupID }?.name ?? "微信读书分组"
        }
        return filter == .all ? "全部书籍" : filter.rawValue
    }
    private var working: Bool { model.busy || model.batchRunning }

    var body: some View {
        NavigationSplitView {
            sidebar
        } detail: {
            shelf
                .toolbar { libraryToolbar }
        }
        .navigationSplitViewStyle(.balanced)
        .searchable(text: $search, placement: .toolbar, prompt: "搜索书名或作者")
        .frame(minWidth: 820, minHeight: 510)
        .onAppear { model.start() }
        .onChange(of: selection) { _ in selectedBook = nil }
        .onChange(of: search) { _ in selectedBook = nil }
        .onChange(of: sort) { _ in selectedBook = nil }
        .onChange(of: model.outputFormat) { _ in selectedBook = nil }
        .alert("检查 Mac 更新", isPresented: $model.showingUpdate) {
            Button("打开发布页") { model.showReleases() }
            Button("关闭", role: .cancel) {}
        } message: {
            Text(model.updateMessage)
        }
    }

    private var sidebar: some View {
        // Losing a group on refresh must not widen a pending bulk export to the entire library.
        List(selection: Binding<ShelfSelection?>(
            get: { selection }, set: { if let value = $0 { selection = value } }
        )) {
            Section("书库") {
                ForEach(LibraryFilter.allCases) { category in
                    HStack(spacing: 10) {
                        Label(category == .all ? "全部书籍" : category.rawValue, systemImage: category.icon)
                            .labelStyle(.titleAndIcon)
                        Spacer()
                        Text(count(category).formatted())
                            .font(.callout.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                    .tag(ShelfSelection.status(category))
                }
            }
            if !groups.isEmpty {
                Section("微信读书分组") {
                    ForEach(groups) { group in
                        HStack(spacing: 10) {
                            Label(group.name, systemImage: "folder")
                            Spacer()
                            Text(model.books.filter { $0.shelf_group?.id == group.id }.count.formatted())
                                .font(.callout.monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                        .tag(ShelfSelection.group(group.id))
                    }
                }
            }
        }
        .listStyle(.sidebar)
        .navigationSplitViewColumnWidth(min: 160, ideal: 190, max: 240)
    }

    @ToolbarContentBuilder
    private var libraryToolbar: some ToolbarContent {
        ToolbarItemGroup(placement: .primaryAction) {
            Button {
                model.refresh()
            } label: {
                Label("刷新书籍", systemImage: "arrow.clockwise")
            }
            .disabled(working)
            .help("刷新书籍（⌘R）")

            Menu {
                Picker("排序", selection: $sort) {
                    ForEach(LibrarySort.allCases) { option in
                        Text(option.rawValue).tag(option)
                    }
                }
            } label: {
                Label("排序", systemImage: "arrow.up.arrow.down")
            }
            .accessibilityLabel("排序")
            .help("排序")

            Menu {
                Picker("同时导出", selection: $model.maxConcurrentExports) {
                    ForEach(1...8, id: \.self) { count in
                        Text("\(count) 本").tag(count)
                    }
                }
            } label: {
                Label("导出设置", systemImage: "slider.horizontal.3")
            }
            .accessibilityLabel("导出设置")
            .help("设置同时导出的书籍数量")
        }
    }

    private var shelf: some View {
        let books = LibraryQuery.books(model.books, filter: filter, search: search, sort: sort, failed: model.failedIDs, groupID: groupID)
        let candidates = books.filter { $0.ready && !$0.exported }
        return VStack(spacing: 0) {
            HStack(alignment: .lastTextBaseline) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(shelfTitle)
                        .font(.system(size: 29, weight: .semibold))
                        .accessibilityAddTraits(.isHeader)
                    Text(bookSummary(books.count))
                        .font(.callout.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
                Spacer()
                VStack(alignment: .trailing, spacing: 6) {
                    Toggle("自动导出", isOn: $model.auto)
                        .toggleStyle(.switch)
                        .controlSize(.small)
                        .fixedSize()
                        .help("开启后自动导出书库中新完成下载的书籍，适用于所有分组。")
                    if !model.lastChecked.isEmpty {
                        Text("上次检查 \(model.lastChecked)")
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .padding(.horizontal, 26)
            .padding(.top, 16)
            .padding(.bottom, 16)

            if model.books.isEmpty && working {
                VStack(spacing: 10) {
                    ProgressView().controlSize(.small)
                    Text("正在读取本机下载…").foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if books.isEmpty {
                emptyLibrary
            } else {
                bookTable(books)
            }

            if let id = selectedBook, let book = books.first(where: { $0.id == id }) {
                let failure = model.failures[id]?.message
                Text(failure ?? book.status)
                    .font(.caption)
                    .foregroundStyle(failure == nil ? Color.secondary : .red)
                    .lineLimit(2)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 26)
                    .padding(.bottom, 10)
            }

            if !model.error.isEmpty {
                feedback
            }

            Divider()
            footer(candidates)
        }
    }

    private func bookTable(_ books: [Book]) -> some View {
        Table(books, selection: $selectedBook) {
            TableColumn("书名") { book in
                Text(book.title)
                    .fontWeight(.medium)
                    .lineLimit(1)
                    .help(book.title)
            }
            .width(min: 168, ideal: 290)

            TableColumn("作者") { book in
                Text(book.author)
                    .lineLimit(1)
                    .foregroundStyle(.secondary)
                    .help(book.author)
            }
            .width(min: 72, ideal: 135, max: 180)

            TableColumn("状态") { book in
                let label = bookStatus(book)
                let tone = statusColor(book)
                Label(label, systemImage: statusIcon(book))
                    .font(.callout)
                    .foregroundStyle(tone)
                    .padding(.vertical, 5)
                    .help(model.failures[book.id]?.message ?? book.status)
                    .accessibilityLabel(label)
            }
            .width(min: 85, ideal: 115, max: 130)

            TableColumn("操作") { book in
                rowAction(book)
            }
            .width(52)
        }
        .tableStyle(.inset(alternatesRowBackgrounds: false))
        .id([filter.rawValue, groupID ?? "", search, sort.rawValue])
        .padding(.horizontal, 14)
    }

    private var emptyLibrary: some View {
        let noDownloads = model.books.isEmpty
        let denied = noDownloads && model.permissionNeeded
        let symbol = denied ? "lock.shield" : noDownloads ? "books.vertical" : search.isEmpty ? "tray" : "magnifyingglass"
        let title = denied ? "需要读取权限" : noDownloads ? "暂无本机下载" : search.isEmpty ? "此分类暂无书籍" : "没有匹配的书籍"
        return VStack(spacing: 10) {
            Image(systemName: symbol)
                .font(.system(size: 36, weight: .light))
                .foregroundStyle(.secondary)
                .accessibilityHidden(true)
            Text(title).font(.title3.weight(.medium))
            if noDownloads && !denied {
                Text("在微信读书下载电子书后，点工具栏的刷新。")
                    .foregroundStyle(.secondary)
            } else if !search.isEmpty && !noDownloads {
                Button("清除搜索") { search = "" }.buttonStyle(.bordered)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private var feedback: some View {
        HStack(spacing: 10) {
            Image(systemName: model.permissionNeeded ? "lock" : "exclamationmark.circle")
                .foregroundStyle(.secondary)
                .accessibilityHidden(true)
            Text(model.error)
                .font(.callout)
                .lineLimit(3)
                .textSelection(.enabled)
                .help(model.error)
            Spacer(minLength: 4)
            if model.permissionNeeded {
                Button("打开权限设置") { model.settings() }
                Button("显示此应用") { model.showApp() }
            } else if !model.failedIDs.isEmpty {
                Button("查看失败") { selection = .status(.failed); search = "" }
            }
        }
        .controlSize(.small)
        .padding(10)
        .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 8))
        .padding(.horizontal, 26)
        .padding(.bottom, 10)
    }

    private func footer(_ candidates: [Book]) -> some View {
        VStack(spacing: 9) {
            if working || !model.message.isEmpty {
                HStack(spacing: 7) {
                    if model.batchRunning {
                        ProgressView(value: Double(model.batchCompleted), total: Double(model.batchTotal))
                            .frame(width: 96)
                        Text("已完成 \(model.batchCompleted)/\(model.batchTotal) · 正在导出 \(model.exportingBookIDs.count) 本")
                            .monospacedDigit()
                        Spacer()
                        Button("停止排队") { model.stopBatch() }.controlSize(.small)
                    } else {
                        if model.busy {
                            ProgressView().controlSize(.small)
                        }
                        Text(model.message).lineLimit(1).help(model.message)
                        Spacer()
                    }
                }
                .font(.caption)
                .foregroundStyle(.secondary)
            }

            HStack(spacing: 12) {
                Menu {
                    Button("打开导出文件夹") { model.showOutput() }
                    Button("更改导出位置…") { model.chooseOutput() }.disabled(working)
                } label: {
                    Label(URL(fileURLWithPath: model.output).lastPathComponent, systemImage: "folder")
                        .lineLimit(1)
                }
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: 236, alignment: .leading)
                .help(model.output)
                .accessibilityLabel("导出位置")

                Spacer(minLength: 2)

                Picker("导出格式", selection: Binding(get: { model.outputFormat }, set: model.chooseFormat)) {
                    ForEach(ExportFormat.allCases) { format in
                        Text(format == .markdown ? "Markdown" : format.label).tag(format)
                    }
                }
                .pickerStyle(.segmented)
                .tint(.gray)
                .labelsHidden()
                .fixedSize()
                .disabled(working)
                .help("PDF 将配图嵌入单个文件，正文可搜索。")

                Button {
                    model.exportBatch(candidates)
                } label: {
                    Label(candidates.isEmpty ? "导出当前列表" : "\(groupID == nil ? "导出" : "导出本组") \(candidates.count) 本",
                          systemImage: "square.and.arrow.up")
                }
                .buttonStyle(.borderedProminent)
                .disabled(candidates.isEmpty || working)
                .help("导出当前列表中已下载齐全、尚未导出的书籍")
            }
        }
        .padding(.horizontal, 26)
        .padding(.vertical, 12)
        .background(.bar)
    }

    private func rowAction(_ book: Book) -> some View {
        let failed = model.failures[book.id] != nil
        let title = book.exported ? "在访达中显示" : failed ? "重试导出" : "导出"
        let icon = book.exported ? "folder" : failed ? "arrow.clockwise" : "square.and.arrow.up"
        let isDisabled = !book.exported && (working || !book.ready)
        return Button {
            if book.exported {
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: book.exportFile)])
            } else {
                model.export(book)
            }
        } label: {
            Label(title, systemImage: icon)
                .labelStyle(.iconOnly)
                .font(.system(size: 13, weight: .medium))
                .frame(width: 28, height: 26)
                .contentShape(Rectangle())
        }
        .buttonStyle(.borderless)
        .foregroundStyle(Color.secondary.opacity(isDisabled ? 0.44 : 1))
        .disabled(isDisabled)
        .help(title)
        .accessibilityLabel("\(title)《\(book.title)》")
    }

    private func bookSummary(_ visibleCount: Int) -> String {
        if groupID == nil && filter == .all && search.isEmpty {
            return "\(visibleCount.formatted()) 本书 · \(count(.exported).formatted()) 本已导出"
        }
        return "\(visibleCount.formatted()) 本书"
    }

    private func count(_ category: LibraryFilter) -> Int {
        model.books.filter { category.contains($0, failed: model.failedIDs) }.count
    }

    private func bookStatus(_ book: Book) -> String {
        if model.exportingBookIDs.contains(book.id) { return "正在导出" }
        if book.exported { return "已导出" }
        if model.failures[book.id] != nil { return "导出失败" }
        return book.ready ? "待导出" : "未就绪"
    }

    private func statusColor(_ book: Book) -> Color {
        if book.exported { return .green }
        if model.failures[book.id] != nil { return .red }
        return .secondary
    }

    private func statusIcon(_ book: Book) -> String {
        if model.exportingBookIDs.contains(book.id) { return "arrow.clockwise" }
        if book.exported { return "checkmark.circle" }
        if model.failures[book.id] != nil { return "exclamationmark.circle" }
        return book.ready ? "tray" : "clock"
    }
}

@main
struct WeReadExporterApp: App {
    @StateObject private var model = ExportModel()
    @State private var sort: LibrarySort = .pendingFirst

    var body: some Scene {
        Window("微信读书导出助手", id: "library") {
            ContentView(model: model, sort: $sort)
        }
        .windowStyle(.titleBar)
        .windowToolbarStyle(.unified)
        .defaultSize(width: 1060, height: 690)
        .commands {
            CommandGroup(replacing: .newItem) {
                Button("更改导出位置…") { model.chooseOutput() }
                    .disabled(model.busy || model.batchRunning)
                Button("打开导出文件夹") { model.showOutput() }
                    .keyboardShortcut("o", modifiers: [.command, .shift])
                Divider()
                Button("选择缓存文件夹…") { model.chooseCache() }
                    .disabled(model.busy || model.batchRunning)
                Button("恢复默认缓存位置") { model.setCacheDirectory(nil) }
                    .disabled(model.cacheDataDirectory == nil || model.busy || model.batchRunning)
            }
            CommandGroup(after: .toolbar) {
                Button("刷新书籍") { model.refresh() }
                    .keyboardShortcut("r", modifiers: .command)
                    .disabled(model.busy || model.batchRunning)
                Picker("排序", selection: $sort) {
                    ForEach(LibrarySort.allCases) { option in
                        Text(option.rawValue).tag(option)
                    }
                }
            }
            CommandMenu("导出") {
                Toggle("自动导出", isOn: $model.auto)
                Picker("同时导出", selection: $model.maxConcurrentExports) {
                    ForEach(1...8, id: \.self) { count in
                        Text("\(count) 本").tag(count)
                    }
                }
            }
            CommandGroup(replacing: .help) {
                Button("检查 Mac 更新…") { model.checkForUpdates() }
                    .disabled(model.checkingUpdate)
                Button("GitHub 发布页") { model.showReleases() }
            }
        }
    }
}
