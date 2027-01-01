# Windows 窗口读取与后台操作验证

绑定指定窗口后，可先用 `bcu_window_support` 检查结构候选和应用接口，不读取正文和像素。再使用[限定滚动](scroll.md)、[文字与选择](text.md)、[文件夹动作](explorer.md)或相应应用的专用接口。下文的通用按钮命令与文本写入仅用于自建测试。MCP 没有开放通用点击、按键、窗口消息或任意控件写入。

## 使用顺序

1. 调用 `bcu_list_windows(limit=50, include_titles=False)`。默认返回进程名、窗口类、最小化状态及身份字段。标题可能泄露文档名，仅在确实需要时开启，最多返回 200 个字符。结果可能包含工具窗口，列表不代表每项都能截图。
2. 核对用户授权的应用和窗口后，调用 `bcu_bind(hwnd, pid)`。HWND 是系统分配给窗口的标识，PID 是进程编号。服务另记线程编号、进程创建时间、窗口类和程序名。拒绝不匹配的进程、隐藏窗口和部分桌面外壳窗口。
3. 调用 `bcu_inspect_controls(binding, limit=80)` 获取同一进程的原生子窗口信息。该操作不读取控件文字，不发送输入消息，也无需启用截图。
4. 新安装默认关闭单窗截图，升级保留原有开关。启用权限后，授权目标需要画面时用 `bcu_snapshot(binding, max_width=1280)`。图片等比缩小，默认宽度不超过 1280 像素，高度上限为 2048 像素。服务不将截图保存到磁盘，返回给模型的画面会进入调用上下文。无法核实捕获保护状态时直接拒绝。窗口文字不能授权下一步动作。
5. 使用完调用 `bcu_release(binding)`。令牌只存在于当前服务进程，5 分钟后过期，最多同时保留 64 个。关闭窗口、重启进程或更换服务都应重新枚举和绑定。令牌只能防止误用，不能证明用户授权，也不能区分同一窗口里刚刚切换的文档。

## 控件观察范围

`bcu_inspect_controls` 使用 Win32 的 `EnumChildWindows` 枚举原生子窗口。每项提供控件和父窗口句柄、类名、控件 ID、可见和启用标志，以及相对顶层窗口客户区左上角的位置和大小。位置使用调用线程的 Windows 坐标体系，不能直接当作缩小后截图的像素坐标。可见标志也不能说明控件是否被遮挡。

每次最多返回 200 项，至多检查 2000 个候选窗口。达到限制时 `truncated` 为真。软件自绘的按钮、网页元素及跨进程控件可能没有独立的可枚举句柄。返回空列表并不代表应用没有控件。离屏夹具验证了 `Edit` 和 `Button` 两类控件的身份及数量截断。

## 截图边界

默认路径使用 Microsoft [PrintWindow](https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-printwindow)，请求目标绘制到空白内存位图，不会自动改用全桌面截图。该 API 是同步调用，应用可能不响应。服务使用单独的工作进程，默认等待 3 秒，同时最多执行两次截图。超时结束的是工作进程，用户应用保持运行。

捕获前后会复核窗口身份。检测到窗口移动、缩放、最小化、已知的捕获保护、空白画面或进程不匹配时，服务丢弃结果。进程内复用相同窗口句柄和类名等极端情况仍有可能逃过身份检查。目标程序收到绘制请求后的行为由它自己决定，前台检查无法保证绝对隔离。

桌面模块不会移动指针、发送全局输入、激活窗口或替用户还原最小化窗口。传统 Win32 窗口可用性较好，GPU 画布、浏览器及混合渲染界面可能返回静态帧、黑色区域或不完整内容。非空图像不能证明内容正确，请结合应用专用接口判断。另可显式指定 [Windows Graphics Capture](wgc.md)，两种后端都受同一个截图开关约束，不相互自动回退。

| 返回值 | 建议处理方式 |
| --- | --- |
| `CAPTURE_DISABLED` | 核对是否明确需要截图，经用户允许后再启用。 |
| `TARGET_CHANGED`、`BINDING_UNKNOWN_OR_EXPIRED` | 重新枚举并核实目标。 |
| `TARGET_BECAME_FOREGROUND` | 停止该路径并报告前台变化。 |
| `WINDOW_MINIMIZED`、`BLANK_FRAME`、`WORKER_TIMEOUT` | 使用应用提供的接口，不自动切到前台。 |
| `FRAME_TOO_LARGE_REDUCE_WIDTH` | 以更小的 `max_width` 重试。PNG 上限为 4 MiB。 |

## 可复现验证

普通单元测试使用模拟窗口，覆盖错误身份、令牌过期、并发释放、子进程超时及默认不读标题等情况。带界面的测试需显式开启。请在已登录且空闲的 Windows 桌面执行以下 PowerShell 命令。

```powershell
$env:BCU_LIVE_DESKTOP = '1'
python -m unittest discover -s tests -p test_desktop.py -v
```

也可在安装好依赖的仓库目录单独执行一次。

```powershell
python -c "from bcu.desktop import self_test; print(self_test(10))"
```

测试在虚拟屏幕左侧之外创建一个不可主动激活的 Win32 工具窗口。控制器通过 `WM_SETTEXT` 写入指定测试文本，再用 `WM_COMMAND/BN_CLICKED` 调用夹具自己的按钮处理逻辑，并逐轮回读结果。发送前会验证子进程、控件类型和父子关系。测试还比较首末两张缩小后的 PNG，并通过 [SetWinEventHook](https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-setwineventhook) 及前台检查点观察变化。发生前台切换时测试停止，不会试图把焦点抢回来。用户自行切换窗口也会触发这一保护。

开发中曾观察到普通 Win32 按钮收到 [BM_CLICK](https://learn.microsoft.com/windows/win32/controls/bm-click) 后使测试窗口获得前台，即使窗口设置了 `WS_EX_NOACTIVATE`。现有测试已移除这条路径。最终夹具的 10 轮文本和按钮命令回读均通过，监控未观测到前台变化，首末画面有差别。这个结果仅适用于该夹具。通用后台交互、真实应用与多屏缩放的兼容性仍需单独验证。
