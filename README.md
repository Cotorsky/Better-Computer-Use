# Codex 后台自动化工具｜Better Computer Use

Windows 上为 Codex 开发的本地 MCP 服务和配套 Skill。目标是在用户正常工作时操作指定应用，不抢鼠标、不模拟键盘、不依赖虚拟机。当前为 0.2.0.dev1 开发预览版，普通窗口只提供观察功能。

## 先看能做什么

| 任务 | 路径 | 目前的边界 |
| --- | --- | --- |
| 后台看窗口 | 枚举、身份绑定、原生子窗口、PrintWindow 或 WGC、释放 | 截图默认关闭。没有整屏兜底，GPU 画布可能取不到新帧 |
| 后台写控件 | 测试程序中的 WM_SETTEXT 和固定按钮命令 | 仅自测。未开放任意窗口写入、全局拖放或第二套物理光标 |
| AE、Photoshop、浏览器 | 将操作交给 Codex 已连接的 MCP 或浏览器扩展 | 路由返回建议，不会安装或直接驱动外部插件 |
| VS Code | 仓库内扩展通过 Extension API 发布状态 | 自选单次或持续更新。只读摘要，不执行命令 |
| ComfyUI | JSON Pointer 预览改动，校验源摘要并另存 | 限配置目录和可编辑字段，不覆盖原文件，不运行工作流 |
| Blender | 后台进程通过 bpy 读取可信 .blend 库 | 检查场景、移动静态对象并验证副本，实时编辑交给已有集成 |
| Excel | 独立隐藏 COM 实例 | 新建纯值表格，重新打开回读，只发布新文件 |
| 音量、静音 | Core Audio 默认多媒体输出端点或单个音频会话 | 不切设备，音量与静音分开，系统提示音会话只读 |
| 播放、暂停、切歌 | Windows 系统媒体会话 | 需要播放器注册并允许该动作 |
| 亮度 | WMI 或 DDC/CI | 必须先识别到可控显示器 |
| 输入法 | 按窗口请求已安装键盘布局 | 不修改全局偏好，不保证特定输入法内部中英文模式 |
| Wi-Fi | Native Wi-Fi 已保存配置 | 不接收密码，切网可能中断远程会话 |

[能力边界与路线图](docs/architecture.md) · [窗口](docs/desktop.md) · [应用](docs/apps.md) · [系统设置](docs/system.md) · [配套 Skill](skills/better-computer-use/SKILL.md)

[注册与回退](docs/setup.md) · [后台 Blender 实测](docs/real-probe.md) · [WGC](docs/wgc.md) · [兼容性记录](docs/compatibility.json)

## 本地开发

在 Windows 交互式用户会话中使用 Python 3.11+。以下命令在仓库根目录执行，无需激活虚拟环境。Python venv 只隔离依赖，不运行虚拟机。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\python.exe -I scripts\check_install.py
```

最后一条命令只核对安装并输出本机适用的 MCP 配置片段。将它合并到 Codex 用户配置中，避免重复的 bcu 表。源码改动后需重新安装。服务通过标准输入输出通信，不监听网络端口。配套 Skill 可单独复制到 Codex 的 skills 目录。详见 [Codex MCP 配置](https://developers.openai.com/codex/mcp/)。

先调用 bcu_capabilities，再用 bcu_route 查询应用。以下是只检查格式、不触发硬件操作的 bcu_system_preview 参数。

```json
{"action":"volume.set","params":{"percent":25}}
```

默认不会得到可执行令牌。需要允许此项时，只在该 MCP 服务环境中配置 BCU_ALLOW_ACTIONS 为 volume.set。多个动作以英文逗号分隔，不支持通配符。先查询目标，预演后在 60 秒内用 bcu_system_apply 提交一次对应计划。设备可能在预演后发生变化，执行前核对目标，执行后回读。系统写权限仅约束 MCP 入口。

| 环境变量 | 用途 |
| --- | --- |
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

默认测试不操作真实应用。可在空闲桌面单独执行自建离屏窗口测试，期间主动切换前台会使测试中止。

```powershell
.\.venv\Scripts\python.exe -c "from bcu.desktop import self_test; print(self_test())"
```

[本轮验证记录](docs/validation.md) 区分真实只读查询、自建测试窗口、模拟测试和未验证部分。
