# Windows 系统接口

BCU 通过本机的 Core Audio、媒体会话、显示器、输入布局和 WLAN 接口操作系统。系统适配器没有鼠标、快捷键、剪贴板、切换前台或接管窗口的备用路径。不支持时应保留现状，并报告具体限制。

## 先读，再决定是否修改

1. 用 `bcu_system_read("capabilities")` 查看接口和参数。该命令只返回软件支持的动作清单。
2. 调用对应的读取动作，确认当前设备、应用和可用目标。
3. 用 `bcu_system_preview` 验证参数。预演不会触发系统调用，也不保证硬件支持。默认不开放写入。
4. 只有配置了 `BCU_ALLOW_ACTIONS` 的动作才会生成一次性计划。例如值 `volume.set,volume.mute` 只允许这两项。确认用户意图、当前目标及影响后再调用 `bcu_system_apply(plan)`。计划在同一服务进程内有效 60 秒，只能使用一次。计划标识用于防止重复执行，用户授权仍由调用方负责。

给 Codex 的示例请求

> 用 Better Computer Use 查询音量、静音状态和可控显示器，预演将默认媒体输出音量调到 25%，不要执行写入。

相应的工具参数

```jsonl
{"action":"volume.get","params":{}}
{"action":"brightness.list","params":{}}
{"action":"volume.set","params":{"percent":25}}
```

前两行分别用于读取，第三行用于预演。这三行是独立的 JSON 对象。

## 动作与限制

| 读取 | 修改 | 参数与行为 |
| --- | --- | --- |
| `volume.get` | `volume.set`、`volume.mute` | `percent` 为 0 至 100 的整数，`muted` 为布尔值。操作执行时的默认多媒体播放端点。调节音量不调用解除静音，不更改默认设备。读回实际音量和静音状态。 |
| `media.status` | `media.play`、`media.pause`、`media.toggle`、`media.next`、`media.previous` | 可指定精确的 `app` 来源 ID。省略时使用执行当下的系统媒体会话。播放器须开放对应控件。同一 ID 有多个会话时拒绝按 ID 猜测。 |
| `brightness.list` | `brightness.set` | 传入返回的 `monitor` 和整数 `percent`。内屏使用 WMI，若提供 `levels` 只能设置支持的档位。外屏使用 DDC/CI，单个逻辑屏对应多个物理屏时跳过。接线、显卡或显示拓扑变化后重新枚举。 |
| `input.list` | `input.set` | 传入整数 `hwnd`、`pid` 和八位十六进制 `layout`。只在 Windows 已开启按应用切换的情况下向指定窗口请求已加载的键盘布局。该变化可能影响同一线程中的其他窗口。 |
| `wifi.list` | `wifi.connect` | 只可使用同一适配器上已有且名称精确匹配的基础结构网络配置。传入 `interface`、`profile` 和 `allow_disconnect: true`。不会扫描附近网络、创建配置、提取密钥或主动断开连接。切换网络本身仍可能导致远程访问中断。 |

### 调用前需了解的边界

- 读操作也可能包含敏感信息，例如已保存的网络名和媒体应用 ID。只有任务需要时才调用，避免写入共享日志。媒体接口不读取曲目、封面或歌词。
- 音量与当前媒体会话可能在预演和执行之间变化。切换耳机或媒体来源后应重新读取。避免用播放操作测试音响。
- `per_app=false` 时，`input.set` 返回 `global_layout_mode`，不改用户系统偏好。键盘布局和输入法内部的中英文、半角、候选状态是不同的概念。应用可以拒绝布局请求。
- Wi-Fi 连接通过 WLAN 通知判断指定网卡和配置的连接结果，成功不保证互联网可用。远程使用时应先确认其他访问路径可用。不要把网络密码交给工具。
- 空的 `monitors` 表明没有获得可控的亮度端点。检查 `unavailable`、`display_diagnostics` 及硬件、DDC/CI 开关、转接器和会话权限。外屏先调用 GetMonitorBrightness，失败后只读取 [VCP 0x10 亮度](https://learn.microsoft.com/en-us/windows/win32/api/lowlevelmonitorconfigurationapi/nf-lowlevelmonitorconfigurationapi-getvcpfeatureandvcpfeaturereply)。同一逻辑屏必须只对应一个物理屏，且能读取有效范围。VCP 还必须报告可设置参数类型。工具只使用已选协议进行设置和回读，不会用伽马变化模拟亮度。显示器厂商对控制协议的支持有差异，应先核实目标型号。
- `ok=true` 同时需要结合 `mode` 和 `verified` 解读。媒体上一首和下一首只能确认播放器接受了请求，返回 `accepted=true`、`verified=false`。超时或回读不匹配时，应重新检查状态，不能直接重放切歌、切换静音、连接网络等操作。

## 开发与测试

`bcu.system.system_action(action, params, apply=False)` 是内部 Python 入口。MCP 的写入白名单和计划由上层服务管理。后台工作进程隔离可能阻塞的系统 API，使用 Python 标准库和 Windows 自带的 Windows PowerShell 5.1。请求参数走标准输入 JSON，媒体应用 ID 和设备名不会拼成脚本。

```powershell
python -m unittest discover -s tests -p test_system.py -v
```

单元测试只用预演和模拟接口，不能代替目标电脑上的真实硬件检查。验证时分别调用各项只读动作。缺少播放器、无线网卡或可控显示器均可能导致空列表。沙箱对媒体会话、WMI 和 WLAN 的访问限制也可能和登录用户会话不同。

相关文档包括 [Windows Core Audio](https://learn.microsoft.com/en-us/windows/win32/api/endpointvolume/nn-endpointvolume-iaudioendpointvolume)、[系统媒体会话](https://learn.microsoft.com/en-us/uwp/api/windows.media.control.globalsystemmediatransportcontrolssession)、[显示器亮度接口](https://learn.microsoft.com/en-us/windows/win32/api/highlevelmonitorconfigurationapi/nf-highlevelmonitorconfigurationapi-setmonitorbrightness)、[输入语言请求](https://learn.microsoft.com/en-us/windows/win32/winmsg/wm-inputlangchangerequest) 和 [WLAN 连接接口](https://learn.microsoft.com/en-us/windows/win32/api/wlanapi/nf-wlanapi-wlanconnect)。
