# 1.1.0 应用、窗口与系统操作清单

这份清单列出代码里已有的路径和验证范围。它不包含任何人的应用清单。调用 `bcu_capabilities` 查看当前服务的开关，调用 `bcu_app_inventory` 只读匹配程序，调用 `bcu_window_diagnose` 判断一个已绑定窗口实际暴露了哪些模式。

**如何理解状态**

| 信号 | 表示什么 | 还缺什么 |
| --- | --- | --- |
| 目录匹配 | 程序名、安装记录、应用包或快捷方式与目录匹配 | 入口可能残留，必须核对实际进程与窗口 |
| 进程在运行 | 发现对应进程或窗口 | 托盘助手、启动器或最小化窗口未必可操作 |
| 控件候选 | 原生类名、样式或 UI Automation 模式可识别 | 还要核实身份、语义、实际焦点及应用规则 |
| 动作已启用 | 服务允许该类型参与授权检查 | 目标规则、用户本次明确指令和成功预演缺一不可 |
| 样本通过 | 给定版本、控件和操作取得结果回读 | 不能推断任意软件、文档和设备都兼容 |

目录提供 47 组程序匹配。`bcu_route("all")` 另含 Win32、Qt、WPF、Electron 四种通用路线。它们用于选择接口。可以在未安装某款程序的电脑上查询路由，不会自动下载、安装或启动程序。

## 已打开的第三方应用

对[支持区域检查的 21 款应用](panels.md)，可用 `bcu_panel_map` 查看可见主窗口中的匿名结构。先看 `inspected` 和 `partial`。即使发现了滚动模式或编辑框，仍需独立核对具体控件和权限。识别不会产生可执行的计划。

| 代表应用或技术 | 优先路径 | 可用范围 |
| --- | --- | --- |
| QQ、ChatGPT、Discord、Claude、LM Studio、Qoder | 打包 Chromium 结构诊断，必要时检查独立视口 | 可以只读识别控件。实际窗口需逐一核实。没有通用聊天输入或发送能力 |
| Codex 自身 | [商店版主输入框](codex-input.md) | 支持前台空闲或保持后台的纯文本草稿和独立提交预演。通用写入仍关闭。忙碌时拒绝提交，不排队或中断 |
| 微信、百度网盘、夸克网盘、Steam、PikPak | 自绘容器、原生子控件或 UIA 结构 | 找到标准控件后再核对规则。不能把渲染面板、托盘窗口或辅助进程当作可点击控件 |
| OBS、PureRef、qBittorrent、腾讯会议、SVP | 实际窗口类和控件模式优先 | Qt 6 Widgets 可能支持相应动作。应用功能、版本以及内部自绘区需要单独核实 |
| Clash Verge、小米互联、Teams | WebView 主机检查 | 仅核查元数据。不会将内嵌浏览器当作已连接的浏览器标签页 |
| 网易云音乐、PotPlayer、腾讯视频、哔哩哔哩、Spotify | `bcu_app_sessions` 检查音量，[指定播放器控制](media.md)核对媒体会话 | 精确匹配一个来源和会话对象。检查可用动作。来源缺失或多重匹配时拒绝 |
| Everything | [Query2 只读文件名搜索](everything.md) | 显式配置并核实已运行的受信程序。默认只返回数量。验证使用独立模拟服务，真实索引未用于测试 |
| 文件资源管理器 | [已有 Shell 视图](explorer.md) | 核对本地文件夹和标签，读项目及选中数量、刷新、按叶子文件名选中。不切换标签、不替换选择，有选中项时不刷新 |
| Windows 记事本、传统编辑器 | [普通文本](text.md) 与 [RichEdit 范围](richtext.md) | 依据真实子控件决定。现代记事本、富文本网页与 Word 各有自己的文档模型 |
| Word、OneNote、其他专业编辑器 | 文档专用 API 或用户指定的文件副本 | 本插件不会通过活动 Office 对象接管当前文档，也不会把 RichEdit 样本结果套用到 Word |
| Notepad++ | [可选 Scintilla 编辑区](editor.md) | 仅在明确配置且已安装时使用。不会替用户安装，也不等同于系统记事本 |
| 其他没有专用适配器的软件 | `bcu_window_support`、`bcu_window_diagnose` | 根据一个绑定窗口的控件和状态判断。未知、受保护、跨进程、已销毁或身份不明确时拒绝 |

## 已有应用接口与文件工作

| 应用 | 能力 | 验证时的边界 |
| --- | --- | --- |
| Edge、Chrome | 使用宿主现有浏览器扩展，按标签页和网页元素定位 | 必须有真实连接。不会启动调试端口或将网页当作桌面 Electron 应用 |
| After Effects、Photoshop、Eagle | 使用已有 MCP 核实工程、合成、文档、图层或素材 ID | 需要独立连接器。离线 PSD/PSB 检查只解析文件头及受限统计 |
| Microsoft VS Code | [手动发布摘要](../extensions/vscode/README.md)，[独立诊断](isolated.md) JSON、JavaScript、TypeScript | 摘要五分钟失效，不包含文档路径、正文和诊断消息。诊断仅处理显式给出的样本 |
| Blender | [bpy 后台读取、移动静态对象、另存](real-probe.md) | 在临时工程副本验证。实时编辑需要另有宿主接口 |
| ComfyUI | [配置和工作流 JSON](apps.md) 预览已有字段、修改节点参数与位置、另存新文件 | 不自动加载文件或启动工作流 |
| Excel | 用独立隐藏实例导出纯值 .xlsx，重新打开并比对 | 不接受公式，不修改已打开的用户工作簿 |
| 后台工作台 | [独立任务队列](workbench.md)支持 VS Code 诊断、Blender 检查 | 只能取消未开始的任务，不提供任意脚本或命令执行入口 |

## 控件动作速查

一般窗口操作通过 `bcu_window_preview` 生成计划，文字用 `bcu_text_preview`，Codex 仅接受专用预演。动作中的 `index` 从 0 开始。`child_hwnd` 是重新核实的子控件句柄。`rule` 是本机审核过的具体规则名。

| 路径 | 动作与主要参数 | 限制 |
| --- | --- | --- |
| [Codex 草稿](codex-input.md) | `bcu_codex_status`、`bcu_codex_draft_preview`，对应 `codex.fill/append/edit/delete` | 绑定唯一已开对话。填入限空框。编辑和删除要求已知短语唯一匹配 |
| [Codex 独立提交](codex-input.md) | `bcu_codex_submit_preview`，对应 `codex.submit` | 仅在明确指定发送、对话和全文后预演。忙碌、有焦点、正文变化或附带上下文时停止。提交仅用隔离样本验收 |
| [标准 Win32、部分 Windows Forms](text.md) | `text.append`、`list.select`，传 child_hwnd 和 text 或 index | 末尾空选区、单选列表、真实底层类。拒绝密码、只读和转换输入 |
| [标准滚动](scroll.md) | `scroll.up/down` 传 child_hwnd 与 lines，`report.reveal` 传 child_hwnd 与 index | 每次 1–10 行，标准报表以选中项不变为条件 |
| [受限原生控件](control.md) | `control.check/select/invoke` | 两态复选框、非编辑式下拉、可验证刷新结果的按钮。需要精确规则 |
| [自绘原生控件](ownerdraw.md) | `owner.scroll/select/reveal/expand/collapse` | 固定行高的自绘列表、原生报表或已加载的树分支。树按索引路径核对，不执行首次展开 |
| [富文本](richtext.md) | `bcu_rich_status`、`bcu_rich_find`、`rich.append`、`rich.select` | 仅指定的 RichEdit20W 和 RICHEDIT50W。可按已知短语唯一定位，核对原格式和 UTF-16 选区 |
| [独立视口](viewport.md) | `viewport.scroll`，传 rule 与 lines=±1 | 仅审核过的唯一视口。检查程序摘要、原生焦点、控件状态及滚动百分比。浏览器不走此路径 |
| [Qt 6](thirdparty.md)、[WPF](wpf.md) | `qt.*` 与 `wpf.*` 各提供 append、check、select、scroll | 各用独立规则。WPF 每次一行，Qt 滚动单位由控件定义 |
| [打包 Electron](chromium.md) | `chromium.append/scroll/expand/select` | 仅核实的本地资源和严格规则。普通可聚焦控件不能借此写入。单选只认可审计样本指纹 |
| [固定 Electron 运行时](electron-stock.md) | `electron.append/scroll` | 限已验证的 Electron 41.0.0 和指定本地页面 |
| [应用主动接入](widgets.md) | `widget.append/check/invoke/select/scroll` | 仅对已登记的接收器和组件有效 |
| [编辑区](editor.md) | `editor.append/select/scroll` | 可信程序与单个可验证编辑区 |
| [文件夹](explorer.md) | `explorer.refresh/select` | 明确 tab_id 和文件名，刷新时没有预先选中项 |

## Windows 系统设置

以下是代码能力。新安装的系统写入开关均关闭，实际支持情况另看 `bcu_readiness`，实际权限由 `bcu_capabilities` 给出。

| 功能 | 只读查询 | 可按需授权的写入 |
| --- | --- | --- |
| 默认多媒体输出 | `volume.get` | `volume.set`、`volume.mute` |
| 应用音量 | `audio.sessions`、`bcu_app_sessions` | `audio.set`、`audio.mute`，需要唯一会话 |
| 媒体 | `media.status`、`bcu_media_status` | `media.play/pause/toggle/next/previous`。要求指定播放器时只用 `bcu_media_preview`，需要播放器提供对应操作 |
| 键盘布局 | `input.list` | `input.set` 仅适用于按应用模式。全局模式拒绝逐窗口切换，直接输入中文无需切换 |
| 亮度 | `brightness.list` | `brightness.set` 需 WMI 或 DDC/CI 支持 |
| 无线网络 | `wifi.list` | `wifi.connect` 只使用已保存配置，切网可能中断远程连接 |
| 单窗口截图 | `bcu_snapshot` | 由独立权限控制。仅绑定窗口，支持 PrintWindow 和 Windows.Graphics.Capture，不做桌面裁剪兜底 |

## 什么时候停下

预演不会代替用户授权。窗口计划 30 秒有效，系统计划 60 秒有效，每个计划只能使用一次。已知其他应用的正常活动可与部分 Win32 操作共存，其他后端可能更严格。目标获得焦点、前台归属不清、目标或内容变化、匹配不唯一、其他进程占用目标、结果无法确认时停止。发生 `outcome_unknown` 后先读取实际状态，禁止自动重放。详见[并发保护](concurrency.md)。
