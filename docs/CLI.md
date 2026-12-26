# Windows CLI：供 AI 和脚本调用

CLI 用来扫描和导出电脑上已经下载的微信读书书籍，支持 Windows 10／11 x64。书籍需先通过应用宝电脑版里的微信读书完成登录与离线下载。Mac 的现有命令行入口见[开发说明](DEVELOPMENT.md#macos-命令行)。

## 安装

### 无需 Python：安装包或独立 ZIP

从 [README 的下载区](../README.md#下载)选 Windows 安装版或独立 CLI ZIP。

- Windows 安装版同时安装桌面版和 CLI。默认命令路径为 `%LOCALAPPDATA%\Programs\WeReadExporter\weread-exporter.exe`。自选安装目录时，使用实际路径。
- 独立 CLI ZIP 解压后，使用 `WeReadCLI` 文件夹里的 `weread-exporter.exe`。整个文件夹需一起保留。

安装包完成页可取消「启动微信读书导出助手」，以便直接执行 CLI 导出。CLI 不会修改系统 PATH，AI 可用可执行文件的完整路径调用。

### 已有 uv 和 Git 的开发／AI 环境

```powershell
uv tool install --python 3.12 "git+https://github.com/alexkwok213/weread-exporter.git@v2.9.3"
weread-exporter --help
```

这会安装独立的 Python CLI 工具，命令名是 `weread-exporter`，包名是 `weread-exporter-cli`。无需启动桌面界面。

如果安装后提示找不到命令，运行 `uv tool update-shell` 并重新打开终端；也可通过 `uv tool dir --bin` 找到命令所在目录，使用完整路径。没有 Git 时，使用上面的独立 ZIP 即可。

## 让 AI 从哪里开始

安装版的 PowerShell 示例：

```powershell
$cli = "$env:LOCALAPPDATA\Programs\WeReadExporter\weread-exporter.exe"
& $cli --version
& $cli --help
& $cli status
```

ZIP 用户把 `$cli` 换成解压后的程序完整路径。uv 用户直接运行 `weread-exporter`。

例如 ZIP 解压到 `D:\我的工具` 时，设置 `$cli = "D:\我的工具\WeReadCLI\weread-exporter.exe"`。

1. 先用 `status` 查看已有导出及文件路径，它读取历史，不会校验全部缓存。
2. 需要发现新书或检查当前正文完整性时，用 `scan`；从返回的 `books[].id` 选择目标。
3. 导出前退出桌面助手，调用 `export --id` 或 `export --all`。
4. 检查退出码和 JSON 的 `ok`、`counts`、`results`。成功结果的 `epub` 是实际输出文件路径，`warnings` 是保留的排版提示。

大书架的 `scan` 可能耗时数分钟，大量配图的首次导出可能更久。进度写入 stderr，最终 JSON 在命令结束后写入 stdout；调用方应等待当前进程结束。

## 命令

### 查询已有导出：status

```powershell
& $cli status
& $cli status --query "书名关键词 作者"
& $cli status --output "D:\Books"
```

返回 `scope: "history"`、已有文件的书目及 `busy` 写入锁状态。历史查询不检查当前源缓存，因此记录中的 `ready` 和 `source_cached` 为 `null`。需要新鲜缓存状态时调用 `scan`。

### 校验本机书籍：scan

```powershell
& $cli scan
& $cli scan --query "书名关键词"
& $cli scan --id "12345678:100001"
```

示例 ID 需替换为实际结果中的 ID。`--id` 可重复，用于只检查指定书籍，避免扫描整个书架。`--query` 按书名／作者匹配，空格分开的词须同时匹配。

`books[].status` 为 `ready`、`not_ready`、`exported` 或 `failed`。`scan` 完成扫描时返回退出码 0、`ok: true`，即使其中有未就绪的书或历史导出失败记录；应继续检查每本书的状态与 `error`。扫描本身出错才返回非零退出码。

### 导出：export

```powershell
& $cli export --id "12345678:100001"
& $cli export --id "12345678:100001" --id "12345678:100002" --jobs 2
& $cli export --all --jobs 3
& $cli export --all --output "D:\Books"
```

Windows v2.9.3 支持 `--format epub`、`--format pdf`、`--format markdown` 和 `--format txt`，默认导出 EPUB。例如 `& $cli export --id "12345678:100001" --format pdf`。PDF 导出优先使用本机的 Microsoft Edge，也支持 Google Chrome。查询相应格式的导出记录时，可在 `status` 或 `scan` 上使用相同选项。JSON 的 `output_format` 表示所选格式，成功或跳过时的 `path` 是输出文件路径。既有 `epub` 字段继续为 EPUB 提供路径。

必须明确指定 `--id` 或 `--all`。并发数量 `--jobs` 为 1–8，默认 3。CLI 只导出已就绪的书，单本失败后继续处理其他书。

默认读取桌面版保存的导出目录；首次使用、没有保存过设置时，默认是 `%USERPROFILE%\Downloads\微信读书导出`。独立 `--state` 也采用这一默认值，建议同时指定 `--output`。`--output` 只选择本次操作及其历史记录所属的目录，不会更改桌面版的默认目录。内容指纹一致且所选格式的导出文件仍存在时返回 `skipped`。

Ctrl+C 会停止排队，等待已开始的导出完成并保存记录，然后返回退出码 130。

## JSON 和退出码

除 `--help` 和 `--version` 外，stdout 是一个 UTF-8 JSON 对象，包含 `schema_version: 1` 和 `ok`。日志／进度写入 stderr。请分别读取两路输出，避免把日志混入 JSON。

PowerShell 可这样保留退出码并解析结果；不要用 `2>&1` 合并日志：

```powershell
$json = & $cli export --all
$code = $LASTEXITCODE
$result = $json | ConvertFrom-Json
$result.results | Select-Object title, status, epub, error
if ($code -ne 0) { Write-Error "导出未全部完成，退出码：$code；请检查各项状态。" }
```

导出示例：

```json
{
  "schema_version": 1,
  "ok": true,
  "command": "export",
  "output": "D:\\Books",
  "counts": {"exported": 1, "skipped": 0, "not_ready": 0, "not_found": 0, "failed": 0, "cancelled": 0},
  "results": [{"id": "12345678:100001", "title": "示例书名", "status": "exported", "epub": "D:\\Books\\示例书名.epub", "warnings": []}]
}
```

| 退出码 | 含义 |
| --- | --- |
| `0` | 命令成功；导出结果均为 `exported` 或 `skipped` |
| `1` | 扫描／导出错误，或导出批次包含未就绪、未找到或失败项目；成功项目仍保留 |
| `2` | 参数错误，JSON 中 `kind` 为 `usage` |
| `3` | 桌面助手或另一个 CLI 正在持有写入锁，`kind` 为 `busy` |
| `130` | 操作被中断，已完成的导出仍保留 |

顶层错误包含 `kind` 和 `error`。批量结果中的 `status` 可为 `exported`、`skipped`、`not_ready`、`not_found`、`failed` 或 `cancelled`。

## 桌面版和 CLI 如何共用记录

默认共用 `%LOCALAPPDATA%\WeReadExporter\desktop_state.json`。导出记录按输出目录分别保存，桌面版重开或刷新后能看到 CLI 保存的记录。

`export` 与桌面助手互斥，避免同时写记录；`status`、`scan` 不修改导出历史，可并用。升级后请先退出旧版桌面助手，再使用 CLI 导出。`busy` 检查针对采用同一写入锁的新版本工具。

如需独立记录，可在每个命令后指定 `--state "D:\MyTask\state.json"`。这适合隔离测试和不同任务；同一输出目录应保持使用同一份记录。

只读处理微信读书原缓存。CLI 不收取登录凭据，也不上传书籍正文或账号缓存。
