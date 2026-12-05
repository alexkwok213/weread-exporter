# 更新日志

每个条目记录对使用者有影响的变更。已发布版本的安装包与校验信息见 [GitHub Releases](https://github.com/alexkwok213/weread-exporter/releases)。

## [未发布]

这些改动已进入开发工作区，将随之后的发行版提供。

### 新增

- Windows 顶栏新增「文件」「编辑」「视图」「帮助」菜单。可从「帮助」查看版本信息、检查 GitHub 上的 Windows 更新并打开发布页。

### 改进

- Windows 桌面重新布局书库侧栏、搜索和导出设置。顶栏菜单支持悬停切换、键盘导航与 Esc 关闭。
- 窗口先绘制，再启动首次扫描。书目仅渲染可见行，缓存内容未变时复用校验结果。
- Windows 文本按系统 DPI 绘制。Windows 安装包与窗口使用多尺寸 EXP 图标，macOS 项目中的图标资源也已更新。

### 修复

- 点击菜单外关闭或悬停切换到另一顶栏菜单后，旧按钮恢复普通状态。将指针拖出菜单再松手会取消当前选择。
- 搜索、切换分类或排序后从结果第一条开始显示。按住书目的导出按钮再滚动时，取消对已换行书目的点击。

## [2.7.0] - 2026-12-05

本版为 Windows 增加命令行工具，便于 AI 和脚本查询书架与导出结果。

### 新增

- `weread-exporter` 支持 `status`、`scan` 和 `export`。结果以 JSON 返回，提供退出码、书籍状态与 EPUB 路径。
- 支持按书籍 ID 导出、批量导出与控制并发。桌面安装包内置 CLI，也提供可独立解压使用的 CLI ZIP。

### 改进

- CLI 与桌面版共用导出历史。已有有效 EPUB 的书可跳过重复导出，历史查询与缓存扫描可在桌面版运行时使用。
- 桌面版与 CLI 使用同一写入锁，避免同时修改导出记录。使用 CLI 导出前请退出桌面助手。

[完整版本对比](https://github.com/alexkwok213/weread-exporter/compare/v2.6.0...v2.7.0)

## [2.6.0] - 2026-12-05

本版提供 Windows 桌面平台的安装版和免安装版。

- 支持 Windows 10／11 x64，内置运行环境。安装版提供中文向导、开始菜单入口和可选桌面快捷方式。
- 读取应用宝电脑版内微信读书的离线下载，支持搜索书目、自动排队与手动批量导出 EPUB。
- 改善封面、配图和章节链接的兼容性。启动扫描期间可先查看已有导出记录。
- 保留已有导出记录。重新安装或卸载时，已导出的 EPUB 及其设置仍可使用。

[完整版本对比](https://github.com/alexkwok213/weread-exporter/compare/v2.5.2...v2.6.0)

## [2.5.2] - 2026-11-21

- 提供 Apple Silicon 版 macOS 安装包，最低支持 macOS 13。安装包内置 Python 运行环境。
- 微信读书移除原缓存后，仍可从历史记录定位到已有 EPUB。改善本地配图与缺失装饰图片的兼容性。
- 提供中文使用演示，涵盖下载书籍、导出和在访达中找到 EPUB。

[未发布]: https://github.com/alexkwok213/weread-exporter/compare/v2.7.0...main
[2.7.0]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.7.0
[2.6.0]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.6.0
[2.5.2]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.5.2
