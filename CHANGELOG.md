# 更新日志

每个条目记录对使用者有影响的变更。已发布版本的安装包与校验信息见 [GitHub Releases](https://github.com/alexkwok213/weread-exporter/releases)。

## [未发布]

## [2.9.3] - 2026-12-26

- Windows 版新增 PDF 导出。在窗口底部选择「导出格式 → PDF」，或在命令行使用 `--format pdf`。单本、批量和自动导出共用所选格式，各格式的历史记录独立保存。
- 单图封面独占第一页，目录从第二页开始。正文使用 A4 页面，保留配图，文字可选中、复制和搜索。超长书分段排版后合并，跨段目录链接可能无法跳转。
- 在本机调用 Microsoft Edge 或 Google Chrome 生成 PDF，优先使用 Edge。其他导出格式无需安装浏览器。

## [2.9.2] - 2026-12-26

- 修复部分 EPUB 横屏阅读时封面前出现空白页、翻页后仍停在封面的问题。
- 原书的单图封面和助手自动补充的封面都会随阅读窗口等比缩放、居中显示。屏幕与封面比例不同时可能留白，带文字的封面保留原有排版。
- 已导出的文件保持原样。如需应用新排版，可以换一个目录重新导出。

## [2.10.5] - 2026-12-26

- Mac 版导出 PDF 时，独立的单图封面按原图比例铺满首页，目录另起一页，后续页面保持 A4。
- Mac 版导出 EPUB 时，单图封面在阅读器中等比居中，保留带文字的封面原有排版。

## [2.10.4] - 2026-12-08

- Mac 桌面版和命令行支持通过 Google Chrome 导出带配图、可搜索的 PDF，支持分段处理超长书籍。
- Mac 书库支持按微信读书分组浏览和批量导出。

## [2.10.2] - 2026-12-06

- 「自动导出」回到 macOS 书库主界面，首次使用默认关闭。
- 切换 EPUB、Markdown 或 TXT 时刷新该格式的导出记录，已下载的书籍留在待导出列表。开启自动导出后，新完成下载的书籍会在缓存稳定后自动入队。

## [2.10.1] - 2026-12-06

本版提供 Apple Silicon Mac 安装包，支持 macOS 13 及更新版本。

- 采用系统侧栏、工具栏和搜索框。批量导出成为主按钮，格式选择、导出位置和进度集中在窗口底部。
- 支持 EPUB、Markdown（含配图）和 TXT。单本、批量和自动导出使用当前格式，历史分别保存。
- macOS 书库采用原生侧栏，新增本机加入时间和最近导出时间排序。启动先展示已有导出，再在后台扫描；单本导出只复查目标书，微信读书目录变化时会重试。
- 文件菜单可指定微信读书的 Data 文件夹，帮助菜单可查询已有 Mac 安装包和打开发布页。启用 EXP 图标。
- EPUB 识别更多封面页面与 SVG 图片引用，缺少有效封面时可补充微信读书目录中的封面。 部分页面缺少独立背景图时会使用默认背景，并保留正文及可用配图。
- Mac 应用包含 JSON 命令行，可查询历史、扫描、按书籍 ID 或全书架批量导出，与桌面版共用记录。

## [2.9.1] - 2026-12-06

- 修复 Windows 版快速横向、纵向拉大窗口时闪现白条的问题。WebView2 重排期间，窗口露出的部分会按顶栏、侧栏和书库各自的底色填充。
- 在本机重复快速横拉和竖拉，共取样 698 次，白条和黑条计数均为 0。界面更新间隔的中位数为 13.9 毫秒。
- 新增 Windows 中文实录教程，演示刷新书单、选择格式、导出和定位文件。[观看 Windows 操作教程（MP4）](https://github.com/alexkwok213/weread-exporter/releases/download/v2.9.1/WeReadExporter-2.9.1-Windows-demo-zh.mp4)

[完整版本对比](https://github.com/alexkwok213/weread-exporter/compare/v2.9.0...v2.9.1)

## [2.9.0] - 2026-12-06

Windows 桌面版改用 WebView2 渲染书库，沿用现有的侧栏、菜单和导出操作。可以直接安装新版，继续使用原来的导出目录、设置和记录。

### 界面与窗口

- Windows 原生处理边框拖动，WebView2 随窗口尺寸重新排版。横向拉宽、缩窄及纵向拉高、缩短时，书名、状态列和工具栏持续跟随窗口变化。
- 修复快速拉大窗口时，右侧或底部在页面补绘前短暂出现黑色区域的问题。新露出的区域先显示窗口白底。
- 重复打开助手会切回已有窗口，也能恢复最小化的窗口。缺少 WebView2 运行时时，助手会打开兼容界面。

### 导出与书库

- 在窗口底部可选 EPUB、Markdown（含配图）或 TXT。单本、批量和自动导出使用所选格式，各格式的记录分别保存。Windows CLI 的 `--format` 也支持这三种格式。
- 书单支持按书名、本机加入时间和最近导出时间排序，可更快找到刚导出的书。
- 改进应用宝安装与缓存位置探测，也可在「文件 → 选择缓存文件…」手动指定。微信读书目录更新期间，助手会自动重试并同步新发现的书籍。

[完整版本对比](https://github.com/alexkwok213/weread-exporter/compare/v2.8.0...v2.9.0)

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

[未发布]: https://github.com/alexkwok213/weread-exporter/compare/v2.9.3...main
[2.9.3]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.9.3
[2.9.2]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.9.2
[2.10.5]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.10.5
[2.10.4]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.10.4
[2.10.2]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.10.2
[2.10.1]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.10.1
[2.9.1]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.9.1
[2.9.0]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.9.0
[2.8.0]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.8.0
[2.7.0]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.7.0
[2.6.0]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.6.0
[2.5.2]: https://github.com/alexkwok213/weread-exporter/releases/tag/v2.5.2
