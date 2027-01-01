# Codex 后台自动化工具｜Better Computer Use

Windows 上的本地 Codex 插件，当前版本 0.5.0。把 MCP、Skill、后台工作台和应用适配器一起安装。优先使用各软件的专用接口，针对已经打开的窗口选择可验证的后台操作。无需虚拟机，不接管系统键鼠，不主动切换前台。

**[安装与核对插件](docs/plugin.md)** · [日常权限与完整清单](docs/support.md) · [并发和焦点保护](docs/concurrency.md) · [测试范围](docs/validation.md)

对 Codex 说“先检查指定窗口能做什么，不修改内容”，它可以通过 `bcu_window_support` 检查候选控件。说“把这段中文追加到指定文本框末尾，不要提交”，它会优先走应用接口或 `bcu_text_preview`。这里传递的是文字本身，不占用输入法或剪贴板。目标不明确、没有权限或无法证明光标位置时会停下。

[单窗口滚动](docs/scroll.md) · [文件夹操作](docs/explorer.md) · [隔离 VS Code 诊断](docs/isolated.md) · [Qt 原生](docs/thirdparty.md) · [WPF 原生](docs/wpf.md) · [Electron 原生](docs/electron-stock.md)

[中文追加与列表](docs/text.md) · [按钮和 UIA 白名单](docs/control.md) · [Qt 与 Electron](docs/widgets.md) · [工作台](docs/workbench.md) · [系统能力检查](docs/readiness.md)

## 先看能做什么

| 任务 | 路径 | 目前的边界 |
| --- | --- | --- |
| 后台看窗口 | 枚举、身份绑定、原生子窗口、PrintWindow 或 WGC、释放 | 日常授权版开启单窗口截图，裸服务默认关闭。没有整屏兜底，GPU 画布可能取不到新帧 |
| 已开窗口 | 标准 Edit、RichEdit、ListBox、部分 Windows Forms 包装控件、报表列表 | 中文末尾追加、滚动、单选、滚动到指定行。复选框、下拉选择、刷新按钮需要精确规则 |
| Qt、WPF、Electron | 关闭客户端自动聚焦的 UI Automation，另有 Qt 与 Electron 自愿接入组件 | 只使用独立核准的控件。默认空表，不能任意点击或操作自绘画布 |
| 后台工作台 | 独立 VS Code 诊断、Blender 检查 | 两类任务并行，支持查询和取消排队任务 |
| 资源管理器 | 交叉验证每个本地文件夹标签的 Shell 视图 | 状态查询、保留选择的刷新保护、按精确名称选中 |
| AE、Photoshop、Eagle、浏览器 | 将操作交给 Codex 已连接的 MCP 或浏览器扩展 | 路由返回建议，不直接驱动外部插件。PSD/PSB 另支持离线文件头检查 |
| VS Code | 隔离诊断及现有编辑器状态扩展 | JSON、JS、TS 单样本诊断。日常摘要仅手动发布，五分钟失效 |
| ComfyUI | JSON Pointer 预览改动，校验源摘要并另存 | 限配置目录和可编辑字段，不覆盖原文件，不运行工作流 |
| Blender | 后台进程通过 bpy 读取可信 .blend 库 | 检查场景、移动静态对象并验证副本，实时编辑交给已有集成 |
| Excel | 独立隐藏 COM 实例 | 新建纯值表格，重新打开回读，只发布新文件 |
| 音量、静音 | Core Audio 默认多媒体输出端点或单个音频会话 | 不切设备，音量与静音分开，系统提示音会话只读 |
| 播放、暂停、切歌 | Windows 系统媒体会话 | 需要播放器注册并允许该动作 |
| 亮度 | WMI 或 DDC/CI | 日常仅查询，修改关闭 |
| 输入法 | 按窗口请求已安装键盘布局 | 权限开启。系统保持全局布局时拒绝逐窗口切换。直接写中文无需切换 |
| Wi-Fi | Native Wi-Fi 已保存配置 | 日常仅查询，切网关闭 |

[能力边界与路线图](docs/architecture.md) · [窗口](docs/desktop.md) · [应用](docs/apps.md) · [系统设置](docs/system.md) · [配套 Skill](skills/better-computer-use/SKILL.md)

[注册与回退](docs/setup.md) · [后台 Blender 实测](docs/real-probe.md) · [WGC](docs/wgc.md) · [兼容性记录](docs/compatibility.json)

## 本地开发

在 Windows 交互式用户会话中使用 Python 3.11+。以下命令在仓库根目录执行，无需激活虚拟环境。Python venv 只隔离依赖，不运行虚拟机。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\python.exe -I scripts\check_install.py
```

最后一条命令只核对开发环境并输出独立 MCP 的示例。使用插件的账户无需再添加同名服务或复制 Skill。安装后运行的是本地缓存中的版本，修改源码不会即时影响日常实例。服务器通过标准输入输出通信，不监听网络端口。详见[本地插件说明](docs/plugin.md)。

先调用 bcu_capabilities，再用 bcu_route 查询应用。以下是只检查格式、不触发硬件操作的 bcu_system_preview 参数。

```json
{"action":"volume.set","params":{"percent":25}}
```

默认不会得到可执行令牌。需要允许此项时，只在该 MCP 服务环境中配置 BCU_ALLOW_ACTIONS 为 volume.set。多个动作以英文逗号分隔，不支持通配符。先查询目标，预演后在 60 秒内用 bcu_system_apply 提交一次对应计划。设备可能在预演后发生变化，执行前核对目标，执行后回读。系统写权限仅约束 MCP 入口。

| 环境变量 | 用途 |
| --- | --- |
| BCU_WINDOW_ACTIONS | 独立窗口动作白名单，见操作清单 |
| BCU_VSCODE_EXE | 独立诊断使用的微软 Code.exe 绝对路径 |
| BCU_CONTROL_RULES | 本地原生刷新、复选框和下拉菜单的精确匹配规则文件 |
| BCU_WIDGET_RULES | 应用侧主动接入的 Qt / Electron 控件规则文件 |
| BCU_QT_RULES、BCU_WPF_RULES、BCU_ELECTRON_RULES | 各框架独立的原生 UIA 规则，初始为空 |
| BCU_EDITOR_EXE | 可选的已验证编辑器路径，日常未指定 |
| BCU_PSD_ROOT | 允许检查 PSD/PSB 文件头的目录 |
| BCU_CAPTURE | 设为 1 允许单窗口截图，截图会进入调用方上下文 |
| BCU_ALLOW_ACTIONS | 精确列出允许的系统写操作，默认空 |
| BCU_EXCEL_ROOT | 仅用于导出新 .xlsx 的本地目录 |
| BCU_COMFY_ROOT | 允许处理 ComfyUI 文件并另存副本的本地目录 |
| BCU_VSCODE_SNAPSHOT | 配套扩展发布的 JSON 文件 |
| BCU_BLENDER_EXE | 可信 blender.exe 绝对路径，建议 Blender 5.2 |
| BCU_BLENDER_ROOT | 可信工程目录，只接受该目录直接子文件的文件名 |

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
node --test extensions/vscode/status.test.js
```

默认测试不操作日常应用。可在授权后单独执行自建离屏窗口测试。旧测试可能因任何前台变化而中止，当前动作的保护条件见[并发说明](docs/concurrency.md)。

```powershell
.\.venv\Scripts\python.exe -c "from bcu.desktop import self_test; print(self_test())"
```

[本轮验证记录](docs/validation.md) 区分真实只读查询、自建测试窗口、模拟测试和未验证部分。
