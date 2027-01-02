# Codex 的主输入框

适用于 Windows 上已经打开的 Microsoft Store 版 Codex 对话。BCU 不切换线程，不创建新会话，不移动鼠标，不模拟键盘，不占用剪贴板，也不为输入中文切换输入法。草稿和提交互相独立。窗口仍可留在后台，前台仅在空闲时尝试写入。

## 先明确意图

| 用户的请求 | 可以预演的操作 |
| --- | --- |
| 在指定对话的空框写入「请核对清单」 | `fill`。只接受空白占位状态 |
| 在草稿末尾补上「，先别改文件」 | `append`。保留已有纯文本 |
| 把草稿中唯一的「明天」换成「周五」 | `edit`。传入原文 `find` 和替换文字 `text` |
| 删除草稿中唯一的「先别改文件」 | `delete`。只传要删除的已知原文 |
| 把「请核对清单」发送到已打开的「项目讨论」 | 独立的 `submit`。对话和整段内容都必须明确，正文逐字相同且目标空闲 |

编辑和删减使用逐字匹配，出现零次或多次都会停止。清空或替换整份草稿时，把已知的完整原文作为 `find`。服务不提供读取未知正文、正则表达式替换或按当前光标盲写的接口。不要反复尝试字符串来推测私有内容。涉及凭据或隐私内容时停止。

## 配置与调用

五个独立动作是 `codex.fill`、`codex.append`、`codex.edit`、`codex.delete` 和 `codex.submit`，列在 `BCU_WINDOW_ACTIONS`。首次安装和从旧版升级都不会自动授予这些权限。只需要草稿编辑时不要加入提交动作。提交可能启动新一轮任务并产生费用。

在已加载新版插件的客户端，从 `bcu_capabilities` 的 `codex_composer` 字段检查权限。一个对话的实际步骤如下。

1. 核对用户要求和准确的对话 ID。可用宿主提供的 `read_thread(includeTurns=false)` 获取当前标题。调用 `bcu_list_windows(include_titles=false)`，按进程与窗口选择唯一目标，`bcu_bind(hwnd,pid)` 绑定窗口。设备名或程序名不足以确认对话。
2. 调用 `bcu_codex_status(binding, thread_id, thread_title, mode)`。可选参数 `expected_text` 只比较已知的完整草稿，返回 `matches_expected`。不返回原文。`mode` 为 `foreground` 或 `background` 时必须符合用户所指定的位置。`auto` 就地检查并在预演后固定位置。它不会更改位置。
3. 编辑使用 `bcu_codex_draft_preview`，只接受上表中的四个编辑操作。核对 `enabled`、目标、动作、原始参数、位置、变更前后长度以及 `will_submit=false`。动作失败时不补做其他写入。
4. 用户明确说“发送”或“提交”并指定对话和全文后，才使用 `bcu_codex_submit_preview`。传入准确的 `expected_text` 和 `explicit_send=true`。这个布尔值是调用者对本次授权的声明。工具无法独立判断自然语言中的授权，切勿向不可信的调用者开放。只有 `will_submit=true`、`can_submit=true`、`busy=false`、精确正文匹配时才允许执行。
5. 在同一服务中对相符的 `plan` 调用一次 `bcu_window_apply`。有效期最多 30 秒，也受窗口绑定有效期限制。新预演会使本服务中同一对话的旧计划失效。提交不排队，不打断任务，不会通过其他发送接口补发。
6. 检查返回状态，完成后 `bcu_release`。操作失败或超时不重复提交。必要时仅用状态接口确认已知正文。

## 怎样判断结果

`matches_expected` 只核对整段正文。`selection_blocks_write` 单独报告选区是否阻止写入。即使窗口把一段编辑器外部的范围当作选区，仍可以只读确认已知正文。写入后若 `selection_blocks_next_write=true`，不要自动清除选区或发起新的修改。

| 回报 | 可得出的结论 |
| --- | --- |
| 编辑返回 `verified=true`、`independent_readback=true` | 当前编辑器的三个读取接口与预期一致，另一个读取进程也核对了结果。应用内部持久化和撤销历史仍由 Codex 决定 |
| `initial_readback_stale=true` | 编辑后首个客户端持续读到原稿。独立只读进程在原窗口和编辑器中连续两次核对了目标正文。只执行过一次写入 |
| `send_invoked=true`、`composer_cleared=true` | 针对已验证的发送按钮调用过一次，随后输入框清空 |
| `submitted=true`、`busy_after=true` | 按钮调用、清空和忙碌状态变化均已观察到。仍为本地证据，`delivery_verified=false` |
| `outcome_unknown=true` | 可能已有副作用，或尚无足够证据判断结果。禁止重发、回滚或强制夺回焦点 |
| `write_attempted=false` | 没有发出该次编辑或提交。目标不符、过期、权限不足等也可能直接返回错误代码 |
| `COMPOSER_CONNECTION_UNAVAILABLE` | 辅助功能客户端连接失败。检查 `write_attempted` 与 `outcome_unknown`，后续独立回读也可能遇到连接失败 |
| `discovery_reconnected=true` 或 `reader_reconnected=true` | 初次发现控件或独立读取结果时遇到可恢复的连接问题，重新建立了一次只读连接 |

## 实现和边界

- 进程身份需同时匹配应用包家族、程序路径和窗口。桌面程序可能名为 `ChatGPT.exe`，不会凭该文件名判断产品。BCU 使用随安装包提供的 Codex CLI，只调用 [App Server](https://developers.openai.com/codex/app-server/) 初始化和 `thread/list`，按标题交叉核对未归档及归档列表。未请求消息历史，不调用 `turn/start` 或 `turn/steer`。结果分页、标题重复、标题更改、ID 不符时停止。
- 当前界面的文档地址没有可直接核对的会话 ID。BCU 交叉检查本地唯一标题、文档标题、标题栏按钮、主编辑器和工具栏。这是一种间接识别。临时提问卡片、多个编辑器、其他同进程窗口处于前台、未知布局与疑似附件均可能导致拒绝。无法确认身份时不要通过通用按钮或坐标绕开。
- 直接使用 Windows UI Automation。创建客户端后[关闭自动聚焦](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomation2-put_autosetfocus)，对单一 ProseMirror 控件核对 Value、Text 和 Legacy 接口及[文字属性](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-textattribute-ids)。草稿仅调用一次 ValuePattern，提交仅调用一次 InvokePattern。不提供脚本、浏览器调试或通用点击入口。
- 客户端在最初的只读发现期间遇到[元素暂不可用或超时](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-error-codes)等指定错误时，最多重建一次读取连接。焦点监视在此期间一直有效，窗口运行时标识必须一致。拒绝、身份不明、授权不足、写入和提交都不会触发这个分支。
- 本地校验绑定了进程创建时间、原有前台窗口、原草稿、选区和可观察光标、按钮身份及状态。对折叠光标检查[所属元素](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomationtextrange-getenclosingelement)，再验证光标前后两段内容能完整还原正文。反向或不明选区阻止写入。`not_exposed` 表示未聚焦的控件没有提供选区，这不能证明应用内部没有选区。
- 写入前再次核对。监视前台变化和 Codex 的焦点事件，前台还检查最近的用户输入。提交在编辑器持有键盘焦点时拒绝，因为表单清空可能导致内部焦点变化。不会为通过检查而主动让输入框失焦。`Steer`、`Queue` 和 `Stop` 都属于忙碌状态。
- 原生接口无法提供跨应用的原子提交。应用仍可能在最终核对之后切换状态。读回成功不能证明草稿已经保存到磁盘或服务端，后台无障碍树也可能隐藏编辑器内部选区。修改可能移动编辑器内部光标。避免与用户同时编辑同一个输入框。
- 编辑时仅在目标输入框上临时订阅 [Windows 文字变更通知](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-handlingtextrelatedevents)。回调只计数，不采集发件控件或文字，不监听键盘。操作结束即解除订阅。通知仅辅助决定回读时机，不能代替正文比对。提交不使用这个通知。
- 若草稿编辑后首个读取客户端持续报告原文，使用带本次随机密钥的原稿与目标摘要进行独立核对。只读进程收到的是目标身份与摘要，不接收待写的正文或替换词。它只在仍能验证原稿时短暂等待，看到目标正文后还要复核一次。发现第三种内容、身份变化或读回不一致时拒绝确认。提交不适用这个分支，任何失败都不会触发再次写入。
- 只接受限定范围的纯文本，最多 8192 个 UTF-16 单元。支持中文、常用表情和 LF 换行。拒绝可见非空选区、富格式、混合字重、嵌入对象、歧义空白和拆分组合字符等情况。UI 版本、语言、窗口大小或按钮布局变化都可能让路径关闭。
- 草稿内容和标题会作为本次工具参数进入调用方上下文。BCU 不把正文写入自身日志或返回给调用者，成功预演所需的信息仅短期保留在本地服务中。应用和宿主有各自的数据保留行为。

## 离线复测

先根据[开发样本说明](../tests/composer-lab/README.md)准备本地 Electron 与 ProseMirror 依赖。在仓库根目录运行下列命令。

```powershell
$env:BCU_TEST_COMPOSER_LAB = '1'
$env:BCU_TEST_CODEX_INPUT = '1'
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_composer_lab.py' -v
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_codex_input*.py' -v
```

样本使用非输入桌面和无网络表单，独立记录编辑器模型、焦点和提交次数。测试使用专属样本窗口和测试桌面守卫，实际调用正式的编辑器识别、写入、按钮及回读代码。离线验证覆盖前后台参数绑定和三种初始内部焦点，不能替代对每个真实桌面环境的验收。没有向真实对话提交测试消息。
