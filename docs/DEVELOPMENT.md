# 开发说明

普通用户请从 [README](../README.md) 的下载入口安装，无需执行以下命令。

## Windows 源码运行

要求 Windows 10／11 64 位、带 tkinter 的 Python 3.12，以及通过应用宝 Androws 安装的微信读书。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-windows-desktop.txt
.\.venv\Scripts\python scripts/fetch_webview2.py
.\.venv\Scripts\python -m unittest discover -s tests -p "windows_*.py" -v
.\.venv\Scripts\python src\win_entry.py
```

扫描器只读打开 Androws 虚拟磁盘，不挂载磁盘。数据库和 WAL 在经过校验的临时副本上读取；单本异常不会阻断其他书。导出支持 Android 加密 `.res` 包和 TXT 转 EPUB，使用本机缓存所属账号标识还原包头密码并校验 ZIP CRC，不需要登录凭据。

## Windows 安装包与免安装版

安装 [Inno Setup 6](https://jrsoftware.org/inno-setup/downloads)，关闭正在使用的同一份构建程序，然后运行：

```powershell
.\.venv\Scripts\python -m pip install pyinstaller==6.22.3
.\.venv\Scripts\python -m PyInstaller --noconfirm installer/windows.spec
.\.venv\Scripts\python scripts/package_windows.py --version 2.9.0
.\.venv\Scripts\python tests/windows_installer_smoke.py dist/windows-release/WeReadExporter-Windows-x64-Setup.exe
```

若编译器未安装到默认路径，使用 `--iscc C:/path/to/ISCC.exe` 指定。`--version` 使用三段数字版本。产物位于 `dist/windows-release/`：

- `WeReadExporter-Windows-x64-Setup.exe`：仅为当前用户安装，提供中文向导、开始菜单及可选桌面快捷方式。
- `WeReadExporter-Windows-x64-Portable.zip`：包含完整程序目录及依赖。
- `WeReadExporter-Windows-x64-CLI.zip`：仅命令行入口，共享自带的运行环境。
- `SHA256SUMS.txt`：安装包与各 ZIP 的 SHA-256。

安装与卸载测试在 `build/` 内的隔离目录进行，校验全部运行文件、启动程序，并确认卸载保留用户设置和导出文件。中文安装消息来自 [Inno Setup 6.7.4 的简体中文翻译](https://github.com/jrsoftware/issrc/blob/is-6_7_4/Files/Languages/Unofficial/ChineseSimplified.isl)，保留了原作者说明。

## 发布 Windows 版本

在 [CHANGELOG.md](../CHANGELOG.md) 的「未发布」下记录面向使用者的新增、改进和修复。准备发布时，将本次要发的条目移到对应版本节，例如 `## [2.9.0] - 2026-12-06`。补上与上一个标签的对比链接，并把「未发布」的对比起点改为新标签。

1. 更新 `src/win_updates.py` 的 `VERSION`。桌面版、CLI 和 Python 包共用它。同步 README 的 Windows 版本和固定下载地址，以及 CLI 指南的版本示例。
2. 为含 CLI ZIP 的 Windows 版本渲染预览，核对版本变更和附件链接。以下命令在仓库根目录运行。

   ```powershell
   .\.venv\Scripts\python scripts/render_windows_release_notes.py v2.9.0 build\windows-release-preview.md
   ```

3. 将版本变更合入主分支，再为对应提交创建并推送新的 `vX.Y.Z` 标签。安装包显示版本取自该标签。

[Windows 工作流](../.github/workflows/windows.yml)在 PR 和主分支上构建并运行检查。版本标签与 Windows 应用版本一致且通过检查时，发布任务读取**标签提交**中的版本条目，并附上[通用下载说明](windows-release-notes.md)。首次发布缺少手写条目的标签时，由 GitHub 生成合并请求摘要。

重跑使用本流程的标签会刷新安装包。标签提交含对应版本条目时，也会按该条目更新 Release 正文。旧标签仍使用各自提交时的发布流程。发布任务独立授予 `contents: write`，构建任务只读仓库。

## macOS 命令行

macOS 2.10.1 安装版内置命令行和运行环境。安装到「应用程序」后可直接调用。

```bash
cli="/Applications/微信读书导出助手.app/Contents/Resources/weread-exporter"
"$cli" status
"$cli" scan --query "书名或作者"
"$cli" export --id '账号数字:书籍数字' --format markdown
"$cli" export --id '账号数字:书籍数字' --format pdf
"$cli" export --all --jobs 3 --format txt
```

PDF 导出需要本机「应用程序」中的 Google Chrome，输出一个带配图、可搜索正文的文件。

`status` 只读导出历史。用 `scan` 检查当前下载并获取书籍 ID，重复传 `--id` 可指定多本。导出格式为 `epub`、`markdown`、`txt` 或 `pdf`，默认 EPUB。stdout 输出一个 JSON 对象，批量结果中的 `path` 指向文件。退出码 `0` 表示成功，`1` 表示扫描或导出有错误，`2` 表示参数错误，`3` 表示正有另一端导出，`130` 表示用户中断。

命令行和桌面版共用 `~/Library/Application Support/WeReadExporter/state.json`。指定 `--output` 可选本次导出的目录，指定 `--data` 可选包含 `Library` 和 `Documents` 的微信读书 Data 文件夹。未指定时使用桌面设置或应用默认位置。读取失败时，为运行命令的终端开启完全磁盘访问权限并重启终端。

源码运行需要 macOS 和 Python 3.10+，入口为 `python3 src/mac_cli.py`。原来的 `python3 src/worker.py scan` 和单本导出入口也可继续使用。Windows 命令见 [CLI 指南](CLI.md)。

## 构建 Mac 应用

需要 Xcode Command Line Tools，以及可搬移的独立 Python 运行时。普通 Homebrew Python 或带有外部绝对链接的虚拟环境不能直接分发。可使用 [python-build-standalone 的 install_only 运行时](https://github.com/astral-sh/python-build-standalone/releases)。

```bash
python3 scripts/build.py --python-runtime /path/to/standalone/python
```

本地构建位于 `dist/macos-build.noindex/微信读书导出助手.app`，Spotlight 会跳过该目录。安装时将应用替换到 `/Applications/微信读书导出助手.app`，可恢复的旧版副本请保存在 `.noindex` 目录或 ZIP 里。图标资源名包含文件内容摘要，更新图标时会随内容更新。脚本会编译 Swift、打包 Python 并校验临时签名，保留运行时许可证，且不会覆盖同名旧产物。重建或重新签名后，Mac 可能要求重新授权完全磁盘访问权限。

## 正式签名和公证 Mac 安装包

从 Apple Developer 账户申请 **Developer ID Application**，将证书与申请时生成的私钥安装到本机钥匙串。用下面的命令查看本机可用的签名身份。签名参数可传入完整的证书名称或其 SHA-1 指纹。

```bash
security find-identity -v -p codesigning
xcrun notarytool store-credentials weread-notary
python3 scripts/package_macos.py \
  --python-runtime /path/to/standalone/python \
  --developer-id 'Developer ID Application: Your Name (TEAMID)' \
  --notary-profile weread-notary \
  --output dist/macos-signed-2.10.2
```

`notarytool store-credentials` 在终端交互配置公证登录并保存到钥匙串。使用 Apple Account 登录公证服务时，按终端提示输入 Apple Account 的 App 专用密码和团队 ID。构建命令只需要钥匙串配置名称。

脚本沿用本地 App 构建步骤，依次为内置 Python 及扩展、外层 App 和 DMG 正式签名。App 启用 Hardened Runtime。Apple 接受公证且公证票据验证成功后，输出目录中才会出现 DMG 和 `SHA256SUMS.txt`。输出目录应使用新路径，已有产物可继续保留。

后续发布保持相同团队和 Bundle ID。第一次从临时签名切换到 Developer ID 后，在 Mac 上为新身份重新授权一次完全磁盘访问权限。申请证书和提交公证见 Apple 的[证书说明](https://developer.apple.com/help/account/certificates/create-developer-id-certificates/)和[公证说明](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution/)。

## 验证记录

Windows 使用合成数据测试队列、并发、历史、XHTML、图片、脚注和缓存快照。在一次完整书架验收中，244 本 EPUB／TXT 的正文、24,052 章、25,384 个图片资源和 45,302 处配图引用通过检查。真实书籍、数据库和账号资料不进入仓库或安装包。

Mac 的合成数据与 Swift 模型测试入口：

```bash
python3 scripts/test.py
```

缓存布局可能随微信读书更新。结构及资源校验不等于逐页排版校对，目前没有全书视觉阅读器自动化测试。

## 目录

- `src/`：SwiftUI、Python 扫描和导出代码，以及 Windows 桌面版。
- `tests/`：合成数据回归测试、Swift 测试及安装包测试。
- `installer/`：Windows 安装脚本和中文消息。
- `scripts/`：构建与打包入口。
- `icons/`：图标源码和预览。

## CLI 源码与 Python 安装

`python src/win_cli.py --help` 可运行 Windows CLI。`python -m pip install .` 会安装 `weread-exporter` 命令。AI 调用约定见 [CLI 指南](CLI.md)。GUI 和 CLI 通过 `installer/windows.spec` 构建为两个共享运行环境的可执行文件。

Windows 桌面优先使用本机的 WebView2 Evergreen Runtime。运行时缺失时会使用兼容界面，导出和记录仍走同一套逻辑。[WebView2 运行时下载](https://developer.microsoft.com/microsoft-edge/webview2/)
