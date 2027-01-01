# 对已经打开的 Win32 窗口后台滚动

选定一个现有窗口内的标准列表或多行编辑框，向上或向下滚动 1 到 10 行。BCU 只查询位置、范围和窗口元数据，不读取列表项、文本或截图。它不切换前台，不发送鼠标或键盘事件，也不访问剪贴板。

## 适用范围

0.5.0 也识别已验证的 [Windows Forms 包装类](text.md)。若需求是让报表的某一行可见，使用 `report.reveal`，以 `child_hwnd` 和从零开始的 `index` 定位标准报表模式的 SysListView32。先记录项目数、顶部行、单页行数和至多 32 个已有选择，提交前复查，再通过 [LVM_ENSUREVISIBLE](https://learn.microsoft.com/en-us/windows/win32/controls/lvm-ensurevisible) 滚动。执行后复查目标可见且保留选中项，不选择该行。不支持虚拟列表、自绘报表、正在编辑标签或身份不明的窗口。

| 子控件 | 读取位置 | 执行方式 |
| --- | --- | --- |
| 单列标准 `ListBox` | [LB_GETTOPINDEX](https://learn.microsoft.com/en-us/windows/win32/controls/lb-gettopindex) | [LB_SETTOPINDEX](https://learn.microsoft.com/en-us/windows/win32/controls/lb-settopindex) 指定首个可见项 |
| 多行标准 `Edit` | [EM_GETFIRSTVISIBLELINE](https://learn.microsoft.com/en-us/windows/win32/controls/em-getfirstvisibleline) | [EM_LINESCROLL](https://learn.microsoft.com/en-us/windows/win32/controls/em-linescroll) 指定垂直行数，水平改变量为零 |
| 多行 Unicode `RichEdit20W`、`RICHEDIT50W` | 查询首个可见行和滚动条的像素范围 | 按显示行移动，独立核对像素边界，不假设每行等高 |

只接受精确匹配的窗口类和系统报告的实际类。密码框、单行输入框、自绘列表、多列列表、无数据列表、其他 Rich Edit 变体、浏览器页面及其他自绘界面都不在范围内。多行文本按控件报告的显示行计数，自动换行会影响结果。控件必须能报告一致的行数、首行位置及垂直滚动范围。Rich Edit 接近底部时可能提前触及像素边界，实际移动行数小于请求行数时会返回 `clipped_at_bottom=true` 和实际的 `after`。

文字追加和列表单选另有独立授权与校验，参见[中文追加与列表单选](text.md)。

## 使用方式

1. 调用 `bcu_list_windows`，再用 `bcu_bind(hwnd, pid)` 绑定目标窗口。无需请求窗口标题。
2. 用 `bcu_inspect_controls(binding)` 查看标准子窗口。必须选择该绑定内准确的 `child_hwnd`，多个相似控件无法区分时先确认目标。
3. 通过 `bcu_window_preview` 预演。下例使用示意句柄，实际调用时替换成上一步返回的值。

```json
{
  "binding": "<binding>",
  "action": "scroll.down",
  "params": {"child_hwnd": 123456, "lines": 5}
}
```

4. `scroll.up` 与 `scroll.down` 分别控制方向，省略 `lines` 时滚动一行。预演会读取当前首行位置 `before`，计算边界内的目标位置 `requested`，但不会移动内容。索引从 0 开始。已到边界时 `at_boundary=true`，不会发送滚动请求。
5. MCP 写操作默认关闭。只有在服务的 `BCU_WINDOW_ACTIONS` 中明确启用相应方向且用户已授权时才执行。每个绑定仅保留一个新计划，用 `bcu_window_apply(plan)` 在 30 秒内消费一次。用完调用 `bcu_release(binding)`。

## 如何判定成功

应用前复核进程创建时间、父子链、各层进程归属、线程、窗口类、控件 ID、样式、几何位置、首行和范围。目标进程任一窗口在前台、窗口最小化、控件隐藏或禁用时拒绝执行。操作后再次读取位置，只有位置符合预期且范围和身份稳定，才报告 `verified=true`。

工作进程通过 [WinEvent](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setwineventhook) 观察桌面前台变化和原前台、目标两个进程的焦点事件，并比较用户与目标线程的焦点快照。它不会抢回焦点或自动逆向滚动。自定义子类仍可自行响应窗口消息，应用并发更新也可能在两次检查之间发生。一次成功结果仅代表这次观察范围。

| 返回代码 | 建议 |
| --- | --- |
| `BACKGROUND_REQUIRED`、`TARGET_IN_FOREGROUND` | 目标进程在前台。停止操作，保留当前工作窗口。 |
| `SCROLL_PREVIEW_STALE`、`TARGET_CHANGED` | 重新检查绑定和控件，原计划不再有效。 |
| `SCROLL_RANGE_UNAVAILABLE`、`UNSUPPORTED_CONTROL` | 该控件无法可靠滚动。改查应用专用接口。 |
| `FOCUS_CHANGED`、`FOREGROUND_CHANGED` | 监测到变化，停止后续动作。 |
| `CONTROL_TIMEOUT_OR_DENIED`、`SCROLL_TIMEOUT`、`SCROLL_READBACK_FAILED` | 查看 `outcome_unknown`。结果不明时只重新观察，不重复执行动作。 |

## 验证

默认测试使用模拟对象，不打开任何窗口。独立样本测试在单独进程中先创建屏幕外窗口，然后让常规绑定和控件检查接口发现其 `ListBox`、`Edit`、`RichEdit20W` 及 `RICHEDIT50W`。样本不接收用户选择的程序、不提供专用滚动处理器。向下和向上滚动后应分别回读 `0 → 5 → 0`，并且没有观察到前台或焦点变化。

```powershell
python -m bcu.scroll --self-test
```

带真实样本的完整测试还会通过服务使用的 `WindowPlans` 验证计划替换、单次消费和顶部边界，测试内的写入白名单只在该测试进程中生效。

```powershell
$env:BCU_LIVE_SCROLL = '1'
python -m unittest discover -s tests -p test_scroll.py -v
Remove-Item Env:BCU_LIVE_SCROLL
```
