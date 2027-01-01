# 后台观察和操作文件资源管理器

适用于已打开、位于后台的本地文件夹。服务使用 Windows 自带的 [Shell.Windows](https://learn.microsoft.com/windows/win32/shell/shell-windows) 集合，逐一核对原生标签和视图。不会打开新窗口、切换标签或目录、还原最小化窗口、模拟输入或截屏。

## 使用

1. 通过 `bcu_list_windows` 找到目标 `explorer.exe` 的 `CabinetWClass` 窗口，用 `bcu_bind` 绑定其句柄和进程。若无法确定用户授权的是哪个窗口，先澄清。
2. 对多标签窗口，先用 `bcu_explorer_tabs(binding)` 查看匿名标签清单。每项包含临时 `tab_id` 和支持状态。支持的标签还包含项目及选中数量。如果已知完整本地目录，可用 `folder` 参数过滤。例如传入 `C:\BCU\Samples`，只会得到匹配该目录的标签。此过滤仅在服务端比较路径，不会打开该路径或查询目录内容。同一目录可能开了多次，匹配数量不唯一时不能自选目标。
3. 用 `bcu_explorer_status(binding, tab_id)` 读取目标项数、选中数量、最小化状态和前台变化计数。单标签窗口可省略 `tab_id`。不会返回目录路径、文件名或文件内容。工具内部使用 Shell 标识和本地路径判断目标是否匹配。
4. 需要操作时，在服务配置 `BCU_WINDOW_ACTIONS` 中按需启用 `explorer.refresh` 或 `explorer.select`，多个值用逗号分隔。默认两项都关闭。先用 `bcu_window_preview` 预演，再在用户明确授权后用 `bcu_window_apply` 消费一次性计划。MCP 计划有效期为 30 秒。

| 动作 | 预演参数 | 约束 |
| --- | --- | --- |
| `explorer.refresh` | `{"tab_id":1234}` | 只刷新指定视图。存在任何已选项时返回 `REFRESH_BLOCKED_BY_EXISTING_SELECTION`，避免刷新改变用户选择。 |
| `explorer.select` | `{"tab_id":1234,"item":"example.txt"}` | 必须是当前文件夹内的精确叶名称，含扩展名，不接受路径、通配符或快捷方式。已选同项时不操作，已选其他项目时返回 `EXISTING_SELECTION`。 |

## 操作边界

上表的 1234 仅作示例。标签 ID 来自标签窗口句柄，随窗口关闭可能失效或被系统复用。工具将子窗口的父子关系同 Shell 浏览器的 [QueryActiveShellView](https://learn.microsoft.com/windows/win32/api/shobjidl_core/nf-shobjidl_core-ishellbrowser-queryactiveshellview) 一一比对，核实同一窗口、进程、标签和视图。无法核实的一律拒绝，不凭枚举顺序、窗口可见性或最小化状态猜测当前标签。多标签时省略 ID 会返回 `AMBIGUOUS_OR_UNSUPPORTED_TABS`。标签结构改变后请重新枚举和预演。

实际执行前重新核对系统资源管理器路径、进程启动时间、窗口和视图句柄、所在目录、项目数量、当前选择及最小化状态。拒绝非固定盘、虚拟目录和无法确认的窗口结构。跨版本兼容性取决于 Windows Shell 的窗口布局。

刷新调用一次 [IShellView::Refresh](https://learn.microsoft.com/windows/win32/api/shobjidl_core/nf-shobjidl_core-ishellview-refresh)。选中仅向目标视图传入相对子项标识，使用 [SVSI_SELECT 和 SVSI_NOTAKEFOCUS](https://learn.microsoft.com/windows/win32/api/shobjidl_core/ne-shobjidl_core-_svsif)，不请求滚动、聚焦或取消其他选择。执行后分别等待约 0.2 秒和 0.4 秒复核窗口、目录和选择。刷新成功只表明 Shell 接受调用且复核通过，无法证明界面每个像素都已更新。

工具监听前台与最小化事件。用户自行切换窗口也可能导致当前动作停止。后台读写存在竞态，无法对真实程序承诺绝对焦点隔离。超过 8 秒时结束 BCU 自己的工作进程，不关闭资源管理器。若结果为 `outcome=unknown`，Shell 仍可能处理已收到的请求，禁止直接重试或自动重置用户的选择。应先读取状态并告知用户。

## 验证

常规单元测试模拟写入。以下开关独立可选，可在空闲、已登录的 Windows 会话中运行。

```powershell
$env:BCU_LIVE_EXPLORER_STATUS = '1'
$env:BCU_TEST_SHELL_VIEW = '1'
python -m unittest discover -s tests -p test_explorer.py -v
```

- `BCU_LIVE_EXPLORER_STATUS` 只对已有后台资源管理器窗口读取匿名标签结构、计数和选择，不刷新、切换标签或改变选择。没有合适窗口时跳过。
- `BCU_TEST_SHELL_VIEW` 在临时、非输入 Win32 桌面创建本进程隐藏的 [IExplorerBrowser](https://learn.microsoft.com/windows/win32/api/shobjidl_core/nf-shobjidl_core-iexplorerbrowser-initialize) 控件，既不切换桌面也不连接到用户窗口。测试只对新建临时目录中的合成文本样本调用真实 Shell 刷新和选中。隔离检查失败时直接终止测试。

早期单标签实测中，已有最小化窗口的只读查询保留其最小化状态。当前隔离测试为同一隐藏父窗口嵌入两个独立 Shell 视图，刻意打乱句柄顺序以验证父子匹配。目标视图在添加第二个样本并刷新后，项目计数从 1 变为 2。选中操作走同一套预演和执行逻辑，回读确认选中了指定样本，相邻视图的数量和选择保持不变，前台监控记录为零。双视图验证无法替代用户真实多标签窗口中的 COM 注册、外壳扩展和资源竞争测试。
