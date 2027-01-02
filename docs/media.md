# 按播放器核对和控制媒体会话

想暂停指定播放器时，先通过 `bcu_media_status(app)` 查询这个播放器的会话，确认它提供暂停动作。不要在未匹配时改用系统当前播放器、模拟媒体键或更改音量。

本接口使用 Windows [系统媒体传输控制会话](https://learn.microsoft.com/en-us/uwp/api/windows.media.control.globalsystemmediatransportcontrolssession)。它只查看会话来源、播放状态和控制能力，不获取歌曲标题、封面、歌词、时间轴、文档或窗口文字，也不启动播放器。音量仍用 `bcu_app_sessions` 对应的独立音频会话处理。播放器可能能发出声音，却没有注册系统媒体控制会话。

## 调用流程

1. `bcu_media_status(app="网易云音乐")` 只读。检查 `available`、`state`、`available_actions` 和 `permitted_actions`。第一份清单来自播放器实际状态与[控制标志](https://learn.microsoft.com/en-us/uwp/api/windows.media.control.globalsystemmediatransportcontrolssessionplaybackcontrols)，第二份再与本机 `BCU_ALLOW_ACTIONS` 求交集。查询不会授予权限。
2. 对已经明确授权的操作发起 `bcu_media_preview(app="网易云音乐", action="media.pause")`。成功时带回精确程序名、身份类型和预演状态。只有权限、会话和动作都满足才会产生以 `player.` 开头的计划。预演阶段不发送播放命令。
3. 核对目标、动作和预演状态后，在同一个服务 60 秒内用 `bcu_system_apply(plan)` 提交一次。提交前重新核对进程、同一媒体会话对象、播放状态和所有五个控制标志。快照变化、权限撤销、目标忙、计划过期或同名会话不唯一均会停止。每次提交都消耗计划，失败也不能重放。
4. 检查 `accepted`、`verified` 和 `outcome_unknown`。遇到结果不确定时请用户确认或重新只读检查，不再次发送同一动作。播放器自行响应时仍可能显示通知。

| 动作 | 前置条件 | 结果解释 |
| --- | --- | --- |
| `media.play` | 已暂停或停止，并且允许播放 | 同一会话回读为播放中后才确认 |
| `media.pause` | 正在播放，并且允许暂停 | 同一会话回读为已暂停后才确认 |
| `media.toggle` | 播放中或已暂停，并且允许切换 | 与预演状态相比必须得到相反状态。已明确播放或暂停意图时，优先使用对应动作 |
| `media.previous`、`media.next` | 播放中或已暂停，并且支持对应方向 | 可以确认请求是否被受理。为保护内容隐私，不读取歌曲信息比对是否实际换曲。受理成功时仍标注 `verified=false` 和 `outcome_unknown=true` |

## 身份和限制

目录包含网易云音乐、PotPlayer、腾讯视频、哔哩哔哩和 Spotify 等已标为媒体候选的产品。可以传产品名称，也可明确指定已登记的 `PotPlayerMini64.exe` 等进程。产品名称只用来筛选候选，不保证指定版本一定提供可用的来源标识。

- 只检查同用户、同 Windows 会话的同名进程。按进程映像名、启动时间和完整路径复核身份。多个同名来源不能唯一匹配时拒绝。路径和原生对象不会出现在工具结果中。
- 普通桌面版本要求 [SourceAppUserModelId](https://learn.microsoft.com/en-us/uwp/api/windows.media.control.globalsystemmediatransportcontrolssession.sourceappusermodelid) 与程序文件名完全匹配，忽略大小写。商店应用另通过 [GetApplicationUserModelId](https://learn.microsoft.com/en-us/windows/win32/api/appmodel/nf-appmodel-getapplicationusermodelid) 和 [GetPackageFamilyName](https://learn.microsoft.com/en-us/windows/win32/api/appmodel/nf-appmodel-getpackagefamilyname) 从进程获取包身份，要求来源完整匹配。无权限、私有格式、自定义来源 ID、浏览器托管的播放器及无法消歧的版本均可能不可用。程序名和来源 ID 不能等同于发行者签名。
- 同一来源标识可能对应多个播放器实例。BCU 只接受一个精确匹配，且在短期临时进程中保留会话对象，通过同一对象引用或 [COM 对象身份](https://learn.microsoft.com/en-us/windows/win32/com/rules-for-implementing-queryinterface) 核对。若系统不能提供稳定的对象身份，将拒绝生成可执行计划。
- 每个产品同一时间只保留一份有效预演。一个服务最多占用四个按需工作进程。查询完成、计划消费或超时就释放，无持续订阅。刚刚通过预演的状态仍可能在最后一次核对和调用之间变化。正式应用版本对媒体命令的响应需要分别验证。

## 验收方式

```powershell
$env:BCU_TEST_MEDIA = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_media*.py' -v
```

常规测试使用纯 Python 模拟对象。显式样本在 Windows PowerShell 5.1 进程中运行真实的请求协议与状态机，用合成对象替换播放器、系统连接和发送函数。额外核验仅访问测试进程自身的身份，未连接真实播放器。设置 `BCU_TEST_MEDIA_READINESS=1` 可另做一次当前桌面的系统媒体管理器匿名计数检查，只访问 `GetSessions().Count`，不读取会话属性或媒体属性。

测试覆盖状态变化、已撤销权限、多个同名会话、原会话被替换、重复提交、响应超时和错误信息过滤。未在真实播放器上执行播放、暂停或切歌，不能据此声称特定应用已完成实窗写入测试。
