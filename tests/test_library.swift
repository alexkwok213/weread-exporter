import Foundation

@main
struct LibraryTests {
    @MainActor static func main() async {
        let suite = "weread-concurrency-tests-" + UUID().uuidString
        let preferences = UserDefaults(suiteName: suite)!
        defer { preferences.removePersistentDomain(forName: suite) }
        let model = ExportModel(preferences: preferences)
        precondition(!model.auto, "Auto export must default to off")
        model.start()
        precondition(model.books.count == 300)
        for category in LibraryFilter.allCases {
            let result = LibraryQuery.books(model.books, filter: category, search: "", sort: .pendingFirst, failed: model.failedIDs)
            precondition(result.count == (category == .all ? 300 : 75), "Category counts incorrect")
        }
        let all = LibraryQuery.books(model.books, filter: .all, search: "", sort: .pendingFirst, failed: model.failedIDs)
        precondition(all.prefix(225).allSatisfy { !$0.exported })
        precondition(all.prefix(75).allSatisfy { $0.ready && model.failures[$0.id] == nil })
        precondition(all.suffix(75).allSatisfy { $0.exported })
        let match = LibraryQuery.books(model.books, filter: .all, search: "003 作者 3", sort: .title, failed: model.failedIDs)
        precondition(match.count == 1 && match[0].id == "fixture:3")
        precondition(LibraryQuery.books(model.books, filter: .exported, search: "003", sort: .title, failed: model.failedIDs).isEmpty)
        var grouped = Array(model.books.prefix(5))
        grouped[1].shelf_group = WeReadGroup(id: "account-a:group", name: "待阅")
        grouped[2].shelf_group = WeReadGroup(id: "account-b:group", name: "待阅")
        grouped[3].shelf_group = WeReadGroup(id: "account-a:group", name: "待阅")
        let selected = LibraryQuery.books(grouped, filter: .all, search: "", sort: .title,
                                          failed: [], groupID: "account-a:group")
        precondition(selected.map(\.id) == ["fixture:2", "fixture:4"])
        precondition(selected.filter { $0.ready && !$0.exported }.map(\.id) == ["fixture:4"])
        precondition(LibraryQuery.books(grouped, filter: .all, search: "003", sort: .title,
                                       failed: [], groupID: "account-a:group").isEmpty)
        var dated = Array(model.books.prefix(5))
        dated[0].cached_at = 40
        dated[1].exported_at = 20
        dated[2].cached_at = 70
        dated[4].exported_at = 90
        dated[4].exported = true
        let newest = LibraryQuery.books(dated, filter: .all, search: "", sort: .newestCached, failed: [])
        precondition(newest.prefix(2).map(\.id) == ["fixture:3", "fixture:1"])
        let recentlyExported = LibraryQuery.books(dated, filter: .all, search: "", sort: .recentExport, failed: [])
        precondition(recentlyExported.prefix(2).map(\.id) == ["fixture:5", "fixture:2"])
        let updates = Data("""
        [{"tag_name":"v9.0.0","draft":false,"prerelease":false,"assets":[{"name":"WeReadExporter-Windows-x64-Setup.exe"}]},
         {"tag_name":"v8.0.0","draft":false,"prerelease":true,"assets":[{"name":"WeReadExporter-8.0.0-macOS-arm64.dmg"}]},
         {"tag_name":"v2.9.9","draft":false,"prerelease":false,"assets":[{"name":"WeReadExporter-2.9.9-macOS-arm64.dmg"}]},
         {"tag_name":"v2.10.0","draft":false,"prerelease":false,"assets":[{"name":"WeReadExporter-2.10.0-macOS-arm64.dmg"}]}]
        """.utf8)
        precondition(try! MacRelease.latest(from: updates) == "2.10.0")
        let candidates = model.books.filter { $0.ready && !$0.exported }
        var launched: [String] = []
        var maximumActive = 0
        model.fixtureResponse = { _, identity in
            let id = identity!
            launched.append(id)
            maximumActive = max(maximumActive, model.exportingBookIDs.count)
            return id == "fixture:3"
                ? WorkerResponse(ok: false, error: "测试：配图下载失败", kind: "network")
                : WorkerResponse(ok: true, result: ExportResult(title: id, epub: "/tmp/fixture.epub"))
        }
        model.exportBatch(candidates + [candidates[0]])
        precondition(launched.count == 3, "Batch must launch three exports before any completion")
        for _ in 0..<500 {
            if !model.batchRunning { break }
            try? await Task.sleep(nanoseconds: 1_000_000)
        }
        precondition(!model.batchRunning && model.batchCompleted == 150)
        precondition(Set(launched).count == 150 && launched.count == 150)
        precondition(!model.busy && maximumActive == 3)
        precondition(model.books.filter(\.exported).count == 224)
        precondition(model.failures.count == 1 && model.failures["fixture:3"] != nil)
        precondition(model.error.contains("1 本导出失败"))
        let cancelled = ExportModel(preferences: preferences); cancelled.start()
        cancelled.exportBatch(cancelled.books.filter { $0.ready && !$0.exported && cancelled.failures[$0.id] == nil })
        cancelled.stopBatch()
        precondition(cancelled.busy && cancelled.batchRunning)
        cancelled.exportBatch(cancelled.books)
        try? await Task.sleep(nanoseconds: 20_000_000)
        precondition(!cancelled.batchRunning && cancelled.books.filter(\.exported).count == 78)
        let denied = ExportModel(preferences: preferences); denied.start()
        denied.fixtureResponse = { _, identity in
            identity == "fixture:3"
                ? WorkerResponse(ok: false, error: "测试授权失效", kind: "permission")
                : WorkerResponse(ok: true, result: ExportResult(title: identity!, epub: "/tmp/fixture.epub"))
        }
        denied.exportBatch(denied.books.filter { $0.ready && !$0.exported })
        try? await Task.sleep(nanoseconds: 20_000_000)
        precondition(!denied.batchRunning && denied.permissionNeeded && denied.batchCompleted == 3 && !denied.busy)
        let automatic = ExportModel(preferences: preferences); automatic.start()
        let arrivingBooks = automatic.books
        automatic.books = []
        automatic.auto = true
        precondition(ExportModel(preferences: preferences).auto, "An explicit opt-in must survive reopening")
        automatic.refresh()
        await drain(automatic)
        automatic.books = arrivingBooks
        automatic.refresh()
        await drain(automatic)
        precondition(automatic.batchCompleted == 0, "New cache must stabilize before auto export")
        automatic.refresh()
        await drain(automatic)
        precondition(automatic.batchTotal == 150 && automatic.batchCompleted == 150,
                     "Auto export must drain all stable new books in one queue")
        precondition(automatic.books.filter(\.exported).count == 224)
        automatic.refresh()
        await drain(automatic)
        precondition(!automatic.batchRunning && automatic.batchCompleted == 150,
                     "Failed books must wait for retry cooldown")
        let changedFormat = ExportModel(preferences: preferences)
        changedFormat.start()
        changedFormat.auto = true
        let existing = changedFormat.books.first { $0.id == "fixture:4" }!
        var downloads = [existing]
        var formatJobs: [String] = []
        changedFormat.fixtureResponse = { action, identity in
            if action != "export" {
                return WorkerResponse(ok: true, books: downloads)
            }
            formatJobs.append(identity!)
            return WorkerResponse(ok: true, result: ExportResult(title: identity!, epub: "", export_path: "/tmp/fixture.txt"))
        }
        changedFormat.chooseFormat(changedFormat.outputFormat == .markdown ? .txt : .markdown)
        await drain(changedFormat)
        changedFormat.refresh()
        await drain(changedFormat)
        changedFormat.refresh()
        await drain(changedFormat)
        precondition(formatJobs.isEmpty && changedFormat.books[0].ready && !changedFormat.books[0].exported,
                     "Switching formats must not queue books that were already downloaded")

        var newDownload = existing
        newDownload.id = "fixture:new"
        newDownload.ready = false
        downloads.append(newDownload)
        changedFormat.refresh()
        await drain(changedFormat)
        downloads[1].ready = true
        changedFormat.refresh()
        await drain(changedFormat)
        precondition(formatJobs.isEmpty, "A new download should stabilize before auto export")
        changedFormat.refresh()
        await drain(changedFormat)
        precondition(formatJobs == [newDownload.id], "A newly completed download should still be auto-exported")
        changedFormat.exportBatch(changedFormat.books.filter { $0.id == existing.id })
        await drain(changedFormat)
        precondition(formatJobs == [newDownload.id, existing.id], "Previously downloaded books should still export manually")
        let adjustable = ExportModel(preferences: preferences); adjustable.start()
        precondition(adjustable.maxConcurrentExports == 3)
        adjustable.maxConcurrentExports = 1
        adjustable.exportBatch(adjustable.books.filter { $0.ready && !$0.exported })
        precondition(adjustable.exportingBookIDs.count == 1)
        adjustable.maxConcurrentExports = 5
        precondition(adjustable.exportingBookIDs.count == 5, "Raising the limit must immediately fill slots")
        adjustable.maxConcurrentExports = 2
        precondition(adjustable.exportingBookIDs.count == 5, "Lowering the limit must not cancel active work")
        var laterMaximum = 0
        adjustable.fixtureResponse = { _, identity in
            laterMaximum = max(laterMaximum, adjustable.exportingBookIDs.count)
            return WorkerResponse(ok: true, result: ExportResult(title: identity!, epub: "/tmp/fixture.epub"))
        }
        for _ in 0..<500 {
            if !adjustable.batchRunning { break }
            try? await Task.sleep(nanoseconds: 1_000_000)
        }
        precondition(!adjustable.busy && adjustable.batchCompleted == 150 && laterMaximum == 2)
        precondition(ExportModel(preferences: preferences).maxConcurrentExports == 2,
                     "Concurrency selection must survive reopening the app")
        adjustable.maxConcurrentExports = 0
        precondition(adjustable.maxConcurrentExports == 1)
        adjustable.maxConcurrentExports = 99
        precondition(adjustable.maxConcurrentExports == 8)
        print("PASS: 300 books, disjoint categories, multi-term search, pending-first sort, 150-item batch with failure, cancellation and permission stop")
    }

    @MainActor static func drain(_ model: ExportModel) async {
        for _ in 0..<500 {
            if !model.busy && !model.batchRunning { return }
            try? await Task.sleep(nanoseconds: 1_000_000)
        }
        preconditionFailure("Timed out waiting for the library model")
    }

}
