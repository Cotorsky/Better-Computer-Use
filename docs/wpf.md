# 标准 WPF 后台控件

BCU 通过 Windows 原生 UI Automation 识别 WPF 窗口中的标准复选框、单选列表和文本框。目标程序无需安装 BCU 组件。默认不允许修改任何窗口。此功能在非输入桌面上的自建 WPF 程序中做过实测，未对用户已打开的业务软件试写。

| 动作 | 角色与控件类 | 参数 | 保护措施 |
|---|---|---|---|
| `wpf.check` | `CheckBox` / `CheckBox` | `checked` 布尔值 | 核对配置中的完整标题。只对已确认的两态框使用，当前状态为不确定时拒绝 |
| `wpf.select` | `List` / `ListBox` | `index` 0 到 159 | 必须为单选，目标已显示，并且当前 UIA 枚举项的零基序号、配置的唯一文字和实际选中状态一致 |
| `wpf.scroll` | `List` / `ListBox` | `lines` 仅接受 1 或 -1 | 只允许向下或向上滚动一行。若不能可靠反推整数行位置、超出边界或列表超过 160 项则拒绝 |
| `wpf.append` | `Edit` / `TextBox` | `text` 长度 1 到 256 的单行可打印字符串 | 原文长度上限 4096 个 UTF-16 代码单元。空框可直接填写中文，有内容时只追加。拒绝密码框、只读框、正在编辑的控件、非空选区及光标不在文末的情况 |

WPF 默认可能只创建可见区域附近的列表项。选择时使用当前 UIA 已提供的列表项，索引并非永久的业务编号。滚动时额外通过 [IUIAutomationItemContainerPattern](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomationitemcontainerpattern-finditembyproperty) 统计总数，不要求控件展开隐藏项，也不读取隐藏项文字。然后结合可见比例、垂直位置计算首行，执行一次 [ScrollPattern 小步滚动](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomationscrollpattern-scroll) 并复核是否恰好变化一行。像素滚动、不规则行高和自绘列表可能不满足校验条件。

## 规则与调用

1. 用 `bcu_bind` 绑定用户指定的后台窗口，再调用 `bcu_wpf_capabilities(binding, limit=160)`。返回的是角色、类名、控件身份摘要、是否启用及是否离屏，不返回标题、编辑内容或选项文字。密码控件会被过滤，空 AutomationId 或无法识别的自绘区域也不使用。读取结果不代表写入授权。
2. 核对应用的完整可执行文件路径、当前窗口类名、控件角色、选择器、实际业务用途。WPF 的原生窗口类常以 `HwndWrapper[` 开头，并包含运行时生成的 GUID。这里要求逐字匹配。应用重启或窗口重建后须重新核对，禁止自行改成通配。
3. 由用户配置独立的本地 JSON 文件，在 MCP 服务环境中将 `BCU_WPF_RULES` 指向它的绝对路径。默认空表为 `{"version":1,"rules":[]}`。另外只在 `BCU_WINDOW_ACTIONS` 启用批准过的动作。Qt、Win32 或 Electron 规则不会自动授权 WPF。
4. 普通操作使用 `bcu_window_preview`，例如参数 `{"action":"wpf.scroll","binding":"<绑定>","params":{"rule":"rows","lines":1}}`。文本使用 `bcu_text_preview`，例如 `{"binding":"<绑定>","wpf_rule":"notes","text":"中文"}`。确认授权和预期变化后，把一次性计划交给 `bcu_window_apply`。退出时调用 `bcu_release`。

以下为虚构应用的格式示例。请使用已独立确认的可信路径和目标，切勿直接把示例当作授权。

```json
{
  "version": 1,
  "rules": [
    {
      "rule": "notes",
      "executable": "C:\\Example\\Viewer.exe",
      "window_class": "HwndWrapper[Sample.exe;;806aab24-d2b2-44d5-a15a-b52793f8bd09]",
      "client": "CUIAutomation8",
      "framework": "WPF",
      "action": "wpf.append",
      "role": "Edit",
      "widget_class": "TextBox",
      "selector": "0000000000000000000000000000000000000000000000000000000000000000"
    }
  ]
}
```

复选框规则另加 `"caption":"Show outline"`。列表选择另加 `"items":{"2":"Example 02"}`，表示当前 UIA 列表中第 3 项的文字必须完全一致。滚动和选择要求分别授权，即使它们使用同一控件。规则别名以英文字母开头，总长度最多 48，后续允许英文字母、数字、短横线和下划线。文件限 64 KiB、64 条规则，拒绝重复键、重复别名、重复动作目标及额外字段。

## 安全边界

执行进程独立使用 CUIAutomation8，先关闭 [AutoSetFocus](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomation2-put_autosetfocus) 并核对回读值。工作进程不加载旧版托管 UIA 客户端。提交前重新核对进程创建时间、原生窗口、规则文件摘要、UIA 框架、控件运行时身份和最新状态。仅处理最多 160 个后代节点的树。文本追加使用 [GetSelection](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomationtextpattern-getselection) 和范围端点验证光标，内部构造完整原文加后缀，再核对逐字回读。工具不提交表单、不模拟按键，不使用截图或剪贴板。控件反馈不证明软件已经持久化或提交业务数据。

实际前台切换或目标焦点变化会停止操作。返回的 `foreground_changes_seen`、`focus_changes_seen` 和 `concurrency` 为监控汇总，可用于区分目标窗口和其他应用的事件。应用自定义验证、异步事件、同一文档的并发编辑仍可能造成副作用。如果出现 `outcome_unknown=true`，不得自动重复写入或反向修改，应先重新读取目标状态。

## 复测

需要本地 Windows PowerShell、系统 WPF 组件和 pywin32。普通单测不打开窗口，以下开关额外启用隔离的真实控件测试。

```powershell
$env:BCU_TEST_WPF = '1'
python -m unittest discover -s tests -p test_wpf.py -v
```

开发函数 `bcu.wpf.wpf_probe()` 创建临时非输入桌面和固定的 WPF 合成窗口，不接受用户提供的应用路径或窗口句柄。测试窗口没有 BCU 接收器，只有普通 XAML 控件。应用进程与读写进程相互独立，另外再开一个只读进程核对结果。可复现的状态包括复选 0→1、列表选择 0→2、默认虚拟化的 40 行列表首行 0→1、空框填入“中文”、`Original` 变为 `Original中文`。已选字符、光标位于中间和只读文本框都应在预览时拒绝。所有测试窗口随一次性进程组关闭，不安装插件、不修改日常用户配置。
