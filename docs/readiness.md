# 匿名检查 Windows 系统接口

`bcu_readiness(feature)` 用于解释某项操作在当前电脑上是否具备执行条件。传入 `brightness`、`input`、`wifi`、`media` 中的一项，或传入 `all` 一次查看四项。检查不模拟输入，不修改设置、授权或网络，不试写硬件。

## 如何阅读结果

| 字段 | 含义 |
| --- | --- |
| `ok` | 只表示检查是否完成。即使值为真，设备也可能处于 `blocked` 状态。批量查询有失败时请查看各项结果。 |
| `state` | `available` 表示已有候选目标，`limited` 表示仅部分可用，`blocked` 表示当前缺少必要条件，`unknown` 表示没有足够信息判断。 |
| `counts`、`reasons` | 匿名数量及固定的原因代码，不包含原始错误消息、窗口标题、设备标识、网络名称、应用 ID 或媒体内容。 |
| `candidate_actions` | 读取条件满足的候选操作。即使非空，目标仍可能变化或拒绝写入。 |
| `permitted_candidates` | MCP 层额外给出的候选操作与服务白名单的交集。它不能替代用户对此次操作的授权。 |
| `write_verified`、`authorization_checked` | 均为假。能力检查不验证写入，也不授予或判断本次操作的用户授权。 |

实际修改前仍需用户授权、选择正确目标、核对服务的 `BCU_ALLOW_ACTIONS` 白名单并使用预演和一次性计划。详见[系统接口](system.md)。

## 四类检查

- **显示亮度**。汇总 WMI、DDC/CI 和 VCP 0x10 成功读到的接口数，不返回屏幕型号或亮度值。同一屏幕可能对应不同接口。若返回 `NO_BRIGHTNESS_ENDPOINT`，当前无法通过这些接口定位可控屏幕。驱动、显示拓扑或转接器也可能影响结果。
- **输入布局**。统计不同的已加载键盘布局，检查是否已启用按应用切换。`PER_APP_SWITCHING_DISABLED` 时不尝试改变用户全局偏好。`NO_ALTERNATE_LAYOUT` 表示当前没有可切换到的其他布局。此项不判断特定输入法内部的中英文状态。
- **无线网络**。通过 [WLAN 接口](https://learn.microsoft.com/windows/win32/api/wlanapi/ne-wlanapi-wlan_intf_opcode)查询网卡状态与无线电开关。对 [WlanGetProfileList](https://learn.microsoft.com/windows/win32/api/wlanapi/nf-wlanapi-wlangetprofilelist) 的结果只读数量字段并释放缓冲区，不解码配置名称，不扫描附近网络或获取密码。连接候选需要同一适配器处于稳定状态、无线电已开启且存在已保存配置。数量只统计成功读取的接口，`PROFILE_COUNT_UNKNOWN` 不能解释为没有配置。即使可尝试连接，也无法据此得知网络是否在范围内、凭据是否有效。切换可能中断远程访问，执行阶段仍要求 `allow_disconnect=true`。
- **媒体播放**。只读取系统媒体会话数、当前会话状态和[控制能力](https://learn.microsoft.com/uwp/api/windows.media.control.globalsystemmediatransportcontrolssessionplaybackcontrols)，不查询歌曲、封面或播放器名称。`NO_MEDIA_SESSION` 表示当前没有应用向 Windows 注册媒体会话，不代表电脑没有音频输出。暂停、播放、切歌、切换播放状态分别判断。

## 验证

普通单元测试使用合成状态，包括权限受限、不可控显示器、不同网卡条件不能混用及媒体控件缺失。以下命令显式开启本机只读集成验证。

```powershell
$env:BCU_TEST_READINESS = '1'
python -m unittest discover -s tests -p test_readiness.py -v
```

当前硬件、播放器与网络状态会变化。测试只核查读取接口和结果边界，不要求每个功能都可用。
