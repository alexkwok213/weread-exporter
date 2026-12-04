<div align="center">
<img src="icons/preview-256.png" width="112" alt="微信读书导出助手图标">

# 微信读书导出助手

把电脑上已下载的微信读书书籍导出为 EPUB，保留正文、目录、封面和配图。

</div>

支持 Windows 和 Mac。安装包自带运行环境，无需安装 Python 或使用命令行。使用前，请先在微信读书中下载目标书籍。

## 1. 下载适合你电脑的版本

| 你的电脑 | 下载 | 使用要求 |
| --- | --- | --- |
| Windows 10／11，64 位（x64） | **[Windows 安装包（.exe，推荐）](https://github.com/alexkwok213/weread-exporter/releases/latest/download/WeReadExporter-Windows-x64-Setup.exe)** | 微信读书须通过应用宝电脑版安装 |
| Mac，M 系列芯片，macOS 13 或更新版本 | **[Mac 安装包（.dmg，2.5.2）](https://github.com/alexkwok213/weread-exporter/releases/download/v2.5.2/WeReadExporter-2.5.2-macOS-arm64.dmg)** | 使用 Mac 版微信读书 |

下载这些公开安装包**无需登录 GitHub**。

Windows 也提供[免安装 ZIP 版](https://github.com/alexkwok213/weread-exporter/releases/latest/download/WeReadExporter-Windows-x64-Portable.zip)。所有版本可在[发布页 Releases](https://github.com/alexkwok213/weread-exporter/releases)找到，展开 **Assets（下载附件）** 即可看到文件列表。发布页中的 `Source code` 是供开发者使用的源码包。

目前未提供 Intel Mac 安装包。Windows 版适用于应用宝电脑版内的微信读书，网页版和其他安卓模拟器暂不支持。

## 2. 安装并准备书籍

### Windows

1. 下载上表中的 Windows 安装包，双击 `WeReadExporter-Windows-x64-Setup.exe`。
2. 按中文安装向导点击「下一步」→「安装」→「完成」。安装时可选择创建桌面快捷方式，之后也可从开始菜单搜索「微信读书导出助手」。
3. 如果还没有电脑版应用宝，先到[应用宝官网下载](https://sj.qq.com/download)并安装，再在应用宝里搜索「微信读书」并安装。
4. 打开应用宝里的微信读书，登录自己的账号，进入书架。
5. 点击书架右上角「选择」，勾选要导出的书，或点击「全选」；再点击「下载到本地」→「开始下载」。**等待下载完成。**

使用免安装版时，右键 ZIP 文件选择「全部解压」，进入解压后的 `WeReadWindows` 文件夹，再双击 `WeReadWindows.exe`。请保留同文件夹中的 `_internal` 等文件，与主程序一起使用。

### Mac

1. 下载并打开 `.dmg`，把「微信读书导出助手」拖入「应用程序」文件夹，再从「应用程序」中打开。
2. 当前 Mac 包尚未经过 Apple 公证。若首次打开被系统拦截，请按 [Apple 官方说明](https://support.apple.com/zh-cn/102445)核对来源并处理。
3. 打开「系统设置」→「隐私与安全性」→「完全磁盘访问权限」，添加「微信读书导出助手」。退出助手，再重新打开，让授权生效。
4. 打开 Mac 版微信读书，进入目标书籍，点击阅读界面右上角「···」，下载这本书，并确认菜单显示「下载完成」。

[观看 Mac 中文使用演示（约 45 秒）](https://github.com/alexkwok213/weread-exporter/releases/download/v2.5.2/WeReadExporter-2.5.2-demo-zh.mp4)

## 3. 导出书籍

**想手动挑选书籍或先更改保存位置时，打开助手后先取消勾选「自动导出」。** 等扫描或当前任务结束后，再设置导出目录。

1. 打开「微信读书导出助手」，等待读取本机书籍。首次检查较大的书架可能需要几分钟。
2. 底部显示实际的**导出位置**，默认是用户「下载」文件夹内的「微信读书导出」。点击「更改」可选择新位置；扫描或导出期间该按钮暂不可用。更改位置影响之后的导出，已有 EPUB 保留在原位置。
3. **自动导出默认开启**：完整且稳定的下载会自动排队。想手动挑选时，先取消勾选「自动导出」，进入「待导出」，点击某本书的「导出」。
4. 批量操作时，可输入书名或作者筛选，再点击「导出当前列表」。它只处理当前筛选结果中正文完整、尚未导出的书，已导出和未就绪的书会跳过。底部会显示进度；「停止排队」会停止安排后续任务，正在导出的书会继续完成。
5. 状态变为「已导出」后，点击该行的「查看文件」。也可点击底部「打开文件夹」，查看当前导出文件夹中的 EPUB。

「同时导出」默认是 3 本，可调整为 1–8 本。导出位置、设置和导出记录会自动保存。

## 4. 打开导出的书

导出文件以 `.epub` 结尾。可以用支持 EPUB 的阅读器打开，例如 [Thorium Reader](https://www.edrlab.org/software/thorium-reader/)。如果电脑提示没有打开方式，先安装阅读器，再在阅读器中导入 EPUB。

阅读器会保存自己的书籍副本。重新导出后，需要在阅读器里重新导入新文件，才能看到更新后的封面和内容。

## 5. 让 AI 或脚本操作（Windows CLI）

Windows 安装包同时包含桌面版和命令行工具。只用 CLI 时，也可以[下载独立 CLI ZIP](https://github.com/alexkwok213/weread-exporter/releases/latest/download/WeReadExporter-Windows-x64-CLI.zip)，解压整个 `WeReadCLI` 文件夹即可使用，无需安装 Python。

在微信读书中完成登录和离线下载后，让 AI 调用 `weread-exporter.exe`。使用安装包的默认安装位置时，PowerShell 示例：

```powershell
$cli = "$env:LOCALAPPDATA\Programs\WeReadExporter\weread-exporter.exe"
& $cli --help
& $cli status
& $cli scan
& $cli export --all
```

`status` 快速读取已有导出历史；`scan` 检查本机书籍并返回 ID；`export` 执行导出。业务命令默认返回 JSON，AI 可以读取书籍状态、文件路径、错误及退出码。`export --id` 可以只导出指定书籍。

执行 CLI 导出前，请先退出桌面助手；只读的 `status` 和 `scan` 可以与新版桌面助手同时使用。如果只打算使用 CLI，可在安装完成时取消「启动微信读书导出助手」。

完整安装方式、按书名筛选、按 ID 导出、JSON 格式和退出码见 [AI／CLI 使用指南](docs/CLI.md)。

## 常见问题

| 遇到的情况 | 可以这样处理 |
| --- | --- |
| 列表没有书 | Windows 先确认使用的是应用宝电脑版里的微信读书，并已下载书籍；Mac 先确认已完成授权。然后点击「刷新书籍」。 |
| 一直显示「正在读取」 | 较大书架首次校验需要几分钟。可以先查看已保留的历史导出记录，等待本次扫描完成。 |
| 显示「未就绪」 | 选中该书查看窗口下方的说明，再回到微信读书完成离线下载，等下载结束后刷新。 |
| 显示「导出失败」 | 选中书籍查看具体原因。配图需要联网，网络恢复后可以点击「重试」。其他书仍会继续处理。 |
| 书已下架，或微信读书不允许下载 | 需要先有可用的本机离线正文，助手才能导出；仅加入书架不会自动拥有完整缓存。 |
| 提示使用默认背景／排版 | 部分缓存保留了失效的装饰背景引用或缺少原样式。助手会在书籍详情中记录提示，并保留可用正文。 |
| EPUB 没有更新封面 | 从导出目录找到新文件，在阅读器中重新导入；阅读器内已有的副本不会自动更新。 |
| 可以卸载或升级吗 | 可以。安装新版前先关闭助手。升级和卸载都保留已导出的 EPUB 及用户设置；微信读书原缓存也不会被修改。 |

仍然遇到问题时，可在 [Issues](https://github.com/alexkwok213/weread-exporter/issues)提供系统版本、微信读书安装方式和窗口里的错误文字。请勿上传书籍正文、导出的 EPUB、账号信息或缓存数据库。

## 数据与适用范围

这是非官方工具，只读处理本机已经下载的 EPUB／TXT 缓存，输出格式为 EPUB。程序不会修改微信读书原缓存，也不要求向助手提供账号密码。补充封面和配图时会访问微信读书的图片服务；书籍正文和账号缓存不会上传。

请仅处理自己有权访问和使用的内容。PDF 缓存暂不支持。漫画等图文书只要以完整的 EPUB 缓存保存，就可按普通书籍导出。

## 给开发者

源码运行、测试、Windows 安装包构建和 Mac 构建方法见[开发说明](docs/DEVELOPMENT.md)。

项目代码采用 [MIT License](LICENSE)，书籍内容及微信读书品牌权利归相应权利人所有。
