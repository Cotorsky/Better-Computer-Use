# 未安装接收器的标准 Qt 6 控件

BCU 可以通过 Windows 自带 UI Automation 访问部分标准 Qt 6 Widgets。这个路径不要求目标软件安装 BCU 组件。它和 `widget.*` 的应用内接口相互独立。默认没有任何 Qt 写入授权，不提供按坐标点击、任意代码、注入、剪贴板、模拟按键或通用替换文本的入口。

**验证边界**　开发验证来自非输入 Win32 桌面上的独立 PySide6 6.12.1 合成窗口。窗口只创建普通 Qt 控件，不导入 BCU、不注册自动化接收器、不上报状态。没有在用户现有业务软件中试写。已有窗口可以先只读探测，具体应用还须核对版本、控件和业务副作用。不要推断整个 Qt 软件生态均能后台操作。

## 可用动作

| 动作 | 目标 | 额外参数 | 检查范围 |
|---|---|---|---|
| `qt.check` | QCheckBox | `checked` 布尔值 | 精确标题，当前状态必须为开或关，按需切换并回读 |
| `qt.select` | QListWidget | `index` 为 0 到 159 的整数 | 只允许单选列表。按 UIA 当前可见子项的序号和已配置的唯一文字双重核对，旧选项必须也可见 |
| `qt.scroll` | QScrollBar | `lines` 为 -10 至 -1 或 1 至 10 | 调整数值范围内的整数单位，不保证等于文本行数。QListWidget 的内部滚动条有时不会被 UIA 暴露 |
| `qt.append` | QLineEdit | `text` 为 1 至 256 个单行可打印字符，支持中文 | 拒绝密码框、只读框和有编辑焦点的输入框。必须确认选区退化为空且光标在文末，原文上限 4096 个 UTF-16 代码单元 |

所有动作还需要参数 `rule`，即用户审核过的规则别名。只确认控件反馈，不保证触发数据库、持久化、同步或保存。Qt Quick、QML、富文本、复合输入框、任意按钮、自绘区域和缺少适用 UIA 模式的控件不在此范围。

## 先读取，后授权

1. 使用 `bcu_bind` 绑定用户指定的程序和窗口。要求原生顶层窗口类符合 Qt 6、窗口未最小化，目标进程处于后台。
2. 运行 `bcu_qt_capabilities(binding, limit=60)`。读取器只返回支持的角色、控件类、可见性状态和选择器摘要，默认不读取标签和输入内容。选择器由 Qt 框架、角色、控件类和 AutomationId 生成，不包含实时文字。若结果被截断，或遇到重名控件，不能据此唯一定位。写入时最多接受有 160 个后代节点的控件树。
3. 在可信本地目录手动维护 JSON 规则表。给服务配置 `BCU_QT_RULES`，值为该文件的绝对路径。空表为 `{"version":1,"rules":[]}`。另外在 `BCU_WINDOW_ACTIONS` 中仅启用已审核的动作。Qt 的应用内接收器规则不能授权这里的操作。
4. 在用户已授权具体操作后调用 `bcu_window_preview`。复核 `before` 与 `requested`，文本只返回 UTF-16 长度。确认范围后使用一次性计划调用 `bcu_window_apply`。结束后调用 `bcu_release`。

以下配置仅说明格式。示例路径和摘要不对应任何实际授权，请按已核实的可执行文件、窗口类和只读探测结果填写。

```json
{
  "version": 1,
  "rules": [
    {
      "rule": "outline",
      "action": "qt.check",
      "executable": "C:\\Apps\\Viewer.exe",
      "window_class": "Qt6QWindowIcon",
      "client": "CUIAutomation8",
      "framework": "Qt",
      "role": "CheckBox",
      "widget_class": "QCheckBox",
      "selector": "0000000000000000000000000000000000000000000000000000000000000000",
      "caption": "Show outline"
    }
  ]
}
```

复选框要求精确的 `caption`。列表规则改用 `"role":"List"`、`"widget_class":"QListWidget"` 及 `"items":{"2":"Example 02"}`，删除 `caption`。滚动条使用 `ScrollBar` 和 `QScrollBar`，文本框使用 `Edit` 和 `QLineEdit`，都不带 `caption` 或 `items`。规则别名以英文字母开头，后续允许英文字母、数字、下划线和短横线，最多 48 字符。配置文件最多 64 KiB、64 条规则，拒绝重复键、重复别名、重复目标、通配和未识别字段。

对应的 `bcu_window_preview` 调用参数如下。

```json
{
  "binding": "<本次绑定>",
  "action": "qt.check",
  "params": {"rule": "outline", "checked": true}
}
```

## 为什么使用独立的原生 COM 进程

微软说明，多数 UIA 操作默认会先设置焦点。BCU 在单独的客户端进程中创建 CUIAutomation8，通过 [IUIAutomation2::put_AutoSetFocus](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomation2-put_autosetfocus) 关闭自动设焦，读回确认后才通过 [GetCurrentPatternAs](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomationelement-getcurrentpatternas) 调用具体接口。动作进程不加载旧的 .NET AutomationElement。早期混合实现即使读回自动设焦为关，仍观测到测试窗口激活。后续同时隔离客户端并更换模式获取方式，验证通过。尚无证据把改善完全归因于其中一项。

每次应用计划都会核对进程创建时间、可执行文件、原生窗口类、规则文件摘要、UIA 运行时身份、原值和请求内容。检查可见性、密码属性、框架和角色后，只允许唯一目标。追加时再次使用 [TextPattern.GetSelection](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomationtextpattern-getselection) 取得文本范围，通过 [CompareEndpoints](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomationtextrange-compareendpoints) 与文档末端比较，无法取得证据时拒绝。内部按原文加后缀构造目标值，提交前复核原文，提交后逐字比较。它底层使用 Qt 暴露的完整 Value 接口，无法与其他编辑者原子互斥。请勿与用户正在编辑的内容并发操作。

用户切换前台、目标主动激活、键盘焦点变化、组件超时或结果不匹配时均会中止。守卫会区分目标激活与其他前台切换，但不会自动重发、强制抢回焦点或尝试反向编辑。若 `outcome_unknown` 为真，必须先确认实际状态。应用的自定义信号槽、输入校验及延时行为仍可能造成额外副作用，建议先在无业务数据的副本中验证具体应用。

## 开发自测

此处的 `BCU_QT_RUNTIME` 仅供隔离实验使用。指向与测试解释器匹配、包含原版 PySide6 和 shiboken6 的可信本地目录。日常操作不需要安装 PySide6。以下命令不会把任何扩展或接收器安装到目标软件。

```powershell
$env:BCU_QT_RUNTIME = Join-Path (Get-Location).Path 'build\qt-runtime'
$env:BCU_TEST_THIRDPARTY_QT = '1'
python -m unittest discover -s tests -p test_thirdparty_qt.py -v
```

开发函数 `bcu.thirdparty.qt_probe()` 不接收任意应用路径、窗口句柄或代码。它在独立非输入桌面中创建新样本，分别执行结构读取、预览、操作和第二个只读进程的独立回读。可复现的变化为勾选 0→1、可见选项 0→2、独立 QScrollArea 滚动条 0→3、文本 `Original`→`Original中文`。另外两个测试样本分别预选字符和将光标放在中间，预览阶段即应拒绝写入。
