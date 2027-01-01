# 标准 Windows RichEdit 富文本

支持已打开的原生 Unicode `RICHEDIT50W` 和 `RichEdit20W` 控件。可以检查长度和选区、查找已知短语、选中字符范围、定位插入点并在文末追加中文。操作不使用鼠标、键盘、输入法、剪贴板或屏幕截图。目标应用无需安装接收器。

**适用范围**　目标须是已绑定窗口的直接子控件，同进程、同线程，具有唯一控件 ID，且能通过 [AccessibleObjectFromWindow](https://learn.microsoft.com/windows/win32/api/oleacc/nf-oleacc-accessibleobjectfromwindow) 返回 [ITextDocument](https://learn.microsoft.com/en-us/windows/desktop/api/Tom/nn-tom-itextdocument)。这项功能未接入 Word，不查找活动 Office 实例，不加载、保存或关闭任何文档。其他 RichEdit 变体、WPF RichTextBox、自绘编辑区、网页编辑器及现代记事本的兼容性需要分别验证，不能从软件名称推断。

## 如何选择接口

| 目的 | 调用 | 结果与限制 |
|---|---|---|
| 查看状态 | `bcu_rich_status(binding, child_hwnd)` | 返回文本长度、当前选区、只读标记及是否有匹配规则。只有规则匹配时才读取格式摘要 |
| 定位已知短语 | `bcu_rich_find(binding, child_hwnd, rule, needle)` | 需独立 `rich.find` 规则。区分大小写，按原文精确匹配，统计重叠命中。仅唯一命中且起止位置均通过字符边界检查时，才返回位置和粗体、斜体、下划线标志 |
| 选择或定位 | `bcu_window_preview`，动作为 `rich.select` | 指定 `rule`、`child_hwnd`、`start`、`end`。起止相同只移动控件内插入点。可附 `expect_text` 要求指定短语仍然唯一且位于该范围 |
| 追加文字 | `bcu_text_preview` | 同时传 `child_hwnd`、`rich_rule` 和 `text`。仅接受末尾空选区。不给模型覆盖全文的接口 |

长度和位置按 Text Object Model（TOM）的 UTF-16 单元计算，从 0 开始。范围 `[start, end)` 包含起点，不包含终点。一个普通汉字占一个单元，部分表情占两个。段落换行按一个单元计算，控件隐含的最后一个段落标记不计入长度。不要直接使用文件字节偏移或其他控件返回的换行长度。

## 字符边界和查询结果

`matches` 统计字面命中数量。是否存在可用于后续预览的范围，请另看 `range_status`。

| range_status | 含义 |
|---|---|
| `no_match` | 未找到指定短语 |
| `ambiguous` | 有多处字面命中，无法唯一定位 |
| `unsafe_boundary` | 只命中一次，但选中它会切开受保护的字符序列 |
| `unique` | 唯一命中且边界检查通过，提供 `start`、`end` 和局部格式标志。选中它仍须另有 `rich.select` 权限 |

例如文本为 `👍🏻🇨🇳🇯🇵` 时，查找 `👍` 虽有一次命中，但不会返回偏移或格式。完整的 `🇨🇳` 位于 `[4,8)`，相邻旗帜之间可以定位。选择或折叠插入点时，超出当前正文范围将返回 `INVALID_RANGE`，落在受保护序列内部返回 `INVALID_CHARACTER_BOUNDARY`。如果追加的首个符号会与原本最后一个字符合并，也会拒绝追加。

Windows PowerShell 5.1 依赖的旧版 .NET 对部分表情会给出过细的边界。工作进程保留 `StringInfo` 的组合字符检查，再按 UTF-16 码位处理代理对、零宽连接符、肤色修饰符、普通和补充变体选择符、emoji 标签及结束符。对连续的区域指示符按照 [Unicode 文本分段规则 GB12 和 GB13](https://www.unicode.org/reports/tr29/#GB12) 从左向右配对。相关示例另见 [Unicode Emoji 标签序列](https://www.unicode.org/reports/tr51/#def_emoji_tag_sequence)。这些保护覆盖常见序列，不能保证所有书写体系和复杂字形都能正确分段。包含不可打印控制字符的查询和新增文字仍受原有输入限制。

## 独立授权

先通过 `bcu_bind` 和 `bcu_inspect_controls` 核对目标及子句柄。服务环境中的 `BCU_RICH_RULES` 指向由用户审核的本地 JSON 文件。默认空表是 `{"version":1,"rules":[]}`。以下示例使用虚构路径和窗口名称。

```json
{
  "version": 1,
  "rules": [
    {
      "rule": "findDraft",
      "action": "rich.find",
      "executable": "C:\\Example\\Draft.exe",
      "window_class": "ExampleDraftFrame",
      "control_class": "RICHEDIT50W",
      "control_id": 731
    },
    {
      "rule": "markDraft",
      "action": "rich.select",
      "executable": "C:\\Example\\Draft.exe",
      "window_class": "ExampleDraftFrame",
      "control_class": "RICHEDIT50W",
      "control_id": 731
    },
    {
      "rule": "appendDraft",
      "action": "rich.append",
      "executable": "C:\\Example\\Draft.exe",
      "window_class": "ExampleDraftFrame",
      "control_class": "RICHEDIT50W",
      "control_id": 731
    }
  ]
}
```

三个权限可以单独配置。写入还需要在 `BCU_WINDOW_ACTIONS` 中明确启用 `rich.select` 或 `rich.append`，不能替换成普通纯文本权限。规则别名以英文字母开头，最多 48 位，后续允许英文字母、数字、下划线和短横线。控件 ID 必须为 1 到 65534 之间的整数。文件限 64 KiB、64 条规则，拒绝通配路径、重复规则、未知字段、非本地可执行文件路径及已知的敏感目标。

## 例子

假设一个测试文档内容为“开始 Bold 斜体”，下一段为“结尾”。用 `bcu_rich_find` 查找用户已知且非敏感的 `Bold`，应得到一次命中、`start=3`、`end=7`。选择该词时，向 `bcu_window_preview` 提交以下参数。

```json
{
  "binding": "<本次绑定>",
  "action": "rich.select",
  "params": {"rule":"markDraft","child_hwnd":123456,"start":3,"end":7,"expect_text":"Bold"}
}
```

确认目标和范围后，把一次性 `plan` 交给 `bcu_window_apply`。选择动作会改变当前选区。在追加之前，再读一次状态，核对文末位置。若当前长度为 13 且用户允许移动插入点，可将 `start` 与 `end` 同设为 13，去掉 `expect_text`，重新预览并确认。

然后向 `bcu_text_preview` 提交以下参数。

```json
{"binding":"<本次绑定>","child_hwnd":123456,"rich_rule":"appendDraft","text":"追加中文"}
```

实际提交后检查 `verified`、`prefix_preserved`、`format_preserved` 和 `after_selection`。**TOM 在文末插入后可能保留原插入点。** 在两种测试控件中，长度从 13 变为 17，而插入点仍在 13。下一次写入前必须重新定位。经单独授权把选区折叠至 `[17,17)` 后，续写“续写”得到长度 19。工具不会自动挪动插入点来绕开追加条件。

## 为什么保留格式

工具为文末创建 [零宽文本范围](https://learn.microsoft.com/en-us/windows/win32/api/tom/nf-tom-itextdocument-range)，仅对该范围调用 [ITextRange::SetText](https://learn.microsoft.com/en-us/windows/win32/api/tom/nf-tom-itextrange-settext)。[EM_SETSEL](https://learn.microsoft.com/en-us/windows/win32/controls/em-setsel) 仅用于用户单独指定的选区操作。预览和应用都检查窗口身份、控件样式、权限文件、原文与选区。私有状态摘要还包含常用字体和段落属性。工作进程在提交前为每段原文保存独立字体和段落对象，完成后检查原文和新增内容，再用 [ITextFont::IsEqual](https://learn.microsoft.com/en-us/windows/win32/api/tom/nf-tom-itextfont-isequal) 与 [ITextPara::IsEqual](https://learn.microsoft.com/en-us/windows/win32/api/tom/nf-tom-itextpara-isequal) 对比各原始区间。

这里验证的是 TOM 能观察到的原文、字符格式与段落属性。新增文本的样式由控件决定，行折返和页面布局可能随文字增加而变化。应用可能另有撤销、校验、自动保存或重新排版逻辑。不能把控件回读成功解读为文件已经保存。

## 限制与异常处理

- 追加为单行可打印文本，每次最多 256 个字符。查找和 `expect_text` 最多 128 个字符。原文及追加后的文本限 8192 个 UTF-16 单元，原始格式片段最多 64 段，另受编辑器容量约束。
- 只在授权后的本机短生命周期工作进程中检查正文，正常返回不包含原文或原文摘要。用户主动提供的查询、预期文本和新增文字仍属于调用参数。不得用查找功能猜测未知内容，也不要输入密码或密钥。
- 拒绝受保护、隐藏、含嵌入对象、密码、只读写入和无效字符边界等情形。`expect_text` 可以防止意外选中内容已经变更或重复的短语。Unicode 边界检查会拒绝截断代理对等情况，复杂字形仍须按预览核实。
- 前台变化、目标焦点异常、内容或规则变化会使本次操作停止。程序间验证和提交无法组成原子事务。出现 `outcome_unknown=true` 时，先核查当前状态，不自动重试或覆盖式回滚。

## 复测

默认单元测试不接触真实应用。在 Windows 上会用 Windows PowerShell 5.1 直接编译与工作进程相同的纯字符串边界检查类，逐一验证测试文本的全部 UTF-16 偏移。设置下列开关后，额外运行系统原生控件实验，包含肤色修饰符、连续旗帜、完整短语选中和越界拒绝。

```powershell
$env:BCU_TEST_RICH = '1'
python -m unittest discover -s tests -p test_richtext.py -v
```

`bcu.richtext.rich_probe()` 只接受内建样本。两种编辑器均在全新的非输入 Win32 桌面创建，使用中英文、粗体、斜体、下划线、不同颜色和段落。除 TOM 内部复核外，另一个只读进程用 UI Automation 和标准纯文本读回验证正文与样式。旧版 `RichEdit20W` 的 UIA 文档范围可能额外包含结尾段落标记，只有控件类型、预期标记和独立纯文本均一致时才接受。实验不启动 Word，不触碰用户窗口、文件或模板。
