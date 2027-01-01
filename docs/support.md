# Better Computer Use 0.5.0 应用与系统操作清单

本清单对应已授权的日常 Windows 插件方案。用 `bcu_capabilities` 查看实际权限，用 `bcu_route` 选择接口，用 `bcu_window_support` 检查一个已绑定窗口。安装信息见[插件说明](plugin.md)。遇到命名冲突、受保护控件或目标切到前台时停止。所有实际修改均需用户明确指定目标和操作。

## 哪些操作今天就能尝试

| 当前状态 | 范围 |
| --- | --- |
| 已注册 | 33 个 MCP 工具。按需单窗口截图，窗口身份校验，控件检查，文件适配，后台诊断，系统读取与受限预演 |
| 7 类可直接预演的动作 | 文件夹刷新与按名选中、向上和向下滚动、原生文本末尾追加、列表单选、报表列表滚到指定行。每次都要通过窗口、控件与状态检查 |
| 18 类仍需规则的动作 | 原生控件 3 类、主动接入组件 5 类、Qt 4 类、WPF 4 类、Electron 2 类。安装时五张规则表均为空，尚未授权任何具体应用或按钮 |
| 日常未配置 | 专用 Scintilla 编辑器的追加、选区、滚动三个动作。仅用于开发样本，不安装或启动额外编辑器 |
| 系统设置 | 9 类音频和媒体动作、1 类输入布局动作已授权。按窗口切换仍受 Windows 全局模式限制。亮度、切网保持只读 |

25 个已启用的动作类型不表示有 25 款软件已经适配。表中“样本通过”是对特定控件和版本的证据，不能推广到任意第三方程序。真实业务应用只有在目标唯一且符合本地规则时才能操作。

## 应用

| 目标 | 能做的操作 | 验证和限制 |
| --- | --- | --- |
| Windows 文件资源管理器 | 按窗口和 tab_id 绑定已打开的本地文件夹，读项目数、选中数、最小化状态，刷新，按精确文件名选中 | 真实最小化窗口读取和选中保护已验证。保留已有选择，不对有选择的窗口刷新，不通过选中操作打开文件 |
| 标准 Win32 控件 | 子窗口枚举，UIA 结构，Edit/RichEdit 末尾追加中文、ListBox 单选、多行文本和列表滚动 | 先打开样本再启动 MCP，滚动 0→4→0。三种文本框回读原文和追加内容。拒绝密码、只读、有选区或光标不在末尾的输入 |
| Windows Forms | 核对底层 Edit 和 ListBox 后可直写中文、单选、上下滚动 | 无接收器的独立离屏窗体，应用内部回读“Original中文🌟”、第 3 项和顶部索引 3。未放行任意包装类 |
| 标准报表列表 | SysListView32 报表模式下滚到指定行，保留选择 | 独立样本从第 71 行回到第 1 行，选中项不变。拒绝虚拟列表、标签编辑及自绘模式 |
| 原生按钮与下拉菜单 | 复选框勾选、单选下拉菜单、具备结果回读的刷新按钮 | 已在样本通过。日常未指定任何按钮，不能任意点击坐标、发送或确认对话框 |
| After Effects | 通过已有 AfterEffectsMCP 查询当前工程、合成与图层，按授权使用专用编辑工具 | 已在真实最小化应用取得工程响应。没有修改用户工程 |
| Eagle | 通过已有 Eagle MCP 查询版本、素材或文件夹详情 | 真实应用版本查询成功。没有改动素材 |
| Photoshop | 通过 Photoshop MCP 查询文档、图层并调用连接器支持的操作 | 支持离线 PSD/PSB 文件头及主图层块计数检查。未启动日常 Photoshop |
| Edge / Chrome | 复用宿主扩展，按标签页 ID 与 DOM 读取或操作网页 | Edge 已核对连接和标签枚举。Chrome 本轮未连接，未操作真实网页 |
| VS Code | 隔离桌面诊断 JSON、TypeScript、JavaScript。已安装的扩展只在手动发布时共享摘要 | 摘要五分钟过期，包含计数和状态，不含正文。独立诊断使用显式提供的文本，不能接管日常编辑器 |
| Excel | 在独立隐藏实例新建纯值 .xlsx，重开并逐值回读 | 真实样本验证。不会改已有工作簿，不接收公式 |
| Blender | 读取已保存工程摘要，修改静态对象局部坐标并另存 | 真实 Blender 工程副本验证。未保存工程需要现有宿主接口 |
| ComfyUI | 预览配置、节点参数和位置的 JSON 改动，另存校验过的副本 | 样本文件验证。不自动加载或排队生成 |
| Qt 6 原生 | QLineEdit 中文追加、QCheckBox 勾选、QListWidget 单选、QScrollBar 小步滚动 | 未安装 BCU 接收器的 PySide6 样本，在非输入桌面独立回读。须匹配 [Qt 规则](thirdparty.md) |
| WPF 原生 | TextBox 直填或追加中文、CheckBox 勾选、ListBox 选择和逐行滚动 | 非输入桌面回读，含虚拟化列表。排除有选区、光标居中和只读框。窗口重建后重新核对 [WPF 规则](wpf.md) |
| Electron 原生 | 经验证的 Electron 41.0.0 本地页面，空框直填中文、滚动区域上下一个小步 | 独立回读通过。无法确认文末时拒绝已有文字的输入框。会改变控件焦点的勾选与列表操作未开放。见[范围](electron-stock.md) |
| Qt / Electron 主动接入 | 中文追加、复选框、按钮、选择、滚动 | 真实框架样本验证，要求应用自己的接收器和逐控件授权 |
| 其他桌面应用 | 先检查窗口结构、控件候选、单窗口画面，再决定接口 | Chromium 自绘窗口、游戏、画布、自定义组件和权限更高的进程没有通用写入保证。没有合适接口时停止 |
| 可选编辑器样本 | 独立的 Notepad++ / Scintilla UTF-8 试验 | 只用于临时开发环境。没有日常安装或授权，不作为 Windows 记事本的替代程序 |

## 已开窗口的操作协议

1. 用 bcu_list_windows 找窗口。默认不返回标题。bcu_bind 校验 HWND、PID、进程创建时间等信息，令牌在当前 MCP 进程中最多有效 5 分钟。
2. bcu_route 可接收 binding 和 goal。目标不匹配时停止。浏览器、AE 等交给已有连接器后，仍需重新确认文档或标签页。绝不把一个文件副本当成当前编辑器。
3. bcu_window_support 进行结构检查，区分候选操作和需要规则的操作。bcu_inspect_controls 返回子控件编号和几何信息。bcu_uia_tree 只返回角色、可用及离屏状态、模式提示，排除密码节点，不索取正文。识别结果本身不授权写入。
4. 中文或其他文字优先用 bcu_text_preview，准确传入 child_hwnd、widget、qt_rule、wpf_rule、electron_rule 中的一种。其他操作使用 bcu_window_preview。预演不写入。成功且授权的操作返回最多 30 秒有效的计划。每个绑定只保留最新的可执行计划。
5. 将计划交给 bcu_window_apply 一次。目标、选中状态、滚动位置或焦点不符合条件时停止。执行过程中发生变化时，结果可能未知，禁止盲目重放。完成后 bcu_release。

| goal | 实际动作 | params |
| --- | --- | --- |
| refresh | explorer.refresh | {} |
| select | explorer.select | {"item":"sample.txt"} |
| scroll.down | scroll.down | {"child_hwnd":12345,"lines":3} |
| scroll.up | scroll.up | {"child_hwnd":12345,"lines":1} |
| append | text.append | {"child_hwnd":12345,"text":"追加说明"} |
| select | list.select | {"child_hwnd":12345,"index":2} |
| reveal | report.reveal | {"child_hwnd":12345,"index":70} |
| check | control.check | {"child_hwnd":12345,"checked":true} |
| select | control.select | {"child_hwnd":12345,"index":1} |
| click | control.invoke | {"child_hwnd":12345} |
| append/check/click/select/scroll | widget.append、widget.check、widget.invoke、widget.select、widget.scroll | 用 widget 指定本地登记的控件名，其他参数见应用侧协议 |
| append/check/select/scroll | qt.*、wpf.* | rule 与 text、checked、index 或 lines 中的一项，WPF 滚动只允许 ±1 |
| append/scroll | electron.append、electron.scroll | 指定 rule 与 text 或 lines，滚动只允许 ±1 |

文件夹多标签操作先用 bcu_explorer_tabs 查询，再将 tab_id 传给状态与预演。按钮只能调用人工核准且具有结果控件的刷新动作。规则为空时，动作白名单不能单独授权按钮。详见[原生规则](control.md)、[应用侧协议](widgets.md)、[后台工作台](workbench.md)及[设备支持检查](readiness.md)。

示例句柄不能直接用于实际任务。选中仅适用于当前目录中精确匹配的普通项目，不保证滚动到屏幕内。文件夹刷新使用已有视图，检查同一窗口、文件夹、选中数、最小化状态，不保证操作系统已经完成所有异步绘制。

其他路由目标包括 inspect、live、create、copy、move、diagnose。系统路由传入 app=system，并用 volume、audio、media、brightness、input 或 wifi 指定目标。

## Windows 设置

| 功能 | 查询 | 可预演的写入 | 本轮注册 |
| --- | --- | --- | --- |
| 默认多媒体输出 | volume.get | volume.set、volume.mute | 已允许 |
| 单个音频会话 | audio.sessions | audio.set、audio.mute | 已允许，系统提示音只读 |
| 系统媒体会话 | media.status | media.play、media.pause、media.toggle、media.previous、media.next | 已允许，需要播放器支持 |
| 显示器 | brightness.list | brightness.set | 仅查询和预演 |
| 键盘布局 | input.list | input.set | 已开插件权限。系统保留全局模式，返回 GLOBAL_LAYOUT_MODE，不生成逐窗口切换计划 |
| 无线网络 | wifi.list | wifi.connect | 仅查询和预演，只支持已保存配置 |
| 接口清单 | capabilities | 无 | 只读 |

系统写入使用 bcu_system_preview 和 bcu_system_apply，计划有效期为 60 秒，与窗口计划不通用。配置许可不等于用户指令。真实音量、网络、播放状态不用于自动验收。

## 当前边界

- 日常启用按需单窗口截图。PrintWindow 与 Windows.Graphics.Capture 都要求有效绑定，不能整屏截取、定时截取或自动回退到其他窗口。被请求的图片会进入调用方上下文，服务本身不将截图存为文件。
- 输入中文可直接传递 Unicode 字符串。Windows 全局输入方式、候选词和前台拼音状态无需切换。需要依赖模拟按键、提交表单、编辑富文本画布或替换任意选区的任务不在直接输入范围内。
- 在已核实的其他应用间切换时，部分 Win32 控件可以继续工作。Qt、WPF、Electron 和 Shell 条件更严格。多个 BCU 服务同时操作同一目标进程时返回 TARGET_BUSY，不能重放先前计划。见[并发保护](concurrency.md)。
- 应用可以自行弹窗或改变焦点。事件监听可以中止后续动作，无法撤销已经发生的焦点变更。未提供系统级第二套鼠标和键盘。
- 经典控件滚动使用 [LB_SETTOPINDEX](https://learn.microsoft.com/en-us/windows/win32/controls/lb-settopindex) 和 [EM_LINESCROLL](https://learn.microsoft.com/en-us/windows/win32/controls/em-linescroll)。不把浏览器、专业画布或自绘 UI 假定为这两类控件。
- 私有 Win32 桌面只隔离显示与输入，不提供虚拟机级的进程安全边界。仅启动固定诊断程序，不接受任意命令，不执行用户代码。
