# 对获准的后台视口小步滚动

这条路径只允许一个动作 `viewport.scroll`。它通过原生 Windows UI Automation 的 [ScrollPattern.Scroll](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomationscrollpattern-scroll) 请求一个垂直小步。它没有点击、键入、选中项目、跳转至任意百分比或调用脚本的接口。它不读取应用打包文件、网页地址、消息正文、控件标题或编辑内容，不使用调试端口、截图、全局键鼠或剪贴板。

**验证范围**　非输入 Win32 桌面上的本地 Electron 41 和 WPF 合成程序已完成上、下滚动实测。已有业务软件是否暴露相同的控件与模式，须通过绑定后只读探测确认。发现 ScrollPattern 只能说明应用提供了相应接口，仍需验证身份、焦点、方向和回读。默认没有任何视口写入授权。

## 使用顺序

1. 使用 `bcu_bind` 绑定用户明确指定的后台窗口。程序必须运行在本机，处于非活动状态。浏览器请走宿主已授权的浏览器扩展。
2. 调用 `bcu_viewport_capabilities(binding, limit=160)`。返回 `exe_sha256`、`window_class`、`framework`、`providers` 和 `nodes` 等字段。每个候选节点包含 `role`、`selector`、`anchor`、`unique` 和 `eligible`。符合条件的节点另外提供垂直位置百分比 `percent`、可见内容比例 `view_percent` 和能否朝各方向滚动。截断、控件含义不明确或结构不唯一时停止。
3. 用户独立确认程序路径、指纹、窗口和目标区域。把审核过的规则写入本地可信目录的 JSON 文件，将服务环境变量 `BCU_VIEWPORT_RULES` 指向该文件的绝对路径。空表为 `{"version":1,"rules":[]}`。另在 `BCU_WINDOW_ACTIONS` 中启用 `viewport.scroll`。该规则和 Electron、Chromium、WPF 的其他操作权限相互独立。
4. 调用 `bcu_window_preview`。核对 `before` 和方向后，将一次性 `plan` 提交给 `bcu_window_apply`。结束后调用 `bcu_release`。

以下是虚构规则样例，摘要是占位符，需由用户根据实际提供者独立核实。

```json
{
  "version": 1,
  "rules": [
    {
      "rule": "notes",
      "action": "viewport.scroll",
      "executable": "C:\\Example\\Reader.exe",
      "exe_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
      "window_class": "Chrome_WidgetWin_1",
      "client": "CUIAutomation8",
      "framework": "Chrome",
      "role": "Group",
      "selector": "1111111111111111111111111111111111111111111111111111111111111111"
    }
  ]
}
```

对应的预览参数如下。

```json
{"binding":"<本次绑定>","action":"viewport.scroll","params":{"rule":"notes","lines":1}}
```

`lines` 仅允许整数 1 或 -1，分别对应向下、向上的一次 UIA 小步。实际位移由控件决定，可能不等于一行文字。成功返回的 `before` 和 `after` 是应用报告的[垂直滚动百分比](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomationscrollpattern-get_currentverticalscrollpercent)，0 为顶部，100 为底部。到达边界时，禁止向边界外发送命令。

## 身份和焦点

- 只接受本地固定盘上的完整可执行文件路径、可识别的版本资源、匹配的 SHA-256、原生窗口类和框架。拒绝浏览器及其别名、浏览器版本标识、通用脚本宿主、裸 Electron 运行时、未知或缺失的产品身份。若某个桌面应用仍保留浏览器原始文件名，严格检查也可能拒绝它。不要通过改名或修改程序绕过拒绝。
- 只处理 `Chrome_WidgetWin_1` 下的 Chrome 框架节点和精确 `HwndWrapper[…]` 窗口中的 WPF 节点。WPF 重建窗口后通常要重新核对变化的类名。角色限 `Group`、`List`、`Pane`、`Document`。目标及其祖先必须一直归属于绑定进程，且能完整关联至绑定根窗口。存在密码控件、输入焦点、歧义、身份未知或视口不具备有效百分比时拒绝。
- `anchor=automation_id` 表示提供了控件标识。没有该标识时，只有能通过框架、控件类、ARIA 语义及原生祖先链得到唯一结构摘要，才可能返回 `anchor=structure`。不使用窗口坐标、子项顺序或可见文字猜测身份。每个计划还绑定进程创建时间、UIA 运行时标识链、视口大小和初始位置。两个外观相同的区域并不一定可区分，用户不能确认目标时不要授权。
- 所有调用使用单独的 CUIAutomation8 原生客户端。先关闭并回读 [AutoSetFocus](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomation2-put_autosetfocus)。Win32 根窗口、目标线程和目标控件均不得有实际焦点。Chromium 在页面中没有元素聚焦时，会将[顶层文档作为焦点占位](https://github.com/chromium/chromium/blob/main/ui/accessibility/platform/browser_accessibility_manager.cc#L1049-L1058)。只有整个树恰好一个文档且它是唯一声明聚焦的节点，系统、应用和目标都没有焦点时，才允许检查该文档下其他独立的非聚焦视口。此时 `document_marker=true`，该文档自身不得滚动。额外文档、其他焦点或焦点范围变化均会阻止操作。
- 提交前再核实程序摘要、规则摘要、目标身份和当前位置。命令只发送一次。提交后要求方向正确、水平位置和可见比例不变、目标与祖先运行时身份不变，再由另一个进程独立核验最终百分比及身份。若位置未变化、列表仍在更新、视口大小变化、验证超时或焦点异常，不能当作成功。出现 `outcome_unknown=true` 时先重新探测，禁止盲目重复。

滚动可能触发应用加载内容、标记已读或其他自定义回调。UIA 接口无法对这些业务行为作出保证。规则限制文件、窗口及控件身份，无法识别完全复用同一视口的不同会话或文档内容。请在当前目标上下文已经核对后操作，不要持续自动滚动。

## 隔离验收

普通单测不接触真实窗口。以下开关额外使用系统 .NET Framework 的 WPF 编译器和开发目录中已有的官方 Electron 41.0.0 x64 归档。使用前会核实归档 SHA-256，程序不自动下载或安装依赖。

```powershell
$env:BCU_TEST_VIEWPORT = '1'
python -m unittest discover -s tests -p test_viewport.py -v
```

所有集成样本都在一次性本地目录与非输入桌面运行。Electron 使用隔离用户目录、离线静态页面和标准窗口，不加载接收器或注入脚本。实测的 WPF 列表为 0% → 约 1.89% → 0%，带标识与无标识的 Electron 区域均为 0% → 约 3.81% → 0%。比例取决于样本内容及系统布局。重复控件、密码窗口、含多个文档的焦点歧义样本均在只读阶段停止。这些数据不表示特定商业应用或日常会话已经实测。
