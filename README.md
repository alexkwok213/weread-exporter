<div align="center">
<img src="icons/preview-256.png" width="112" alt="微信读书导出助手图标">

# 微信读书导出助手

把 Mac 上已下载的微信读书 EPUB / TXT 缓存，整理为包含正文、目录和配图的本地 EPUB。

</div>

这是一个非官方 macOS 工具。SwiftUI 提供书籍列表，Python 标准库负责读取缓存和生成 EPUB。不需要 AI API、账号密码或登录凭据。

## 使用演示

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

## Windows 版（实验性）

原项目是 macOS 应用。本仓库新增了一个跨平台的 Windows 版本：Python 导出核心可以在 Windows 上运行，界面改成本地网页（只监听 `127.0.0.1`，无需第三方依赖）。

启动方式（需要 Python 3.10+）：

```
scripts\run_windows.bat
```

或在项目根目录运行：

```
set PYTHONPATH=%CD%\src
python src\windows_app.py
```

浏览器会自动打开本地页面。界面里可以刷新书籍、搜索/筛选（含「已下载」视图）、单本或批量导出、自动导出，并更改导出目录、Mac 格式缓存根目录和 Android 缓存目录。默认 Mac 缓存根目录是 `%USERPROFILE%\WeReadCache`，也可以用环境变量 `WEREAD_CACHE_ROOT` 指定。命令行用法：

### 书库搜索与「重新提取缓存」

界面顶部的搜索框调用微信读书网页版的公开搜索接口，**无需登录**：

```
GET https://weread.qq.com/web/search/global?keyword=<书名>
→ bookId / title / author / cover / newRating / intro / price
```

能搜到书，但**不能代替微信读书下载正文**，这是有意为之：

- 没有公开的下载接口。客户端下载走 `https://res.weread.qq.com/wrco/tar_<书 key>_<章 UID>`，请求带签名并由服务端校验会员/已购权限；
- 正文是加密分段：`.res` 剥掉 56 字节头部就是 ZipCrypto 加密的 ZIP，`*.st` 是配套索引。本地能导出，是因为客户端把**一部分**书解密成了明文放在 `books/<书号>/0/`；没解密的那部分导不出（见下文「Android 版缓存导出」）；
- 自己实现下载等于绕过官方客户端抓取受版权保护的内容，违反服务条款。

所以闭环设计成：**在界面里搜到书 → 点「打开客户端」（或「复制书名」粘贴）→ 在微信读书里下载整本 → 回到界面点「重新提取缓存」→ 导出**。

- 「打开客户端」通过 Androws 启动器唤起安卓版微信读书：`AndrowsLauncher.exe --from 2 --launch-pkg-name com.tencent.weread --launch-proc-name Androws.exe`。Androws 没有注册 `weread://` 协议、adb 通道默认离线，因此**无法一键定位到某一本书**，只能打开 App。
- 「重新提取缓存」以管理员权限运行 `scripts/extract_android_cache.py`，进度写到 `%LOCALAPPDATA%\WeReadExporter\extract_status.json`，界面轮询显示，完成后自动刷新书籍列表。提取需要 `ext4` 读取库：`python -m pip install ext4`（界面会自动挑选能 `import ext4` 的解释器，也可用配置项 `extract_python` 指定）。

### 导出后打开与阅读器探测

勾选「导出后打开」（配置项 `open_after_export`）后，导出成功会立即用本机 EPUB 阅读器打开成品，方便当场验收排版。

阅读器按四级顺序探测，任一命中即用：

1. 配置项 `epub_reader`（手动指定可执行文件路径）；
2. `%LOCALAPPDATA%\Programs`、`%ProgramW6432%`、`%ProgramFiles%`、`D:\Program Files` 下的 Thorium Reader / calibre / SumatraPDF / Neat Reader；
3. 上述根目录的模糊扫描（目录名含 thorium/calibre/sumatra/neat reader）；
4. 都没有时回落到 `os.startfile()`，即走 Windows 的 `.epub` 关联。

第 4 级的结果会从注册表 `FileExts\.epub\UserChoice` 反查名字显示在界面上（例如本机的 `KWPS.EPUB.9` → **WPS Office**），所以即使没装专用阅读器，界面上也能看到「导出后用 WPS Office 打开」，而不是含糊的「系统默认程序」。专用阅读器的优势是 EPUB3 渲染更准，值得装的是 Thorium Reader（EPUB3 参考实现）和 calibre（管理书库 + 转 PDF）。

```
set PYTHONPATH=%CD%\src
python src\worker.py probe
python src\worker.py scan --cache-root "D:\path\to\MacFormatCache"
python src\worker.py export --id "账号数字:书籍数字" --cache-root "D:\path\to\MacFormatCache"
python src\worker.py scan --android-root "D:\weread-android-cache\账号数字"
python src\worker.py export --id "账号数字:书籍数字" --android-root "D:\weread-android-cache\账号数字"
```

### Android 版缓存导出

Windows 上的微信读书通常是“应用宝 Androws 安卓子系统”里的 Android 版，数据位于 `Program Files\Tencent\Androws\Image\data.vhd`（ext4 虚拟机磁盘），应用不提供普通 Windows 目录。请先用下面的脚本**只读提取**一次：

```
python -m pip install ext4
python scripts\extract_android_cache.py --output "D:\weread-android-cache"
```

脚本需要管理员权限，会复制一份 `data.vhd`、只读挂载副本并提取 `WRReader`、`books/`、`style/`、`kv/`；结束后自动卸载，不修改微信读书和原始 VHD。然后在界面「Android 缓存目录」填入 `D:\weread-android-cache\账号数字`（账号数字就是 `databases/` 下的那个数字目录名），刷新即可导出。

提取的结果是一份**静态快照**：之后微信读书再怎么下载新书，快照都不会自己更新。所以每次下载完新书都要重跑一次提取（界面上的「重新提取缓存」按钮等价于跑这个脚本，并在完成后自动刷新列表）。快照与实时数据的差距可以用时间戳直接核对：`data.vhd` 的修改时间一直在变，而快照里 `WRReader` 的时间停在提取那一刻。

逆向发现：Android 版已下载书籍有两种落盘方式，界面里的状态据此区分。

**一、明文解包（可导出）** —— 正文以明文 XHTML 落在 `books/<书号>/0/`，`WRReader` 数据库 `Chapter.files`（JSON 文件名列表）给出章节映射。命名有两种风格：

- 扁平：`0/text00000.html`（早期缓存书，书号形如 `CB_xxxxxxxx`）；
- EPUB 风格：`0/Text/cover.xhtml`、`0/Text/Section0001_0001.xhtml`（**章节名带子目录是正常的**，路径校验只拒绝绝对路径、远程 URL 和 `..`）。

**二、分段包（暂不支持）** —— `books/<书号>/0/` 只有 `Images`、`Styles`、`Text` 目录（往往只放了一两个 CSS）和一个空的 `info.txt`，正文全部留在书籍根目录的 `*.res` 里，需要客户端解密才能读。这类书会显示 `正文下载未完成（0/33）`。

`*.res` 不是自定义加密算法，剥掉 56 字节头部就是一个**标准 ZIP**：

```
4 字节   魔数 a3 44 fe 40
4 字节   条目数
4n 字节  分段覆盖的章节 id 列表（如 1,32,33,34,35，与文件名 "1,32-35.res" 完全对应）
4 字节   密钥材料长度（0x10）
16 字节  密钥材料
4 字节   固定为 0
4 字节   后续 ZIP 段长度（实测等于文件总长减 56）
```

ZIP 条目正是这本书的全部章节（`Text/*.xhtml`、`Styles/*.css`、`Images/*.jpg`），压缩方式 deflate；通用标志位 `0x0001` 置位即 ZipCrypto 加密。那 16 字节密钥材料**不是** ZIP 口令（已实测排除）。好消息是 `0/Styles/*.css`、`0/Images/*` 会以明文同时存在，且与包内同名条目等长，具备已知明文攻击的条件——但这属于待做工作，当前版本没有实现。

`1`、`2`… 这些数字目录与 `*.st`、`*.tar` 属于同一套分段索引，导出不需要它们。

#### 配图与 64 位哈希文件名（已解出映射）

书内配图存放在 `books/<书号>/` 下（仅限已明文解包的书；分段包里的图仍在 `*.res` 内），文件名是 64 位十六进制，例如 `0e095570316ec3a45b3fd9ccdf1229e613e9639e97b8e797fcbeda17aeab1865`。已确认这个名字**不由图片 URL 推导**：

- md5 / sha1 / sha224 / sha256 / sha384 / sha512 / sha3 / blake2 / sm3，覆盖 URL 全串、去掉协议、host+path、path、文件名、去扩展名、`http://` 变体、大小写变体、UTF-8/UTF-16LE/UTF-16BE/GBK 编码，以及双层链式哈希与「哈希+书号/账号/分隔符」拼接，**全部 0 命中**；
- 也不是图片字节的摘要；
- `WRReader`、`WRBook` 及其 `-wal`/`-shm`、`kv/` 下各 LevelDB（含 `ChapterHtmlElement`、`BookHtmlElement`、`ReactStorage`）按十六进制串和原始 32 字节摘要双重检索，**均无记录**。

它是服务端下发的资源 ID，随每章的资源包 `https://res.weread.qq.com/wrco/tar_<书 key>_<章 UID>` 下发，客户端按**包内条目顺序**对应本章第 k 张图（运行日志 `BookDownloadService: save image time: ..., uid:N archiveSize:M` 可逐条印证：`archiveSize` 与该章图片文件大小/大小之和完全相等）。

因此离线导出的做法是复现客户端自己的规则（`src/image_match.py`）：

1. 正文 `<img>` 带原始像素几何（`data-w` 与 `data-ratio`/`data-w-new`），据此还原 (宽, 高)；
2. 按精确几何分组，同组内按文件创建顺序（`_image_index.json` 记录的 inode 与纳秒级 mtime，提取脚本会自动写出并保留 mtime）对应到阅读顺序；
3. 几何缺失或数量不匹配时退化为最近几何/顺序匹配。

实测《亲密关系的秘密》：21 章、110,808 字、**7 张配图全部离线内嵌、0 缺失**，且逐章映射与运行日志推断的结果完全一致。只有当同一本书里两张图几何完全相同、又无法从文件顺序区分时，才可能互换（概率极低，且不影响可读性）。

当前限制：

- 只有 `0/` 下能找到**全部**章节明文文件的 EPUB 才能导出；章节仍留在 `*.res` 分段包里的书会显示 `正文下载未完成（0/N）`，程序不会去猜或补；
- 界面读的是提取出来的**快照**，不是实时 VHD。**每次在微信读书里新下载书籍后，必须重新运行提取脚本（或点界面「重新提取缓存」），再刷新书籍列表**——只点「刷新书籍」看不到新书，这是最容易误会的一点；
- 书架表列出全部藏书，只有下载过的才会出现 `books/<书号>/` 目录，所以大量书籍显示「未下载到本机」属正常；
- PDF、网页版微信读书不在支持范围内。

## 先用命令行试一下

要求 macOS、Python 3.10+，以及已在本机下载 EPUB 或 TXT 书籍的微信读书应用。Mac 版实测环境为 Apple Silicon；网页微信读书和 PDF 书籍不在支持范围内。Windows 版请按上一节操作。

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
| 点「刷新书籍」没反应 | 刷新期间按钮会变成「刷新中…」；若页面顶部出现红色提示条，说明本地服务已停止或正在重启，点提示条里的「重试」即可，不必重开浏览器 |
| 界面显示的书籍数对不上书架 | 「未下载到本机」是正常状态：书架表列出全部藏书，只有下载过的才会出现 `books/<书号>/` 目录 |

缓存布局属于微信读书内部实现，后续版本可能变化。识别完整缓存和结构验证，不等于逐页校对排版；目前没有自动化视觉阅读器测试。

## 数据与网络

只读取当前用户的微信读书缓存和目录数据库，不修改源书籍。导出时会优先使用本地配图；缺图时可请求微信读书的 `res.weread.qq.com` 图片地址。没有分析统计或第三方上传功能。

仓库不包含书籍正文、导出的 EPUB、账号数据、真实缓存、Python 运行时或构建好的应用。请仅处理您有权访问和使用的内容；书籍和微信读书品牌权利归相应权利人所有。

## 开发与测试

```bash
python3 scripts/test.py
```

测试使用合成正文和小图片，覆盖 TXT 章节映射、缺章与损坏缓存、根目录与 `.html` 布局、图片网址占位、空格实体、重复属性、路径限制，多进程并发、同名书籍防覆盖和导出记录合并，以及 Swift 列表筛选、三路批量导出、取消和权限错误处理；不需要真实书库。Windows 上会跳过 Swift 测试，并额外运行 AES-CBC、文件锁兼容性测试、Android 图片几何还原与「同几何按顺序配对」的映射测试，以及 Android 章节路径映射（含嵌套 `Text/x.xhtml`、绝对路径与 `..` 拒绝）和书架搜索、启动器、提取状态机、EPUB 阅读器探测。

界面部分的刷新流程用 Node 跑页面内联脚本验证：`tests/ui_refresh_harness.js` 搭了一个最小 DOM 桩，分别模拟「服务正常」和「服务已停止」两种情况，断言刷新按钮会恢复可用、错误提示条会出现并可重试——这正是过去「点刷新没反应」的成因，因此固化成回归测试（没装 Node 时自动跳过）。

```text
src/        SwiftUI 界面、Python 扫描与导出核心、Windows 本地网页界面
tests/      合成数据回归测试、Swift 模型测试、Windows 兼容性测试与界面刷新流程的 Node 桩
scripts/    Mac 构建与测试入口、Windows 启动脚本、Android 缓存只读提取脚本
icons/      图标生成源码及预览
```

## 许可证

项目代码采用 [MIT License](LICENSE)。书籍内容、微信读书品牌及随应用使用的 Python 运行时不因本许可证而改变其原有权利或许可。
