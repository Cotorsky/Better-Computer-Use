# Notepad++ 的 Scintilla 后台操作

此适配器支持已打开、位于后台的可信 Notepad++ 主编辑区。它可以定位显示行、选择 Unicode 范围，也可以在短文档末尾直接追加中文。整个过程不启动应用、不发全局键鼠输入、不使用剪贴板、不截图，不要求切换输入法。

## 适用范围

首先确认本机已安装或自行配置了可信的 Notepad++。将服务环境变量 `BCU_EDITOR_EXE` 指向其 `notepad++.exe` 绝对路径。若没有这款应用，留空即可。服务不会代为安装。按需在 `BCU_WINDOW_ACTIONS` 中启用下表里的具体动作，默认全部关闭。

1. 用 `bcu_list_windows` 和 `bcu_bind` 绑定用户指定的窗口。用 `bcu_inspect_controls` 找到其中可见的 `Scintilla` 子窗口。
2. 调用 `bcu_editor_status(binding, child_hwnd)` 获取当前字节数、字符数、行数、选区和滚动范围。状态查询不返回文档内容。
3. 用 `bcu_window_preview(binding, action, params)` 预演，核对目标和用户意图。收到明确授权后，用 `bcu_window_apply(plan)` 消费一次性的短期计划。追加文本也可通过 `bcu_text_preview` 请求预演。

| 动作 | 示例参数 | 含义 |
| --- | --- | --- |
| `editor.scroll` | `{"child_hwnd":1234,"first_line":10}` | 将第 11 个显示行放到顶端，按 0 起算。自动换行可能让一行占多个显示行。折叠或超范围时拒绝操作。 |
| `editor.select` | `{"child_hwnd":1234,"start":0,"end":3}` | 选择前三个 Unicode 码点，左闭右开。起止相等时移动插入点。已有非空选区时拒绝替换。选择可能滚动文档。 |
| `editor.append` | `{"child_hwnd":1234,"text":"中文验证🌟"}` | 仅在光标已停在文档末尾且没有选择时追加。不会按回车、提交表单或保存文件。 |

示例中的 1234 必须换成已绑定窗口实际返回的子窗口句柄。支持版本门槛为 Notepad++ 8.9，实测版本是 8.9.9.1 x64。当前要求普通 UTF-8、单个可见主编辑区、单个线性选区、无虚拟空格，窗口不能在前台或被最小化。正在录制或播放宏、出现补全或参数提示时会拒绝操作。其他使用 Scintilla 的软件需要独立验证文档身份和宿主行为。

## 直接输入中文与验证

中文追加使用 Windows 的 [WM_UNICHAR](https://learn.microsoft.com/windows/win32/inputdev/wm-unichar)。服务先询问目标是否接受 Unicode 标量，再向同一已验证控件逐个传递码点。无需输入拼音、切换中英文模式或模拟按键。可参阅 [Notepad++ 内置 Scintilla 的消息处理实现](https://github.com/notepad-plus-plus/notepad-plus-plus/blob/v8.9.9.1/scintilla/win32/ScintillaWin.cxx#L2011-L2022)。所有跨进程消息只携带数值参数，不传递指针，不访问远程内存。

文档最大 4 MiB。为验证追加前后原文一致，追加只支持原文不超过 2048 个 UTF-8 字节，单次最多 64 个可打印码点。禁止换行、制表符、控制字符，以及容易触发自动补全的引号、成对括号等。只读、覆盖模式或禁用撤销时同样拒绝。

追加预演和执行都要通过 [Scintilla](https://www.scintilla.org/ScintillaDoc.html) 的 `SCI_GETCHARAT` 在本机逐字节读取短文档，校验完整原文与追加部分。原文不随工具结果返回，计划内仅保存带密钥的摘要。只对获准读取和修改的非敏感文档使用。选择采用 `SCI_POSITIONRELATIVE` 和 `SCI_COUNTCHARACTERS` 在码点和 UTF-8 字节位置之间双向验证，不能准确换算就拒绝。组合字符或多码点 emoji 可能在屏幕上表现为一个字形。

Windows 权限、焦点变化、编辑器扩展、用户同时编辑、文档切换或应用自动完成均可能影响结果。逐码点追加不具备事务性。只要有写入尝试且无法完整回读，就会返回 `outcome_unknown=true`。此时可能已有部分内容写入，请检查实际结果，不自动重试、补齐或撤销。

## 可复现实验

普通单元测试不启动程序。可选集成测试只接受[官方 8.9.9.1 发布页](https://github.com/notepad-plus-plus/notepad-plus-plus/releases/tag/v8.9.9.1)的 `npp.8.9.9.1.portable.x64.zip`，SHA-256 必须为 `cbcefa34677e10fe6dd19802f7d6b3b9860cd6de62afeaae7680e09c51b47779`。仓库不含该包。运行以下命令时请将示例路径改为本地已校验的 ZIP。

```powershell
$env:BCU_TEST_EDITOR_ZIP = 'D:\samples\npp.8.9.9.1.portable.x64.zip'
python -m unittest discover -s tests -p 'test_editor*.py' -v
```

测试提取白名单内的可执行文件和本地配置到临时目录，启动全新进程，使用独立的非输入 Win32 桌面。不会切换桌面、读取用户编辑器窗口或加载日常会话。普通桌面生产守卫在没有前台窗口时会拒绝操作。测试专用守卫分别监测真实输入桌面的前台及焦点和私有桌面内目标线程的焦点，复用正式编辑动作与回读实现。

实测合成文件有 1408 字节。先将首个显示行从 0 移到 10，再移动到末尾、追加 `中文验证🌟` 并选中新增的 5 个码点。最终读取 1424 字节，原文完整，磁盘文件未改写。输入桌面前台线程和目标编辑线程的键盘布局前后均一致，未观测到焦点或前台变化。独立测试未覆盖日常桌面的全部并发操作、第三方插件或其他 Scintilla 宿主。
