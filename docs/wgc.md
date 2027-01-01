# Windows.Graphics.Capture 单窗口取帧

日常插件允许按需单窗截图。独立 MCP 未启用 `BCU_CAPTURE=1` 时，`bcu_snapshot` 返回 `CAPTURE_DISABLED`。无需为窗口枚举或系统设置开启截图。无法核实窗口保护状态时会返回 `CAPTURE_PROTECTION_UNKNOWN`。窗口内容可能包含私人数据。只在用户允许查看指定窗口时使用，并且不要把截图写入日志。

## 支持范围

- 依赖 Windows 10 1903 或更新版本的 [CreateForWindow](https://learn.microsoft.com/en-us/windows/win32/api/windows.graphics.capture.interop/nf-windows-graphics-capture-interop-igraphicscaptureiteminterop-createforwindow)、[自由线程帧池](https://learn.microsoft.com/en-us/uwp/api/windows.graphics.capture.direct3d11captureframepool.createfreethreaded) 和 Direct3D 11。使用 Windows 自带库和项目已有的 Pillow，无需新增第三方录屏服务。
- 只接受一个可见的顶层窗口句柄及匹配的进程编号。由服务先绑定并核实身份，工作进程在取帧前后重新检查。桌面、任务栏、子窗口、最小化窗口和已知禁止捕获的窗口都会被拒绝。
- 只获得一帧，不录制音频或视频，不激活窗口，不移动鼠标。支持时关闭帧中的鼠标指针。Windows 可能短暂显示系统捕获边框。
- 屏幕外自建 Win32 窗口的取帧和更新已验证。应用停止渲染、完全遮挡、远程会话和不同显卡环境需要分别验证。纯色帧会被保守地拒绝，即使它碰巧是正确内容。

## 请求流程

先通过 `bcu_capabilities` 检查 `snapshot_enabled`。已经获准并启用截图时，可用 `bcu_list_windows` 确定应用，向 `bcu_bind` 传入该窗口的 `hwnd` 和 `pid`。随后向 `bcu_snapshot` 提交以下参数，`binding` 替换为本次绑定返回的临时令牌。

```json
{"binding":"<binding>","backend":"wgc","max_width":960}
```

截取失败时不会自动切换其他方式，也没有整屏抓取后再裁剪的路径。图像使用窗口帧坐标，可能包含标题栏和边框。不要把该图像坐标直接当作客户区控件坐标。

| 返回代码 | 处理方式 |
| --- | --- |
| `TARGET_MISMATCH`、`TARGET_CHANGED` | 检查进程和窗口是否仍匹配，过期的绑定应丢弃。 |
| `CAPTURE_PROTECTED`、`WGC_ACCESS_DENIED` | 停止取帧，保留系统及应用的捕获限制。 |
| `WGC_UNAVAILABLE`、`WGC_INTERFACE_UNAVAILABLE` | 检查操作系统、图形驱动和会话支持。 |
| `WINDOW_MINIMIZED`、`BLANK_FRAME` | 目标没有提供可用内容。不会主动还原或激活窗口。 |
| `WGC_TIMEOUT`、`WORKER_TIMEOUT` | 等待帧超时，或外层工作进程已到硬超时。不会进行桌面截图替代。 |

## 开发与验证

服务在隔离的子进程里调用 `capture_in_worker`，由外层负责硬超时。直接使用 Python 的开发者可调用 `capture_window(hwnd, pid, timeout=5.0)`，它会启动独立的基础 Python 解释器，避免虚拟环境启动器留下孙进程。两个内部函数均返回 RGB 图像，错误通过 `WgcError.code` 传递。授权和绑定由上层 MCP 服务负责，内部函数本身不代表已获用户许可。

读取使用 B8G8R8A8 纹理，限制源画面不超过 16,777,216 像素。复制到 CPU 可读的暂存纹理时逐行去掉显卡填充字节，释放帧、会话、帧池和 COM 引用。服务再根据输出宽度缩小并压缩为 PNG。

默认单元测试不取帧。错误参数、桌面拒绝、色彩、数据长度、空白帧和超时回收均可离线检查。开发时另有显式选择的 `BCU_TEST_WGC=1` 测试，仅创建并截取项目自己的屏幕外样本，不读用户软件。该测试标志与 MCP 的 `BCU_CAPTURE` 开关相互独立。
