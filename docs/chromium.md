# 已打包 Electron 应用的后台控件

适配器针对已经运行的桌面应用，使用 Windows UI Automation 的原生 COM 接口。应用可以使用自己的程序名，并按 [Electron 的标准布局](https://www.electronjs.org/docs/latest/tutorial/application-distribution)加载 `resources/app.asar`。无需安装 BCU 接收器，不开调试端口，不注入页面代码，不模拟键鼠，不使用剪贴板，不截图。

普通 Edge、Chrome 和 WebView2 转交对应应用或浏览器扩展。原版 `electron.exe` 保持使用[旧版固定指纹策略](electron-stock.md)。仅有 `Chrome_WidgetWin_1` 窗口、可见控件或 UIA 模式，均不足以授权写入。

## 当前能做什么

| 动作 | 预演参数示例 | 完成条件与限制 |
| --- | --- | --- |
| `chromium.scroll` | `{"rule":"reading","lines":1}` | 指定的 Group、Pane、List 或 Document 向下移动一个 UIA 小步，-1 向上。核对滚动百分比方向和水平位置。具体距离由应用决定。 |
| `chromium.append` | `{"rule":"notes","text":"后台中文🌟"}` | 核验静态声明的普通单行文本框，完整值回读一致。不切换输入法、不按回车。非空输入框须能证明是单一折叠选区且位于末尾。 |
| `chromium.expand` | `{"rule":"details","expanded":true}` | 仅对经过静态检查的详情区域，定向调用不可获得键盘焦点的内部语义按钮。检查父级展开状态和结果面板是否可见。false 表示折叠。 |
| `chromium.select` | `{"rule":"sectionOne"}` | 仅允许内建审计指纹完全匹配的展示型 ARIA 样本。核对三个选项的顺序、标签、角色、当前选择和父级单选集合。普通应用不能借此调用任意列表操作。 |

普通 `summary`、弹出按钮、原生列表项都曾改变应用内部的逻辑焦点，即便前台窗口和系统键盘焦点没有变化。因此这里没有通用点击、发送、表单提交、执行命令、控件事件转发或任意索引选择入口。

## 绑定和预演

1. 通过 `bcu_list_windows` 和 `bcu_bind` 确认用户指定的窗口。输入焦点属于目标、窗口已最小化或无法监测焦点时，服务会停止操作。
2. 调用 `bcu_chromium_capabilities(binding)` 查看匿名候选。它返回控件角色、是否可聚焦、可用模式及结构摘要，省略标题、控件值、显示文字和本地路径。未知应用也可能有候选项，`candidate_only=true` 表示没有从观察结果推断写入权限。
3. 只对已审核的应用和具体页面设置本机规则。使用 `bcu_window_preview(binding, action, params)` 预演。文本也可用 `bcu_text_preview(binding, text, chromium_rule="notes")`。预演可能读取该目标的当前文本以验证原值。
4. 仅在获得相应授权后调用 `bcu_window_apply(plan)`。服务核实当前控件和旧状态，调用一次后等待并检查结果，另起独立客户端复核。若返回 `outcome_unknown=true`，先检查真实结果，不自动重放。

## 本机规则

默认 [chromium_rules.json](../bcu/chromium_rules.json) 是空表。将 `BCU_CHROMIUM_RULES` 指向本机私有 JSON 文件，同时在 `BCU_WINDOW_ACTIONS` 启用对应的动作。规则文件不能由 MCP 请求直接提供。以下路径和摘要都是说明用的占位符。

```json
{
  "version": 1,
  "rules": [{
    "rule": "reading",
    "action": "chromium.scroll",
    "executable": "C:\\Example\\Reader.exe",
    "exe_sha256": "<程序文件的 SHA-256>",
    "archive": "resources/app.asar",
    "archive_sha256": "<完整 app.asar 的 SHA-256>",
    "entry": "index.html",
    "window_class": "Chrome_WidgetWin_1",
    "role": "Group",
    "automation_id": "reading-body",
    "selector": "<候选控件的路径摘要>"
  }]
}
```

- 摘要均使用 64 位小写十六进制。程序和实际包文件必须匹配。服务还会确认程序包含 Electron 标识、包的索引结构有效且指定 HTML 确实在包内。它不修改程序或 Electron 设置。
- `archive` 是程序所在目录下的明确相对路径。允许常规目录和明确的版本目录，例如 `versions/1.2.3-456/resources/app.asar`。不支持通配符，不猜测最新版本。升级后需重新确认。没有可核实打包关系的宿主保留只读能力。
- `entry` 是包内的 HTML 相对路径。实际 UIA 文档地址必须精确对应本地包内该文件。远程站点、自定义协议、网络盘、多文档窗口、链接条目及未打包的外部入口不能写入。
- `selector` 根据从目标到文档的角色、框架、类名、ID 和 ARIA 角色逐层生成。`id_hash` 可与已知控件 ID 的 UTF-8 SHA-256 比对。仅滚动允许空 ID，届时要求结构匹配唯一。页面或控件变化后须重新检查。
- 文字规则使用 `role="Edit"`。只接受 1 至 128 个可打印 Unicode 码点，拒绝密码、只读、自动提交等不明输入目标。空框要核对两个值接口及选区。已有文字但无法确认插入点时返回 `END_POSITION_UNAVAILABLE`，保留原文。
- 展开规则使用 `role="Button"`，还须声明 `parent_id`、`panel_id`、`caption`。仅覆盖无脚本、无表单、无命令的静态 `details > summary > span[role=button]` 与对应说明面板。控件本身必须不可聚焦，精确匹配允许的说明类标签。可查阅[测试页面](../tests/chromium-packaged/index.html)。
- 选择规则使用 `role="ListItem"`，还须声明 `parent_id` 和 `from_id`。固定支持的[测试页面](../tests/chromium-packaged/selection.html)与[页面脚本](../tests/chromium-packaged/selection.js)只更新三个展示选项的 `aria-selected` 状态。程序和完整包的摘要在实现中固定，普通规则无法放宽。必须先核对原选项，任何选项或原状态变化都阻止旧计划写入。

应用及其依赖仍需可信。文件摘要用于核对已审核版本，不能证明任意运行中程序的行为。静态页面、逻辑焦点和操作结果的检查也不能覆盖所有并发变化。

## 独立复现

把 [Electron 41.0.0 官方 Windows x64 ZIP](https://github.com/electron/electron/releases/tag/v41.0.0) 放入项目的 `build/electron-lab/`，保留原文件名 `electron-v41.0.0-win32-x64.zip`。测试核对 SHA-256 为 `2e69a07219b05b625b3a2631a3e025f2f7b9ddb7419c49f1a5623d04c0d74d91`。仓库不包含二进制文件、个人规则或本机应用清单。

在项目根目录运行以下 PowerShell 命令。

```powershell
$env:BCU_TEST_CHROMIUM = '1'
$env:BCU_TEST_CHROMIUM_RESEARCH = '1'
python -m unittest discover -s tests -p 'test_chromium*.py' -v
```

第一个开关运行六种正式 `WindowPlans` 场景，第二个开关增加四个预期会改变控件焦点的研究对照。常规单元测试不需要任何开关。仅运行集成部分可用 `python -m tests.test_chromium_live -v`。

测试将运行时复制到全新临时目录、改为应用自己的文件名并生成真实的 `app.asar`，每项使用全新的非输入桌面和独立配置。没有操作用户应用。跨桌面不能直接调用 `GetGUIThreadInfo` 读取目标线程，因此测试专用进程在目标桌面实时核对焦点，再通过同步事件确认。外层依旧走窗口身份绑定、正式预演、一次执行、重放拒绝和独立回读。生产路径不接受这种测试传输。

| 实测内容 | 结果 |
| --- | --- |
| 静态说明面板 | 关闭 → 展开 → 关闭，父级状态和结果区域均匹配 |
| 垂直滚动 | 0% → 约 19.512% → 0%，两次读回均通过 |
| 空框中文直填 | 0 → 6 个 UTF-16 单元，独立进程确认原值和新增内容 |
| 既有文字但选区不可证实 | 预演拒绝，无写入 |
| 审核样本的 ARIA 选择 | 原单选项与目标选项状态正确互换，选中集合仅有目标项 |
| 另一份计划先改变选择 | 原计划返回 `SELECTION_CHANGED`，没有尝试写入 |

六种场景均未观测到目标激活或焦点变化。四个对照分别为普通详情展开、原生弹出区、列表的 Select 和 AddToSelection。它们都改变了控件级焦点，故未开放相应的通用操作。合成应用的结果不能外推到未经验证的日常客户端。
