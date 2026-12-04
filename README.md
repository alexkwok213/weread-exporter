<div align="center">
<img src="icons/preview-256.png" width="112" alt="微信读书导出助手图标">

# 微信读书导出助手

把本机已下载的微信读书缓存，整理为包含正文、目录和配图的本地 EPUB。支持 macOS 和 Windows 上的应用宝 Androws。

</div>

这是一个非官方工具。macOS 使用 SwiftUI 界面，Windows 使用独立的 Python 桌面界面。不需要 AI API、账号密码或登录凭据。

## Windows 桌面版

适用于 Windows 上通过应用宝 Androws 安装的微信读书。程序只读扫描本机虚拟磁盘，不挂载磁盘，也不修改原书。扫描时会在临时目录中读取书库数据库的副本，结束后删除副本。

1. 在微信读书中下载书籍，等下载结束后打开导出助手，点击「刷新书籍」。
2. 在「待导出」分类中点击书籍所在行的「导出」，或搜索书名／作者后点击「导出当前列表」。
3. 状态变成「已导出」后，点击该行的「查看文件」，在资源管理器中定位 EPUB。底部可更改导出位置并打开文件夹。

Windows 界面采用与 Mac 版相同的布局和操作，包含「全部／待导出／未就绪／已导出／导出失败」分类与计数、多关键词搜索、未导出优先／书名排序、逐本导出与失败重试。批量导出提供进度和「停止排队」，正在导出的任务会继续完成。

「同时导出」支持 1–8 本，默认 3 本，调整会立即影响后续任务。自动导出默认开启，每 15 秒检查一次，连续两次检查内容稳定后排队，失败后等待 120 秒再自动重试。导出目录、并发设置、自动导出开关和失败记录会保存在本机，刷新或重开程序不会重复导出相同缓存，原缓存移除后仍能查看已保留的 EPUB。

Windows 版支持 EPUB、TXT 和 Android 加密分段包（`.res`），TXT 会整理成带完整目录的 EPUB。导出时使用本机缓存所属账号标识，按 Android 格式还原包头密码，再解开 ZIP 并校验 CRC。密码和正文只在内存中处理。程序不会要求输入登录凭据，也不会把缓存、账号标识或正文上传到服务器。

导出优先使用本机书目提供的正式封面，替换原封面页的占位图；缺少封面页时补充封面页。书目无封面地址时使用原书封面页中的图片。生成 EPUB 3 的 `cover-image`、兼容封面元数据和封面导航，供 Thorium 等阅读器显示书架缩略图。已导入阅读器的旧副本需要重新导入修复后的文件，阅读器自己的书库副本不会随导出目录中的文件自动更新。

导出时可能需要联网读取正文引用的微信读书配图。批量导出遇到单本失败时会继续处理其他书。缺章、损坏的分段包和错误账号都会报告错误，不生成残缺 EPUB。已在本机完整书架的 244 本 EPUB／TXT 上逐本验证正文、目录、封面及资源引用，覆盖 24,052 章和 25,384 个图片资源。Windows 的权限入口使用「查看缓存位置」和「显示此应用」。

支持还原图片网址占位文件，按实际图片格式写入媒体类型，并修复缓存章节改名后能定位到唯一锚点的脚注链接。兼容未转义的 `&` 和无对应起始标签的冗余结束标签；截断、标签交错和冲突的重复属性仍会报错。版权页失效的装饰背景、以及客户端提供源文件异常提示时缺失的样式，可使用默认背景／排版，具体提示保存在书籍详情和导出历史中。正文图片继续检查完整性。

大型书架首次扫描可能需要数分钟。同一进程后续扫描对原始分段包字节和目录信息保持一致的书籍复用已校验结果，导出前仍会再次检查源内容。

### Windows 源码运行和打包

GitHub 会在每次合并后自动测试和打包。可在 [Windows 构建记录](https://github.com/alexkwok213/weread-exporter/actions/workflows/windows.yml) 中下载成功运行的 `WeReadWindows` 附件，解压后双击 `WeReadWindows.exe` 启动。下载 Actions 附件需要登录 GitHub。

在项目根目录使用 PowerShell 和带有 tkinter 的 Python 3.12。运行以下命令即可安装依赖、执行测试并打开桌面版。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-windows.txt
.\.venv\Scripts\python -m unittest discover -s tests -p "windows_*.py" -v
.\.venv\Scripts\python src\win_desktop.py
```

如需打包，关闭旧版程序后执行以下命令。分发时保留整个 `dist\WeReadWindows` 目录，双击其中的 `WeReadWindows.exe` 启动。

```powershell
.\.venv\Scripts\python -m pip install pyinstaller==6.22.3
.\.venv\Scripts\python -m PyInstaller --windowed --onedir --name WeReadWindows --specpath build --collect-all ext4 src\win_desktop.py
```

## macOS 使用演示

https://github.com/user-attachments/assets/086f5e96-04a0-4063-ba92-38f88f89d987

1. 在 Mac 版微信读书中打开一本书，点阅读界面右上角的「···」，确认菜单里显示「下载完成」。
2. 打开导出助手，点击「刷新书籍」。开启「自动导出」后，助手会处理已下载完整的书籍。也可以点书名所在行的「导出」。
3. 在助手里搜索书名。状态变成「已导出」后，点击该行的「查看文件」，即可在访达中找到对应的 EPUB。

## 下载安装

DMG 支持 **Apple Silicon（M 系列）和 macOS 13 或更新版本**。应用内置 Python，无需安装 Xcode 或单独安装 Python。

1. 在最新版发布页的 **Assets** 中下载并打开以 `macOS-arm64.dmg` 结尾的文件。[GitHub Releases](https://github.com/alexkwok213/weread-exporter/releases/latest)
2. 将「微信读书导出助手」拖入「应用程序」，再从「应用程序」打开。
3. 当前安装包尚未经过 Apple 公证。若首次打开被拦截，请确认安装包来自本项目的发布页，再到「系统设置 → 隐私与安全性」选择「仍要打开」。[Apple 官方说明](https://support.apple.com/zh-cn/102445)
4. 在「系统设置 → 隐私与安全性 → 完全磁盘访问权限」添加此应用，退出并重新打开，点击「刷新书籍」。

## 能做什么

- 自动发现本机缓存，显示下载是否完整、导出结果和失败原因；源缓存被移除后，仍保留有本地 EPUB 文件的历史导出记录。
- 按书名或作者搜索、按状态筛选，单本或批量导出；批量同时处理数量可在界面选择 1–8 本，默认 3 本。
- TXT 缓存按目录中的章节 UID 读取，按章节顺序转换为 EPUB，保留正文空格与段落换行。
- 可选自动导出：新安装默认开启，每 15 秒检查一次稳定且完整的缓存，将所有符合条件的书排队，按界面选择的数量（1–8 本，默认 3 本）同时导出，完成一本即补入下一本；单本失败后继续处理其余书籍，失败项至少等待 120 秒再重试。
- 保留正文和目录，嵌入配图，并在保存前验证 ZIP、XML 和本地资源引用。
- 支持 `Text/` 或书籍根目录中的 `.xhtml`、`.html` 正文，以及 `Styles/`、`css/`、`wereadstyle/` 样式。
- 兼容图片网址占位缓存、`&nbsp;`、`&ensp;` 等 XHTML 命名字符和值相同的重复 `data-*` 属性。缺失的列表装饰图使用 CSS 原有文字符号回退；正文未使用的简单类样式若引用不存在的图片，会从导出副本移除。实际使用的资源仍严格检查，源缓存不变。

## 先用命令行试一下

要求 macOS、Python 3.10+，以及已在本机下载 EPUB 或 TXT 书籍的微信读书应用。当前实测环境为 Apple Silicon；Windows、网页微信读书和 PDF 书籍不在支持范围内。

```bash
git clone https://github.com/alexkwok213/weread-exporter.git
cd weread-exporter
python3 src/worker.py scan
```

扫描返回 JSON。找到需要导出的书籍 `id` 后，替换下面的示例值：

```bash
python3 src/worker.py export --id '账号数字:书籍数字'
```

默认导出到 `~/Downloads/微信读书导出`。指定目录：

```bash
python3 src/worker.py export --id '账号数字:书籍数字' --output "$HOME/Downloads/MyBooks"
```

运行 `python3 src/worker.py --help` 查看选项。状态和补充配图缓存默认保存在 `~/Library/Application Support/WeReadExporter/`，不会写回微信读书源文件。

如果系统拒绝读取微信读书缓存，请为运行命令的终端应用授权完全磁盘访问权限，然后重新启动终端。

## 从源码构建 Mac 应用

需要 Xcode Command Line Tools（`xcode-select --install`）和**可搬移的独立 Python 运行时**。普通 Homebrew Python 或带外部绝对链接的虚拟环境不能直接作为随应用分发的运行时。

可从 [python-build-standalone 官方 Releases](https://github.com/astral-sh/python-build-standalone/releases) 获取适合机器架构的 CPython `install_only` 包，解压后将包含 `bin/`、`lib/` 的目录传入构建脚本：

```bash
python3 scripts/build.py --python-runtime /path/to/standalone/python
```

构建产物为 `dist/微信读书导出助手.app`。脚本会编译 Swift、打包 Python，并验证本地临时签名；请保留 Python 运行时自带的许可证文件。脚本不会覆盖已有的同名构建产物。

将应用放入「应用程序」，启动后：

1. 在「系统设置 → 隐私与安全性 → 完全磁盘访问权限」添加这一份应用。
2. 退出并重新打开应用，点击「刷新书籍」。
3. 等待书籍在微信读书中下载完整后，点击「导出」。

“同时导出”选项会自动保存。任务处理中调高上限会立即补入任务；调低上限不会中断已开始的导出，后续按新上限运行。

**重新构建或重新签名后，macOS 可能要求移除旧授权条目再重新添加。** 请避免同时运行多个同名副本。

## 常见情况

| 现象 | 怎么处理 |
| --- | --- |
| 无法读取缓存 | 检查运行的应用与完全磁盘访问权限中的副本是否一致；重新授权后重启 |
| 正文未下载完整 | 回到微信读书完成下载，再刷新 |
| 配图下载失败 | 检查网络后重试；失败时不会保存不完整 EPUB |
| 目录或缓存格式不支持 | 提交错误文本和目录结构；不要上传书籍正文、数据库或账号数据 |

缓存布局属于微信读书内部实现，后续版本可能变化。识别完整缓存和结构验证，不等于逐页校对排版；目前没有自动化视觉阅读器测试。

## 数据与网络

只读取当前用户的微信读书缓存和目录数据库，不修改源书籍。导出时会优先使用本地配图；缺图时可请求微信读书的 `res.weread.qq.com` 图片地址。没有分析统计或第三方上传功能。

仓库不包含书籍正文、导出的 EPUB、账号数据、真实缓存、Python 运行时或构建好的应用。请仅处理您有权访问和使用的内容；书籍和微信读书品牌权利归相应权利人所有。

## 开发与测试

```bash
python3 scripts/test.py
```

测试使用合成正文和小图片，覆盖 TXT 章节映射、缺章与损坏缓存、根目录与 `.html` 布局、图片网址占位、空格实体、重复属性、路径限制，多进程并发、同名书籍防覆盖和导出记录合并，以及 Swift 列表筛选、三路批量导出、取消和权限错误处理；不需要真实书库。

```text
src/        SwiftUI 界面、Python 扫描与导出核心
tests/      合成数据回归测试与 Swift 模型测试
scripts/    构建和测试入口
icons/      图标生成源码及预览
```

## 许可证

项目代码采用 [MIT License](LICENSE)。书籍内容、微信读书品牌及随应用使用的 Python 运行时不因本许可证而改变其原有权利或许可。
