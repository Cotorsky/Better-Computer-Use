<p align="center">
  <img src="plugin/assets/mark.svg" width="88" height="88" alt="Better Computer Use">
</p>

<h1 align="center">Better Computer Use</h1>

<p align="center">
  <strong>让 Codex 在 Windows 后台操作指定应用，你继续使用前台窗口。</strong><br>
  Background controls for Codex on Windows, without taking over your keyboard or pointer.
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="docs/support.md">兼容性清单</a> ·
  <a href="docs/validation.md">验证记录</a> ·
  <a href="docs/plugin.md">升级与回退</a> ·
  <a href="README.en.md">English</a>
</p>

---

在前台编辑视频，让 Codex 在另一个窗口中滚动报表、向指定文本框追加中文，或检查 Blender 工程副本。BCU 优先调用应用自带的接口。需要操作桌面控件时，它会绑定窗口、检查支持的动作、预演并回读结果。没有可验证的路径时，保留现场并说明原因。

**1.0.0** 将一个 Codex Skill、一个本地 MCP 服务和后台工作台打包成插件。无需虚拟机。新安装默认关闭截图、系统修改和窗口写入。已有安装升级时保留原权限。

## 快速开始

在 Windows 交互式桌面上使用 Python 3.11+、Git 和支持 `codex plugin` 的 Codex CLI。开发验证使用 Windows 11 x64 与 Python 3.13。先检查 `codex plugin --help` 是否可用。

```powershell
git clone https://github.com/Cotorsky/Better-Computer-Use.git
Set-Location Better-Computer-Use
python -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install .
& $py scripts\install_plugin.py
```

最后一步只显示安装或升级预览。确认权限后执行安装，再通过一个独立的 Codex 进程核对插件发现结果。

```powershell
& $py scripts\install_plugin.py --apply
& $py scripts\check_plugin.py
& $py -I scripts\check_policy.py
```

看到 `better-computer-use@bcu-local`、一个插件 Skill 和 `bcu` 服务后，就可以在已加载插件的 Codex 对话里试用。旧对话可能保留原工具清单。不要再手动添加同名服务。日常运行使用本地插件缓存和基础 Python，保留基础解释器。

> 第一次使用可以这样说
>
> “用 Better Computer Use 只读检查正在运行的应用。选定我指定的后台窗口，告诉我哪些控件可以滚动或输入中文。不要截图，不要写入。”

## 按任务选择接口

| 你希望完成的事 | BCU 选择的路径 | 使用前要知道 |
| --- | --- | --- |
| 继续操作已打开的窗口 | [只读诊断](docs/support.md) → 窗口绑定 → 结构核对 | 不读取标题也能起步。运行进程、托盘助手、可操作窗口分开统计 |
| 追加中文、选择一段已有文字 | [标准控件](docs/text.md) 或 [RichEdit 文本对象模型](docs/richtext.md) | 直接传 Unicode。富文本支持已知短语定位、范围选择和保留原格式的末尾追加 |
| 滚动列表、定位报表、展开树节点 | [原生滚动](docs/scroll.md)、[自绘控件](docs/ownerdraw.md)、[可滚动区域](docs/viewport.md) | 需核实底层结构。任意像素画布没有通用操作保证 |
| 操作打包的 Electron 软件 | [应用身份及控件核验](docs/chromium.md) | 经核准的静态页面可直填、滚动、展开。单选仅验证特定样本，普通可聚焦列表保持拒绝 |
| 操作 Qt、WPF 软件 | [Qt 6](docs/thirdparty.md)、[WPF](docs/wpf.md) 受限无障碍接口 | 客户端关闭自动聚焦，逐控件授权。应用仍可自行弹窗 |
| 处理网页、创作工程与素材 | Edge、Chrome 已有扩展，After Effects、Photoshop、Eagle 已有 MCP | 插件提供路由。外部连接器需要单独配置，不会自动启动另一份软件 |
| 检查代码、处理工程文件 | [VS Code、Blender、ComfyUI、Excel、PSD](docs/apps.md) | 手动摘要、隔离诊断或新文件副本。已保存的文件不包含尚未保存的编辑 |
| 操作资源管理器或搜索文件名 | [已有文件夹视图](docs/explorer.md)、[Everything](docs/everything.md) | 按标签定位，保留已有选择。Everything 单独配置，默认只回传数量 |
| 单独调整播放器音量、切歌 | [Windows Core Audio 与系统媒体会话](docs/system.md) | 先匹配应用和唯一会话。找不到指定播放器时不切换到其他播放器 |

[完整清单](docs/support.md)区分**能识别、可预演、已在样本上验证**三种信息。应用名称匹配不会自动授权点击或输入。

## 从只读开始

想先体验滚动，可以在仓库根目录预览这份最小配置。它只设置窗口动作清单为上下滚动，不会额外打开截图或系统修改。已有配置使用此文件会替换原来的窗口动作列表。

```powershell
& $py scripts\install_plugin.py --policy examples\scroll-only.json
& $py scripts\install_plugin.py --policy examples\scroll-only.json --apply
```

再说“把指定后台列表向下滚动 3 行，保留原来的选择，执行前先预演”。标准可滚动控件需要通过窗口身份、样式、滚动范围和当前状态检查。高风险或依赖特定应用语义的动作还需要一份独立规则。

**希望先离线了解效果？** 用 `& $py scripts\trial_upgrade.py --sample` 在临时 Codex 配置里演练安装、故障回退、中文追加和单窗口截图。只操作脚本创建的离屏样本。详见[测试说明](docs/validation.md)。

## 为什么它能在后台工作

```mermaid
flowchart LR
    A["明确应用和目标"] --> B{"有专用接口吗"}
    B -->|有| C["应用 API 或现有连接器"]
    B -->|无| D["绑定窗口并检查控件"]
    D --> E{"身份、权限和状态匹配"}
    E -->|是| F["短期计划与单次执行"]
    E -->|否| G["停下并报告原因"]
    C --> H["核对应用结果"]
    F --> H
```

- **保留输入设备。** 不发送系统级键鼠事件，不改剪贴板，不主动切换前台。中文输入无需调用输入法。程序自己的焦点行为仍需逐项验证。
- **保留用户的选择。** 窗口计划有效 30 秒，系统计划有效 60 秒。提交前重新检查目标和相关状态。多个服务同时操作同一进程时，重叠请求会被拒绝。
- **检查真实结果。** 同时观察前台、线程焦点和可用的控件焦点。结果不确定时停止，不重放、自动撤销或强行抢回焦点。
- **控制读取范围。** 截图需单独开启并绑定一个窗口，图片会进入调用方上下文。程序不能提供可靠画面时没有桌面截图兜底。没有定时监视或网络监听服务。

## 验证与边界

| 开发样本 | 观察结果 |
| --- | --- |
| 同一离屏窗口连续操作 | 144 次中文、选择和滚动完成，5,306 次采样没有观察到目标激活或焦点变化。该轮没有实际外部前台切换 |
| 两个独立 MCP 服务竞争同一文本框 | 12 轮各写入一次，0 次重复，24 次重放被拒绝 |
| RichEdit20W 与 RICHEDIT50W | 追加、选中、再次追加后，独立检查原文、字重、颜色、斜体和下划线 |
| 打包 Electron 正反对照 | 部分控件能保持焦点，另一些控件虽未激活窗口，却改变了内部焦点。后者不开放通用写入 |

这些结果只覆盖对应样本。游戏、受保护窗口、提权程序、GPU 画布、任意坐标点击和依赖前台输入的功能仍有边界。私有桌面用于隔离开发样本的显示与输入，不能作为运行不可信代码的安全沙箱。

## 进一步阅读

[安装与权限](docs/plugin.md) · [并发和焦点保护](docs/concurrency.md) · [后台工作台](docs/workbench.md) · [开发与测试](CONTRIBUTING.md) · [安全说明](SECURITY.md) · [版本记录](CHANGELOG.md)
