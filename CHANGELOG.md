# 更新日志

每个条目记录对使用者有影响的变更。已发布版本的安装包与校验信息见 [GitHub Releases](https://github.com/alexkwok213/weread-exporter/releases)。

## [未发布]

- macOS 版的 EXP 图标资源已更新，供之后的 Mac 发行版使用。

## [2.8.0] - 2026-12-05

本版重新设计 Windows 书库界面，将常用菜单放入窗口顶栏，并缩短启动时等待读取书库的时间。

### 界面

- 书籍状态集中在左侧筛选，顶部集中放置搜索、排序、刷新和导出设置。「自动导出」直接显示开启或关闭，「同时导出」显示当前并发数量，两者与其他按钮使用统一样式。
- 文本和控件按 Windows 系统缩放比例绘制，减轻高分屏文字模糊。应用和安装包使用多尺寸 EXP 图标。

### 菜单与操作

- 「文件」「编辑」「视图」「帮助」位于顶栏左侧，与最小化、最大化和关闭按钮同一行。可从「帮助」查看当前版本、检查 Windows 更新并打开发布页。
- 顶栏菜单展开后，悬停到另一个菜单即可切换。点击菜单外或按 Esc 收起时，旧按钮同步退出选中状态。可用方向键和回车选择菜单项，拖出菜单再松手可取消选择。
- 排序和同时导出的下拉菜单可再次点击原按钮收起。菜单收起后不会重新弹出，点击空白处也可关闭。

### 启动与性能

- 启动先显示窗口和已有导出记录，再在后台扫描本机下载。已验证的书籍缓存未变化时，刷新或重启后可复用校验结果。
- 书库只绘制可见范围内的行，滚动时复用行控件。窗口拖动由 Windows 原生机制处理，减少移动窗口时列表的重复绘制。

### 修复

- 搜索、切换分类或排序后，从新结果的第一条开始显示。按住书目的导出按钮再滚动时取消原点击，避免误操作另一行书籍。

[完整版本对比](https://github.com/alexkwok213/weread-exporter/compare/v2.7.0...v2.8.0)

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

[未发布]: https://github.com/alexkwok213/weread-exporter/compare/v2.8.0...main
[2.8.0]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.8.0
[2.7.0]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.7.0
[2.6.0]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.6.0
[2.5.2]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.5.2
