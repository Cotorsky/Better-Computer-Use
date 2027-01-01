# 后台追加中文与列表单选

在已经绑定的后台窗口内，`text.append` 把 Unicode 文字追加到现有内容末尾，`list.select` 选中一个列表项。两者均通过目标控件的原生 API 工作，不模拟键盘、鼠标，不使用剪贴板，不申请前台焦点。执行路径不需要截图。

1.0 推荐先用 `bcu_window_support` 检查目标，再调用 `bcu_text_preview(binding, text, child_hwnd=...)`。已核准的[富文本控件](richtext.md)需要同时提交 `child_hwnd` 和 `rich_rule`。还可用一个已核准的 `qt_rule`、`wpf_rule`、`electron_rule`、`chromium_rule` 或 `widget` 代替子窗口句柄，不能混用。这些接口不经过拼音组合和候选词，不需要修改 Windows 键盘布局。每个绑定只保留一个有效计划，后续用 `bcu_window_apply` 提交一次。

## Windows Forms 包装控件

已测试 Windows Forms 10 的 TextBox 和 ListBox。只匹配明确的 EDIT、LISTBOX 类名格式，再用 [RealGetWindowClassW](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-realgetwindowclassw) 核实底层真实类和顶层窗体后缀。保留原始窗口类、样式、父子链和进程身份，提交时再次检查。排除嵌套下拉输入框、密码和只读输入。RichTextBox、ListView、自绘控件未由这一路径放行。

离屏窗体样本覆盖中文和表情、列表单选、滚动。应用内部的 Text、SelectedIndex 和 TopIndex 参与第二次验证。不能据此推断业务程序会将修改保存到文件或执行后续事件。输入路径参考 [EM_REPLACESEL](https://learn.microsoft.com/en-us/windows/win32/controls/em-replacesel)。

## 使用方法

1. 先确认目标窗口及内容已获用户授权。MCP 默认关闭这两种操作，未在服务环境变量 `BCU_WINDOW_ACTIONS` 开放对应动作时连预演也会被拒绝。按需使用 `text.append`、`list.select` 或两者的逗号分隔列表。
2. 用 `bcu_list_windows` 确认窗口，调用 `bcu_bind(hwnd, pid)`。然后用 `bcu_inspect_controls(binding)` 找到精确子控件句柄。不能仅凭一个类名推测控件用途，目标不明时先确认。
3. 向 `bcu_window_preview` 提交参数。以下为两次相互独立的预演示例，句柄和令牌均需替换成实际值。

```json
{
  "binding": "<binding>",
  "action": "text.append",
  "params": {"child_hwnd": 123456, "text": "补充说明：本次仅修改草稿。"}
}
```

```json
{
  "binding": "<binding>",
  "action": "list.select",
  "params": {"child_hwnd": 123457, "index": 3}
}
```

4. 核对目标及结果后，使用 `bcu_window_apply(plan)` 执行一次。一个绑定仅保留最新计划，30 秒内有效。两个动作都要执行时，每次分别预演和应用。最后调用 `bcu_release(binding)` 解除绑定。

## 追加条件与隐私边界

支持原生 Unicode `Edit`。对于 `RichEdit20W` 和 `RICHEDIT50W`，1.0 会先用 [EM_GETTEXTMODE](https://learn.microsoft.com/en-us/windows/win32/controls/em-gettextmode) 核实控件确实处于纯文本模式。若为富文本或模式未知，则在读取正文前拒绝普通追加并提示 `RICH_RULE_REQUIRED`。正式接口从不修改控件模式。富文本另见[格式校验与范围选择](richtext.md)。

只接受插入点已经位于文本末尾且没有选区的控件。遇到活动选区、选区未知、插入点位于中间、密码掩码、只读、自动大小写转换、嵌入对象、受保护窗口或已知凭证对话框时拒绝。这个检查不能识别所有第三方应用中的机密字段。不要用于密码、验证码或其他敏感信息。

**预演时本机工作进程会短暂读取目标控件的已有文本。** 这是为了核对位置并发现预演后的同长度修改。原文留在短生命周期的本机工作进程里。计划只保留状态摘要、动作参数和窗口绑定，不回传原文或摘要。新增文字仍属于调用请求，可能出现在调用方的对话记录中。

- 追加最多 1,024 个 UTF-16 编码单元。原文与追加后的总量不超过 16,384 个编码单元，同时受目标控件自身容量限制。部分表情占两个单元。换行按 Windows 换行计入上限，单行框拒绝换行。
- 在执行前核对控件所属进程、父子链、样式、窗口几何、原文、选区、容量和前台状态。仅在[选区为空](https://learn.microsoft.com/en-us/windows/win32/controls/em-getsel)且插入点位于末尾时发一次 [EM_REPLACESEL](https://learn.microsoft.com/en-us/windows/win32/controls/em-replacesel)。工具不会选择原文或发送整段替换命令。控件允许时保留其原生撤销能力。
- 写入后逐字比较原文前缀，并核对后缀内容。系统 API 对选区检查和写入使用不同调用，无法与应用的并发编辑组成原子事务。若目标正被用户、自动保存程序或其他工具持续改动，应停止并等待稳定。发现差异后不重复执行，也不覆盖当前内容尝试回滚。

## 列表单选

仅支持标准单列、单选 `ListBox`。索引从 0 开始，`index=3` 表示第四项。索引须小于当前项目数且不超过 65,534。工具不读取项目名称，不触发双击、确认或打开命令。它通过 [LB_SETCURSEL](https://learn.microsoft.com/en-us/windows/win32/controls/lb-setcursel) 设置后读取当前索引，验证索引和列表长度。列表重新排序而总数没变时，不能保证原索引仍是原项目。

列表选择可能产生一个针对选中项的辅助功能焦点通知。工具仅将目标控件、`OBJID_CLIENT` 和精确选项编号三者均匹配的通知计入 `list_item_focus_events`。它持续监控前台切换，并独立比较用户线程和目标线程的活动窗口及实际键盘焦点。其余焦点事件仍会使操作中止。

| 返回字段或代码 | 含义 |
| --- | --- |
| `verified=true` | 控件状态符合预期。追加还会返回 `prefix_preserved=true`，单选返回 `selected_index`。 |
| `ACTIVE_OR_UNKNOWN_SELECTION`、`CARET_NOT_AT_END` | 原文存在被替换或插入中间的风险，操作已拒绝。 |
| `TEXT_PREVIEW_STALE` | 内容或目标在两次调用之间变化，旧计划不可继续使用。 |
| `FOCUS_CHANGED`、`FOREGROUND_CHANGED` | 发现外部操作或意外聚焦，停止后续动作。 |
| `outcome_unknown=true` | 请求可能已到达控件。先核查结果，禁止直接重试。 |

## 样本测试

默认单元测试只操作模拟对象。以下命令会启动独立的屏幕外自建窗口，验证原文、中文后缀、单选索引以及拒绝活动选区、密码框和只读框。不会接收外部窗口参数。

```powershell
python -m bcu.text --self-test
```

经许可，可仅在样本测试进程中设置 `BCU_LIVE_TEXT_CAPTURE=1`，额外使用 `desktop.snapshot` 的 PrintWindow 后端，在内存中比较自建窗口各控件区域的前后像素。只报告区域是否变化，不保存或上传图像，不修改服务的 `BCU_CAPTURE`。像素差异和文本逐字回读是两项独立检查，像素变化本身不能证明每个字形正确渲染。普通测试套件用 `BCU_LIVE_TEXT=1` 选择运行样本及正式计划接口测试。
