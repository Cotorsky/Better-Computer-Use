# 已开应用的只读区域检查

`bcu_panel_map(binding, limit=160)` 用来判断已绑定窗口里有没有可进一步核实的列表、滚动区域、编辑框、选择项或工具栏。它只报告窗口状态、公开产品代号、匿名区域类型和模式计数，不返回控件内容、标题、用户名称、网页地址、坐标、文件路径、窗口句柄、控件定位符或程序摘要。它不会生成操作计划，也不需要截图权限。

## 使用顺序

1. 先调用 `bcu_capabilities`。用 `bcu_list_windows(include_titles=false)` 找到用户指定的唯一窗口，再用 `bcu_bind` 和 `bcu_route` 核对身份和任务。
2. 对已支持的独立第三方软件，调用 `bcu_panel_map`。参数 `limit` 仅接受 1 到 160 的整数。检查完后使用 `bcu_release` 释放绑定。
3. 先看 `window_state`、`inspected` 和 `partial`，再看 `panels` 内的匿名模式。只有另获具体操作许可时，才可在独立的控件适配器中继续核实目标。
4. 对明确授权的滚动，参阅[已核准的单步滚动](viewport.md)。该接口需要另行审核程序身份、窗口、控件及动作，执行前仍须复核一次性计划。不能由区域序号、模式计数或程序名称推算要操作的目标。

## 支持哪些窗口

应用识别依据公开目录中精确的可执行文件名。当前覆盖 QQ、微信、网易云音乐、腾讯视频、哔哩哔哩、百度网盘、夸克网盘、Clash Verge、小米互联、PikPak、Qoder、Discord、LM Studio、Teams、腾讯会议、SVP、PotPlayer、Spotify、qBittorrent、OBS 与 PureRef。此名单覆盖只读检查，不代表某个具体版本已通过写入验证。Codex、ChatGPT、桌面浏览器、Eagle 和未知程序不进入这条路径。

| 检查结果 | 含义 |
| --- | --- |
| `background` | 身份保持一致、处于后台的可见主窗口。此时才会读取结构 |
| `foreground`、`same_app_foreground` | 目标窗口、同一程序的其他窗口或关联弹窗正在前台，停止结构查询 |
| `minimized` | 目标最小化。不会还原或唤起 |
| `helper`、`small_surface`、`owned_popup` | 已知辅助类、工具窗、不可激活的部件、过小的表面或由另一窗口拥有的弹窗。不能据此断言主窗口存在 |
| `hidden`、`disabled`、`cloaked` | 窗口不适合交互，包括在当前显示环境中被隐藏的表面 |
| `no_foreground`、`unknown_owner`、`display_unknown` | 不能核实前台归属或显示条件，停止 |
| `SENSITIVE_WINDOW`、`FOCUSED_ELEMENT` | 检查过程中发现敏感控件或实际聚焦控件，丢弃局部结果 |
| `FOREGROUND_CHANGED`、`WINDOW_STATE_CHANGED` | 检查期间发生前台、窗口或身份变化，丢弃局部结果 |

区域遍历前先独立检查 UIA 暴露的密码标记，避免因节点数量上限漏掉后面的密码框。查询失败或超时会丢弃本次结果。这个检查只能识别应用实际暴露的属性，不保证识别所有自绘的敏感内容。

只对相同进程且可见、可用的节点统计模式。每个模式归入最近的结构容器。嵌套列表里的选择项不会重复记入外层文档。每项可以提供多个模式，所以各模式数量之和可能超过节点数。只有 `Edit` 且提供值模式才计入 `edit`。不读取它的值。不会根据这些数量猜测哪一项是聊天框、联系人、播放列表或文件名。

`partial=true` 表示存在截断、不可达节点或跨进程子树。不会跨进程递归。对 Chromium 应用，原生辅助功能提供者可能在首次查询时才构建树，检查会先进行独立的只读视口核验。没有标准 Chromium 或受支持 WPF 顶层窗口的自绘界面仍可报告匿名结构，滚动适配器会保持关闭。

## 识别滚动区域

| `viewport.reason` | 解读 |
| --- | --- |
| `NO_SCROLL_HINT` | 当前可观察范围内未发现滚动模式，不能据此推断整款软件不支持 |
| `UNSUPPORTED_VIEWPORT_ROOT` | 可以发现某些模式，但当前渲染宿主不满足专用适配器的身份条件 |
| `NO_VERIFIED_VIEWPORT` | 无法复核唯一的可滚动区域，或区域不可用 |
| `INCOMPLETE_OR_UNSAFE_VIEWPORT_MAP`、`INCONSISTENT_PANEL_MAP` | 原生返回不完整，或独立结构遍历未能印证滚动线索 |
| `VIEWPORT_RULE_REQUIRED` | 有技术候选，当前没有精确匹配的本地规则 |
| `VIEWPORT_ACTION_DISABLED` | 已有匹配规则，但独立动作开关仍然关闭 |
| `PREVIEW_REQUIRED` | 当前已有匹配规则和动作权限，还需明确用户指令、指定目标、预演、提交和回读 |

这些判据分别核实程序路径和摘要、窗口类、框架、角色与结构摘要。规则匹配仅产生计数，原始数据和规则名不进入区域报告。此处没有独立的写权限。窗口处于前台、最小化或辅助状态时，返回 `inspected=false`，不会对它调用 UI Automation。

## 开发样本

```powershell
$env:BCU_TEST_PANELS = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_panels.py -v
```

测试包含多个模拟窗口状态、规则变化、跨进程节点与焦点变化。程序用固定的私有桌面传输核对独立非输入桌面的 WPF 和 Electron 41 结构及视口提供者，不发送滚动、点击、文字或键盘命令。独立的禁止激活离屏样本另行核对实际标准输入输出通道。WPF 密码窗与只允许列出一个节点但含有密码框的原生样本都会被拒绝。Electron 的普通文档与内部滚动区可能同时提供滚动模式，严格检查只认可其中适用的子区域。样本结果不推断商业软件具体版本已兼容。
