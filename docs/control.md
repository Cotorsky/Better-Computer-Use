# 在已打开的后台窗口中操作指定控件

BCU 可以为已核实的 Win32 控件设置两态复选框、选择下拉列表项，或请求宿主处理一个已知的刷新按钮。三个动作默认关闭。每次写入都要求窗口绑定、独立的控件白名单、动作开关、当次预览和一次性计划。未配置时，可以读取结构和预览规则模板，无权提交操作。

| 动作 | 参数 | 结果如何确认 |
|---|---|---|
| `control.check` | `child_hwnd`、布尔值 `checked` | 读取标准复选框当前值，按需发送 [BM_SETCHECK](https://learn.microsoft.com/windows/win32/controls/bm-setcheck)，再读回选中状态 |
| `control.select` | `child_hwnd`、整数 `index`，从 0 开始，最大 999 | 仅非编辑式标准 ComboBox。按索引和配置文字核对唯一选项，发送 [CB_SETCURSEL](https://learn.microsoft.com/windows/win32/controls/cb-setcursel)，复核索引和项目数量 |
| `control.invoke` | `child_hwnd` | 仅命中规则的普通刷新按钮。按按钮自身的 ID 和句柄向其直接父窗口发送 [BN_CLICKED](https://learn.microsoft.com/windows/win32/controls/bn-clicked) 通知，复核独立的静态结果控件 |

**复选框和下拉框只验证控件本身。** 这两个动作不会另发业务通知。应用可能只改了显示，尚未更新业务数据或保存设置。例如微软文档明确说明，程序设置选中项不会产生 [CBN_SELCHANGE](https://learn.microsoft.com/windows/win32/controls/cbn-selchange) 通知。不要据此声称软件配置已经生效。刷新按钮要求可检查的结果变化，缺少该条件时拒绝调用。工具没有任意命令、消息编号、鼠标坐标或键盘输入参数。

## 首先观察

1. 在用户明确指定的窗口上执行 `bcu_bind(hwnd, pid)`。该窗口需位于后台，允许被其他窗口遮挡，不能处于最小化或禁用状态。
2. 调用 `bcu_control_capabilities(binding, limit=60)`，查看 `role`、`framework`、`enabled`、`child_hwnd` 和各项 UI Automation 能力。该操作不索取控件名称、值或截图，最多查询 160 项、12 层。遇到密码控件和不同进程的节点会跳过。树可能截断。
3. 对结构符合条件的控件，可通过 `candidate_action` 和 `control_id` 选择预览目标。它们只表示控件结构符合条件。`rule_present` 表示存在对应配置，是否允许执行仍由本次预览决定。不要仅凭“支持 Invoke”就推断按钮用途。
4. 调用 `bcu_window_preview`，提供绑定、动作和参数。无适用规则时，符合条件的控件只返回 `enabled=false` 和 `preview.rule_template`。未识别为刷新的按钮会直接拒绝，不能靠模板放开。

UIA 采用 Windows PowerShell 的独立进程，显式注册系统提供的标准 Win32 代理。遇到 .NET 首次加载默认代理时的空引用异常，只重试一次代理注册。识别失败即停止写入。Qt、Electron、WPF 的提供程序有机会返回可识别的角色，但即使提供切换或选择模式，也不能自动使用这三个 Win32 动作。没有原生句柄、只有 Pane 或进程不同的节点仍需软件专用接口。工具不会为提高识别率而重启应用或开启调试端口。

## 由用户配置授权范围

只对已确认行为的可信程序配置。预览模板中的示例不能自动转成授权。请独立核对完整可执行文件路径、窗口类、控件 ID、文字以及业务影响。特别避免为通用解释器、任意对话框、登录支付或安全设置建立宽泛规则。配置文件应放在可信且不向其他用户开放写权限的本地目录。

在 MCP 服务环境中设置 `BCU_CONTROL_RULES` 为 JSON 文件的绝对路径，`BCU_WINDOW_ACTIONS` 只追加需要启用的动作。两个设置相互独立。以下是虚构应用的规则格式示例。

```json
{
  "version": 1,
  "rules": [
    {
      "executable": "C:\\Program Files\\Example\\Viewer.exe",
      "window_class": "ExampleViewer",
      "control_id": 101,
      "action": "control.check",
      "caption": "Show preview"
    },
    {
      "executable": "C:\\Program Files\\Example\\Viewer.exe",
      "window_class": "ExampleViewer",
      "control_id": 102,
      "action": "control.select",
      "items": {"0": "Small", "1": "Large"}
    },
    {
      "executable": "C:\\Program Files\\Example\\Viewer.exe",
      "window_class": "ExampleViewer",
      "control_id": 103,
      "action": "control.invoke",
      "caption": "Refresh",
      "result_id": 104,
      "result": {"kind": "counter_increment"}
    }
  ]
}
```

- 规则版本为整数 1，文件限 64 KiB、64 条规则。执行路径必须是本地绝对路径。相同路径、窗口类和控件 ID 不允许重复。未知字段、通配、重复 JSON 键和不合法规则会使整份文件失效。
- 目标控件与结果控件必须是顶层窗口的直接子控件，同进程且同线程、可见、启用，ID 在 100 至 57343 之间且在同级中唯一。标准对话框的确认、否决、取消等低编号不在范围内。
- 复选框文字需精确匹配，拒绝三态框、单选框和自绘控件。下拉框每条规则最多指定 64 个索引。通过 [CB_FINDSTRINGEXACT](https://learn.microsoft.com/windows/win32/controls/cb-findstringexact) 核对选项，按 Windows 的字符串匹配语义处理大小写。重复或已重排的目标项会被拒绝。已展开的下拉框不能操作。
- 只允许普通非默认按钮，标题限 `Refresh`、`&Refresh`、`刷新` 或 `刷新(&R)` 且须与规则完全匹配。刷新可能触发网络请求或重新载入业务数据，必须先核实该应用行为。真正发送的通知只有绑定的直接父窗口、被核实的实际按钮 ID 和子句柄。不给模型指定任意命令号。
- `result_id` 必须指向同级标准 Static 文本。默认示例要求结果为 0 到 999999998 的十进制计数器并且恰好加一。若程序有固定的状态切换，可以改用 `{"kind":"exact_transition","before":"Pending","after":"Ready"}`。状态必须不同且实际匹配。窗口标题、控件原文和选项文字不会随预览返回。

## 预览和应用

调用 `bcu_window_preview` 时，使用实际绑定和真实子窗口句柄。例如下方表示选择第 2 项。

```json
{
  "binding": "<本次绑定>",
  "action": "control.select",
  "params": {"child_hwnd": 123456, "index": 1}
}
```

核对 `preview.before`、`preview.requested` 和 `preview.verification`。确认授权且 `enabled=true` 后，才把返回的 `plan` 交给 `bcu_window_apply`。预览和应用都会验证进程创建时间、身份、原生窗口关系、类名、控件样式、几何位置、UIA 角色和能力、配置摘要及状态。移动窗口、修改规则或改变目标状态后应重新预览。若目标已符合要求，返回 `changed=false`，不重复发送写入。

BCU 同时监控前台窗口和原前台、目标进程的焦点事件，并在动作后额外观察约 150 毫秒。若刷新结果仍为原值，最多再观察 12 次，每次间隔约 50 毫秒，不重复发送通知。用户主动切换窗口也可能使守卫中止。恰好在检查完成后发生的变化、应用自定义行为或更晚的副作用依然可能漏检。若返回 `outcome_unknown=true`，不要自动重试、反向操作或抢回焦点。先重新检查应用实际状态。完成后调用 `bcu_release`。

## 复现测试

默认单元测试不操作实际窗口。以下开关额外创建独立的屏幕外标准控件测试程序，测试期间请避免切换前台。

```powershell
$env:BCU_TEST_CONTROLS = '1'
python -m unittest discover -s tests -p test_control.py -v
```

夹具只使用临时规则。验证复选框由未选变为选中、ComboBox 从 0 变成 1、刷新按钮触发父窗口计数器从 0 变成 1。同时拒绝删除按钮、默认按钮、三态框、可编辑 ComboBox 和重复选项。测试不调用截图、系统剪贴板或全局输入。测试结果只证明这组已核实的标准控件行为，不代表所有 Windows 软件都能后台点击。
