本页提供 Windows 10／11 64 位版的安装包、免安装包和 CLI 包。程序内置运行环境，无需安装 Python。

## 下载哪个文件

- **推荐安装版**：`WeReadExporter-Windows-x64-Setup.exe`，双击后按中文向导安装，会添加开始菜单入口，并可创建桌面快捷方式。
- **免安装版**：`WeReadExporter-Windows-x64-Portable.zip`，先解压整个压缩包，再打开文件夹中的 `WeReadWindows.exe`。
- **供 AI／脚本使用**：`WeReadExporter-Windows-x64-CLI.zip`，解压后调用 `WeReadCLI/weread-exporter.exe`，无需 Python；安装版也包含 CLI。
- `SHA256SUMS.txt` 是下载文件的校验信息。

## 第一次使用

1. 安装[应用宝电脑版](https://sj.qq.com/download)，在里面搜索并安装「微信读书」。
2. 在微信读书中登录，进入书架，点击「选择」→勾选书籍或「全选」→「下载到本地」→「开始下载」，等下载完成。
3. 打开「微信读书导出助手」。默认开启自动导出，完整下载的书籍会排队处理；也可关闭自动导出后手动选择。
4. 在「已导出」中点击「查看文件」，找到 EPUB。底部「打开文件夹」可查看全部导出文件。

适用的微信读书是**应用宝电脑版内安装的版本**。完整步骤和常见问题见 [README](https://github.com/alexkwok213/weread-exporter#readme)。

## Mac 用户

现有 Mac 安装包仍可使用：[下载 macOS 2.5.2 安装包（M 系列芯片）](https://github.com/alexkwok213/weread-exporter/releases/download/v2.5.2/WeReadExporter-2.5.2-macOS-arm64.dmg)。

程序只读处理本机缓存。导出目录和设置会保留，卸载程序不会删除已导出的书籍。

## AI／CLI 调用

新增 `weread-exporter status`、`scan` 和 `export`，支持 JSON 结果、退出码、按 ID／批量导出与共享历史。CLI 导出前退出桌面助手，读取类命令可并用。完整安装和调用方式见 [CLI 指南](https://github.com/alexkwok213/weread-exporter/blob/main/docs/CLI.md)。
