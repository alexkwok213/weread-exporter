<div align="center">
  <img src="icons/preview-256.png" width="96" alt="微信读书导出助手图标">

  <h1>微信读书导出助手</h1>

  <p>把电脑上已下载的微信读书书籍导出为 EPUB、PDF、Markdown（含配图）或 TXT。</p>

  <a href="#下载">下载</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="CHANGELOG.md">更新日志</a> ·
  <a href="#命令行">CLI 指南</a>
</div>

## 下载

| 平台 | 安装包 | 使用要求 |
| --- | --- | --- |
| **Windows 10／11 x64** | [安装版（EXE，v2.9.3）][windows-setup] · [免安装版（ZIP）][windows-portable] | 应用宝电脑版内安装的微信读书 |
| **macOS 13+，Apple Silicon（M 系列）** | [安装版（DMG，v2.10.5）][mac-download] | Mac 版微信读书及完全磁盘访问权限 |

安装包自带运行环境，下载公开附件无需登录 GitHub。Windows 另有[独立 CLI ZIP][windows-cli]。逐版更新说明、下载附件和校验信息见 [GitHub Releases][releases]，其中 `Source code` 压缩包供源码构建使用。

Windows 最新版 [v2.9.3][windows-release] 新增 PDF 导出。打开窗口底部的「导出格式」，选择 PDF，单本、批量和自动导出都会使用这个格式。Windows 缺少 WebView2 运行时时，助手会打开兼容界面。

Mac 最新版 [v2.10.5][mac-release] 改进了单图封面的排版。PDF 封面独占第一页，目录从第二页开始。EPUB 封面在阅读器中等比居中显示。

网页版微信读书、其他安卓模拟器和 Intel Mac 暂未支持。

## 快速开始

**下载书籍 → 打开助手 → 找到导出文件。** 已下载的本机正文是导出的前提。

### Windows

1. 安装[应用宝电脑版](https://sj.qq.com/download)，在应用宝内安装并登录「微信读书」。
2. 在微信读书的书架点击「选择」，勾选目标书籍。点击「下载到本地」和「开始下载」，等待下载完成。
3. 双击 EXE 按向导安装，再从开始菜单打开「微信读书导出助手」。使用 ZIP 时先完整解压，再双击 `WeReadWindows.exe`，保留同目录下的 `_internal`。

**Windows 中文操作教程（56 秒）**演示刷新书单、选择格式、导出及查看文件。

https://github.com/user-attachments/assets/71bf42ed-2285-4180-b315-e679eeaef6c0

### macOS

1. 打开 DMG，把「微信读书导出助手」拖到「应用程序」文件夹，再从那里打开。当前 DMG 尚未经过 Apple 公证。首次打开遇到系统提示时，请核对下载来源并参考 [Apple 官方说明](https://support.apple.com/zh-cn/102445)。
2. 在「系统设置 → 隐私与安全性 → 完全磁盘访问权限」中添加助手，退出并重新打开。
3. 打开 Mac 版微信读书，在阅读界面右上角「···」中下载目标书籍，确认显示「下载完成」。

**macOS 中文下载与导出演示（2.5.2，约 45 秒）**

https://github.com/user-attachments/assets/086f5e96-04a0-4063-ba92-38f88f89d987

## 导出与查看

- **导出格式**可在窗口底部选择 EPUB、PDF、Markdown 或 TXT。单本、批量和自动导出均使用所选格式，书籍状态和记录按格式分别查看。
- **Markdown 与 TXT**直接从本机下载的章节生成。Markdown 每本书使用一个目录，保留书名、作者、章节、图注和配图，移动时请保留同目录下的 `images`。TXT 是单个 UTF-8 文件，保留文字与章节顺序。
- **PDF** 保留正文、配图和可点击的目录，文字可选中、复制和搜索。Windows 优先使用 Microsoft Edge，也支持 Google Chrome。Mac 需要在「应用程序」中安装 Google Chrome。超长书会分段排版再合并，跨段目录链接可能无法跳转。
- **封面**　Windows 和 Mac 导出的 EPUB 会将独立的单图封面等比居中，屏幕比例与原图不同时可能留白。PDF 的单图封面按原图比例铺满第一页，目录从第二页开始，后续页面使用 A4。已有文件保持原样，如需新版排版，可换一个导出目录重新导出。
- **自动导出**。Mac 版 在书库主界面提供开关，首次使用时关闭。开启后，新下载完成且缓存稳定的书籍会自动入队，切换格式时只刷新该格式的导出记录。Windows 默认开启自动导出。
- **手动导出**可进入「待导出」，按书名或作者搜索。用书籍行的导出按钮处理单本，或用批量导出按钮处理筛选结果中已就绪且尚未导出的书。
- **微信读书分组（macOS）**。左侧显示本机已下载书籍所属的微信读书书架分组。选中一组后，批量导出只处理该组当前列表中已就绪的书籍；在微信读书调整分组后，可以点「刷新书籍」。
- **进度和并发**在窗口中可查看。默认同时导出 3 本，可调整为 1–8 本。「停止排队」让正在导出的书继续完成，同时清空待处理队列。
- **保存位置**默认是用户「下载」目录下的「微信读书导出」。Windows 使用底部的「更改」，Mac 使用底部文件夹菜单中的「更改导出位置」。已有文件留在原目录。
- **查看文件**可在「已导出」列表逐本定位，也可从底部打开导出文件夹。用 [Thorium Reader](https://www.edrlab.org/software/thorium-reader/) 等 EPUB 阅读器导入文件。重新导出后，在阅读器中重新导入新文件即可查看更新。

## 命令行

### Windows

安装版也包含命令行工具。仅用于 AI 或脚本时，可下载[独立 CLI ZIP][windows-cli]并完整解压。以下是默认安装地址的 PowerShell 示例。

```powershell
$cli = "$env:LOCALAPPDATA\Programs\WeReadExporter\weread-exporter.exe"
& $cli status
& $cli scan
```

`status` 读取历史，`scan` 校验本机下载并列出书籍 ID。用 `export --id` 指定书籍，或用 `export --all` 批量导出。导出前请退出桌面助手，读取类命令可并用。安装方式、命令示例、JSON 字段和退出码见 [CLI 指南](docs/CLI.md)。

### macOS

Mac 安装版内置命令行工具。安装到「应用程序」后，可用下列方式查询和扫描书库。批量导出、格式选项和退出码见 [macOS 命令行指南](docs/DEVELOPMENT.md#macos-命令行)。

```bash
cli="/Applications/微信读书导出助手.app/Contents/Resources/weread-exporter"
"$cli" status
"$cli" scan
```

## 常见问题

| 遇到的情况 | 可以这样处理 |
| --- | --- |
| 列表没有书 | Windows 确认使用应用宝电脑版里的微信读书。Mac 确认已授权并重启助手。完成书籍离线下载后点击「刷新书籍」。 |
| Windows 自定义位置的缓存未找到 | 助手会根据应用宝安装记录和常见目录查找缓存。可通过「文件 → 选择缓存文件…」指定应用宝的 `data.vhd`，或选择「自动查找缓存」恢复自动探测。 |
| 首次读取较慢 | 大书架初次校验可能需要几分钟。已有的历史导出记录可先查看。 |
| 显示「未就绪」 | 选中书籍查看详情。回到微信读书完成离线下载，再刷新书单。 |
| 显示「导出失败」 | 查看该书的错误详情。补充配图可能需要联网，网络恢复后可点击「重试」。 |
| 书已下架或无法下载 | 助手需要可读的本机离线正文。只加入书架的书无法直接导出。 |
| 提示使用默认背景或样式 | 部分源缓存缺少样式，或装饰背景引用已失效。助手保留可用正文，并在详情中显示提示。 |
| 如何升级或卸载 | 先退出助手，再安装新版或卸载。已导出的文件、导出记录和用户设置会保留。 |

## 适用范围与反馈

这是非官方工具，只读访问本机已下载的 EPUB／TXT 缓存。可以将这两种缓存导出为 PDF，暂不支持读取原生 PDF 缓存。补充封面或配图时会访问图片服务，书籍正文和账号缓存留在本机。请仅处理自己有权使用的内容。

反馈时请提供操作系统、应用版本、微信读书安装方式和错误文字。请勿上传书籍、导出的 EPUB、账号信息或缓存数据库。提交入口在 [Issues][issues]。

历史版本与未发布改动见[更新日志](CHANGELOG.md)。源码运行、测试和发布流程见[开发说明](docs/DEVELOPMENT.md)。项目代码采用 [MIT License](LICENSE)。

[releases]: https://github.com/alexkwok213/weread-exporter/releases
[windows-release]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.9.3
[windows-setup]: https://github.com/alexkwok213/weread-exporter/releases/download/v2.9.3/WeReadExporter-Windows-x64-Setup.exe
[windows-portable]: https://github.com/alexkwok213/weread-exporter/releases/download/v2.9.3/WeReadExporter-Windows-x64-Portable.zip
[windows-cli]: https://github.com/alexkwok213/weread-exporter/releases/download/v2.9.3/WeReadExporter-Windows-x64-CLI.zip
[mac-release]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.10.5
[mac-download]: https://github.com/alexkwok213/weread-exporter/releases/download/v2.10.5/WeReadExporter-2.10.5-macOS-arm64.dmg
[issues]: https://github.com/alexkwok213/weread-exporter/issues
