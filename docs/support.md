# 0.4.0.dev1 应用与系统操作清单

表中“已验证”说明验证用的对象和方法。安装环境使用 bcu_capabilities 查询实际权限和已配置路径，使用 bcu_route 获取调用建议。路由存在不代表连接器已经安装，也不会自动执行下一步。

## 应用

| 目标 | 能做的操作 | 验证和限制 |
| --- | --- | --- |
| Windows 文件资源管理器 | 按窗口和 tab_id 绑定已打开的本地文件夹，读项目数、选中数、最小化状态，刷新，按精确文件名选中 | 真实最小化窗口读取和选中保护已验证。保留已有选择，不对有选择的窗口刷新，不通过选中操作打开文件 |
| 标准 Win32 控件 | 子窗口枚举，UIA 结构，Edit/RichEdit 末尾追加中文、ListBox 单选、多行文本和列表滚动、规则限定的复选框/下拉框/刷新按钮 | 先打开测试窗口再启动 MCP，完成 0→4→0 回读。禁止密码框、任意点击、通用拖拽和组合键 |
| After Effects | 通过已有 AfterEffectsMCP 查询当前工程、合成与图层，按授权使用专用编辑工具 | 已在真实最小化应用取得工程响应。没有修改用户工程 |
| Eagle | 通过已有 Eagle MCP 查询版本、素材或文件夹详情 | 真实应用版本查询成功。没有改动素材 |
| Photoshop | 通过 Photoshop MCP 查询文档、图层并调用连接器支持的操作 | 支持离线 PSD/PSB 文件头及主图层块计数检查。未启动日常 Photoshop |
| Edge / Chrome | 复用宿主扩展，按标签页 ID 与 DOM 读取或操作网页 | Edge 已核对连接和标签枚举。Chrome 本轮未连接，未操作真实网页 |
| VS Code | 隔离桌面诊断 JSON、TypeScript、JavaScript。配套扩展可发布已打开编辑器的统计摘要 | 已用隔离宿主通过正确与错误样本。未配置状态发布时不能读取日常编辑器摘要，独立诊断不读未保存文档 |
| Excel | 在独立隐藏实例新建纯值 .xlsx，重开并逐值回读 | 真实样本验证。不会改已有工作簿，不接收公式 |
| Blender | 读取已保存工程摘要，修改静态对象局部坐标并另存 | 真实 Blender 工程副本验证。未保存工程需要现有宿主接口 |
| ComfyUI | 预览配置、节点参数和位置的 JSON 改动，另存校验过的副本 | 样本文件验证。不自动加载或排队生成 |
| Qt / Electron | 接入式中文追加、复选框、按钮、选择、滚动 | 可控的真实框架样本验证，不适用于未接入的第三方软件 |

## 已开窗口的操作协议

1. 用 bcu_list_windows 找窗口。默认不返回标题。bcu_bind 校验 HWND、PID、进程创建时间等信息，令牌在当前 MCP 进程中最多有效 5 分钟。
2. bcu_route 可接收 binding 和 goal。目标不匹配时停止。浏览器、AE 等交给已有连接器后，仍需重新确认文档或标签页。绝不把一个文件副本当成当前编辑器。
3. bcu_inspect_controls 返回原生子控件编号和几何信息。bcu_uia_tree 只返回有限深度的角色、可用及离屏状态、模式提示，排除密码节点，不索取标题、文本或数值。模式提示不能证明调用安全。
4. 在获得目标操作授权后，调用 bcu_window_preview。预演不发送写入。成功且授权的操作返回最多 30 秒有效的计划。每个绑定只保留最新的可执行计划。
5. 将计划交给 bcu_window_apply 一次。目标、选中状态、滚动位置或焦点不符合条件时停止。执行过程中发生变化时，结果可能未知，禁止盲目重放。完成后 bcu_release。

| goal | 实际动作 | params |
| --- | --- | --- |
| refresh | explorer.refresh | {} |
| select | explorer.select | {"item":"sample.txt"} |
| scroll.down | scroll.down | {"child_hwnd":12345,"lines":3} |
| scroll.up | scroll.up | {"child_hwnd":12345,"lines":1} |
| append | text.append | {"child_hwnd":12345,"text":"追加说明"} |
| select | list.select | {"child_hwnd":12345,"index":2} |
| check | control.check | {"child_hwnd":12345,"checked":true} |
| select | control.select | {"child_hwnd":12345,"index":1} |
| click | control.invoke | {"child_hwnd":12345} |
| append/check/click/select/scroll | widget.append、widget.check、widget.invoke、widget.select、widget.scroll | 用 widget 指定本地登记的控件名，其他参数见应用侧协议 |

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
| 键盘布局 | input.list | input.set | 仅查询和预演，按窗口切换还需要系统启用按应用模式 |
| 无线网络 | wifi.list | wifi.connect | 仅查询和预演，只支持已保存配置 |
| 接口清单 | capabilities | 无 | 只读 |

系统写入使用 bcu_system_preview 和 bcu_system_apply，计划有效期为 60 秒，与窗口计划不通用。配置许可不等于用户指令。真实音量、网络、播放状态不用于自动验收。

## 当前边界

- 本轮注册关闭截图。两种截图后端受同一开关约束。不能因截图关闭而使用其他抓屏工具代替。
- 应用可以自行弹窗或改变焦点。事件监听可以中止后续动作，无法撤销已经发生的焦点变更。未提供系统级第二套鼠标和键盘。
- 经典控件滚动使用 [LB_SETTOPINDEX](https://learn.microsoft.com/en-us/windows/win32/controls/lb-settopindex) 和 [EM_LINESCROLL](https://learn.microsoft.com/en-us/windows/win32/controls/em-linescroll)。不把浏览器、专业画布或自绘 UI 假定为这两类控件。
- 私有 Win32 桌面只隔离显示与输入，不提供虚拟机级的进程安全边界。仅启动固定诊断程序，不接受任意命令，不执行用户代码。
