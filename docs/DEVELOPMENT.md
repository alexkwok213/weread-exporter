# 开发说明

普通用户请从 [README](../README.md) 的下载入口安装，无需执行以下命令。

## Windows 源码运行

要求 Windows 10／11 64 位、带 tkinter 的 Python 3.12，以及通过应用宝 Androws 安装的微信读书。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-windows.txt
.\.venv\Scripts\python -m unittest discover -s tests -p "windows_*.py" -v
.\.venv\Scripts\python src\win_desktop.py
```

扫描器只读打开 Androws 虚拟磁盘，不挂载磁盘。数据库和 WAL 在经过校验的临时副本上读取；单本异常不会阻断其他书。导出支持 Android 加密 `.res` 包和 TXT 转 EPUB，使用本机缓存所属账号标识还原包头密码并校验 ZIP CRC，不需要登录凭据。

## Windows 安装包与免安装版

安装 [Inno Setup 6](https://jrsoftware.org/inno-setup/downloads)，关闭正在使用的同一份构建程序，然后运行：

```powershell
.\.venv\Scripts\python -m pip install pyinstaller==6.22.3
.\.venv\Scripts\python -m PyInstaller --noconfirm installer/windows.spec
.\.venv\Scripts\python scripts/package_windows.py --version 2.7.0
.\.venv\Scripts\python tests/windows_installer_smoke.py dist/windows-release/WeReadExporter-Windows-x64-Setup.exe
```

若编译器未安装到默认路径，使用 `--iscc C:/path/to/ISCC.exe` 指定。`--version` 使用三段数字版本。产物位于 `dist/windows-release/`：

- `WeReadExporter-Windows-x64-Setup.exe`：仅为当前用户安装，提供中文向导、开始菜单及可选桌面快捷方式。
- `WeReadExporter-Windows-x64-Portable.zip`：包含完整程序目录及依赖。
- `WeReadExporter-Windows-x64-CLI.zip`：仅命令行入口，共享自带的运行环境。
- `SHA256SUMS.txt`：安装包与各 ZIP 的 SHA-256。

安装与卸载测试在 `build/` 内的隔离目录进行，校验全部运行文件、启动程序，并确认卸载保留用户设置和导出文件。中文安装消息来自 [Inno Setup 6.7.4 的简体中文翻译](https://github.com/jrsoftware/issrc/blob/is-6_7_4/Files/Languages/Unofficial/ChineseSimplified.isl)，保留了原作者说明。

## 发布 Windows 版本

`.github/workflows/windows.yml` 对 PR 和 main 执行功能测试、程序打包、安装包编译与安装／启动／卸载测试。只有上述检查全部通过的 `v*` 标签才会把安装包、ZIP 和校验文件发布到 Releases。

```powershell
git tag v2.7.0
git push origin v2.7.0
```

发布前更新 `src/win_cli.py` 中的 `__version__`，并同步 CLI 指南的版本示例。标签版本用于安装包显示版本。发布任务独立授予 `contents: write`，其他构建任务只读仓库。下载地址使用固定附件名，因此 README 中的 Windows 直接下载链接会指向最新版。

## macOS 命令行

要求 macOS、Python 3.10+，以及本机已下载书籍的微信读书。此命令行入口供 Mac 使用；Windows 的命令行入口见 [CLI 指南](CLI.md)。

```bash
python3 src/worker.py scan
python3 src/worker.py export --id '账号数字:书籍数字'
python3 src/worker.py export --id '账号数字:书籍数字' --output "$HOME/Downloads/MyBooks"
```

默认输出为 `~/Downloads/微信读书导出`。运行 `python3 src/worker.py --help` 查看选项。状态和补充图片缓存保存在 `~/Library/Application Support/WeReadExporter/`。若系统拒绝读取缓存，需为运行命令的终端授权完全磁盘访问权限并重启终端。

## 构建 Mac 应用

需要 Xcode Command Line Tools，以及可搬移的独立 Python 运行时。普通 Homebrew Python 或带有外部绝对链接的虚拟环境不能直接分发。可使用 [python-build-standalone 的 install_only 运行时](https://github.com/astral-sh/python-build-standalone/releases)。

```bash
python3 scripts/build.py --python-runtime /path/to/standalone/python
```

产物为 `dist/微信读书导出助手.app`。脚本会编译 Swift、打包 Python 并校验临时签名，保留运行时许可证，且不会覆盖同名旧产物。重建或重新签名后，Mac 可能要求重新授权完全磁盘访问权限。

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

`python src/win_cli.py --help` 可运行 Windows CLI；`python -m pip install .` 会安装 `weread-exporter` 命令。AI 调用约定见 [CLI 指南](CLI.md)。GUI 和 CLI 通过 `installer/windows.spec` 构建为两个共享运行环境的可执行文件。
