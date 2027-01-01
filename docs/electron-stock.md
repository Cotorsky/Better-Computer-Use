# 未接入 BCU 的 Electron 原生控件

对明确授权的本地 Electron 窗口，BCU 可通过 Windows UI Automation 发现控件、向符合条件的单行文本框写入中文、让滚动区域垂直移动一个小步。应用无需安装 BCU 接收器。适配器不使用调试端口、页面脚本注入、模拟键鼠或剪贴板，也不截屏。

## 在生产环境中开放了哪些能力

| 目标 | 实测结果 | 正式策略 |
| --- | --- | --- |
| 普通空文本框 | 写入“中文验证🌟”，另一个 UIA 进程完整复核，UTF-16 长度从 0 变为 6 | 两个值接口都确认空、无选区、角色和文档身份全部一致时允许 |
| 已有文字的输入框 | 研究样本可把 `Original` 更新为 `Original中文验证🌟`。但未聚焦时，选区接口返回 0 项，无法确定当前插入点位置 | 正式预演返回 `END_POSITION_UNAVAILABLE`，未写入。只有能正向证明单一选区折叠在末尾时才允许非空追加 |
| 垂直滚动区域 | 原生 ScrollPattern 小步使垂直位置从 0 变为约 18.018%，独立回读一致 | 允许单次向上或向下一个 UIA 小步，具体距离由控件决定 |
| 范围滑块 | RangeValue 从 0 变为 3 | 只做研究对照，不作为滚动接口 |
| 复选框和列表项 | 两项状态都改变，Windows 前台及线程焦点未变化，但目标控件的 UIA 键盘焦点从假变为真 | 拒绝提供这两种写入动作 |

这说明只看 Windows 前台窗口并不足以判断控件是否抢焦点。适配器使用独立的 CUIAutomation8 客户端，显式关闭 [AutoSetFocus](https://learn.microsoft.com/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomation2-get_autosetfocus)，同时观察窗口、线程和控件级焦点。仍不能保证捕获所有瞬时变化。

## 规则与调用

默认规则文件 [electron_native_rules.json](../bcu/electron_native_rules.json) 为空。写入须同时满足以下范围。

- 宿主文件名为 `electron.exe`，窗口类为 `Chrome_WidgetWin_1`。目前只认可 Electron 41.0.0 Windows x64 已验二进制的大小与 SHA-256。Edge、Chrome、其他 Electron 版本、重命名应用均不自动获得权限。
- 仅允许固定本地盘上唯一的 `file://` HTML 文档，核对路径、文件摘要和静态控件声明。任意网站、网络共享、框架嵌套产生的多文档、密码框及身份不明的控件均拒绝。只应配置可信应用及可信本地页面。页面文件摘要无法涵盖运行时加载的全部依赖。
- `BCU_ELECTRON_RULES` 指向本机受信任的 JSON 文件，`BCU_WINDOW_ACTIONS` 按需包含 `electron.append` 或 `electron.scroll`。两项仍须结合具体用户授权、预演和一次性计划。

用 `bcu_bind` 绑定用户指定的后台窗口，再调用 `bcu_electron_capabilities(binding)`。结果只提供角色、可用性、控件 ID 摘要和路径摘要。路径摘要从目标到文档逐层组合框架、控件类型、类、自动化 ID 和 ARIA 角色。它不会返回窗口标题、正文、文档路径或控件原值。

只有已知自己的 HTML 控件 ID 且确认对应的 `id_hash` 后，才可把该行的 `selector` 写入规则。ID 摘要为原 ID 的 UTF-8 SHA-256。以下示例中的两个摘要为占位符，不能直接启用。

```json
{
  "version": 1,
  "rules": [{
    "rule": "notes",
    "action": "electron.append",
    "executable": "C:\\TrustedApp\\electron.exe",
    "window_class": "Chrome_WidgetWin_1",
    "document": "C:\\TrustedApp\\index.html",
    "document_sha256": "<实际 HTML 文件的 64 位小写十六进制摘要>",
    "role": "Edit",
    "automation_id": "sample-empty",
    "selector": "<匹配元素的 64 位小写十六进制路径摘要>"
  }]
}
```

使用 `bcu_window_preview` 时，`electron.append` 的参数形如 `{"rule":"notes","text":"中文"}`。追加也可用 `bcu_text_preview` 的 `electron_rule` 参数。只支持 1 到 128 个可打印码点，不会按回车、提交或触发快捷键。当前值长度上限为 2048 个 UTF-16 单元。读取和设置完整值都在本机工作进程内完成，文本不会随工具结果返回。

滚动规则使用 `action="electron.scroll"`、`role="Group"`，目标为带精确 ID 和 `role="region"` 的可滚动 `div` 或 `section`。预演参数形如 `{"rule":"panel","lines":1}`，其中 1 向下，-1 向上。UIA 的小步没有固定的 CSS 行高。执行后核实垂直百分比朝目标方向改变，水平位置保持不变。

计划绑定规则文件、进程创建时间、窗口、文档、控件运行时标识和原始状态。写入后另起一个只读 COM 客户端复核。出现 `outcome_unknown=true` 时停止并重新观察，不应自动重试。

## 复现实验

[静态样本](../tests/electron-stock/index.html) 不包含页面脚本，窗口侧没有 preload、调试连接或应用自动化接收器。每个场景启动新的临时配置和非输入 Win32 桌面，结束后仅回收本次进程组和临时目录。隔离测试替换了桌面访问守卫和请求传输方式，复用正式规则、COM 操作与结果校验。日常用户窗口未参与实测。

将 [Electron 41.0.0 官方发布包](https://github.com/electron/electron/releases/tag/v41.0.0) 中的 Windows x64 运行时放在 `build/electron-lab/runtime/`。该目录不进入仓库。确认 `electron.exe` 的 SHA-256 等于 `456cb634c74c746e6b9672ce691a91b7d4a7d6342083a4dfabe155f61d83f061`。在项目根目录可执行以下命令。

```powershell
python scripts/probe_electron_stock.py --passive
python scripts/probe_electron_stock.py
python scripts/probe_electron_stock.py --action strict
$env:BCU_TEST_ELECTRON_STOCK = '1'
python -m unittest discover -s tests -p test_electron_stock.py -v
```

被动对照的 5 项全部通过。第二条命令包含主动的负面对照，复选框和列表项因控件级焦点变化被判失败，整体退出码为 1。第三条命令验证空框写入、拒绝不确定的已有内容追加以及定向滚动，三项都通过。上述结果均使用默认的 Chromium 无障碍启动行为。
