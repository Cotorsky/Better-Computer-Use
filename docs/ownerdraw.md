# 后台操作自绘列表、报表和已展开过的树分支

应用可以自行绘制行的外观，同时让 Windows 管理列表位置和选择状态。BCU 能操作其中几类仍具有标准控件句柄的窗口。它不按屏幕坐标点击，不模拟键盘，不读剪贴板，不截图，也不要求在目标应用中安装扩展。

如果界面只暴露一个画布、游戏渲染区、网页视图或私有绘制表面，下面的接口不能推断其内部行和按钮。即使某个应用中找到一个可用列表，其他区域仍需分别验证。

## 支持的操作

| 动作 | 控件和参数 | 回读 |
| --- | --- | --- |
| `owner.scroll` | 固定行高、单列单选的自绘 `ListBox`。正数 `lines` 向下，负数向上，1 至 10 行 | 首个可见行按范围截断，原选择保持不变 |
| `owner.select` | 同类列表，`index` 从 0 开始 | 选中索引、总数和行高。不会发送父窗口命令、双击或打开操作 |
| `owner.reveal` | 固定行高的自绘 `SysListView32` 报表，`index` 从 0 开始 | 指定项完整可见，原有选择及控件内部焦点项保持不变 |
| `owner.expand`、`owner.collapse` | 标准 `SysTreeView32`。按 `path` 展开或折叠已有分支 | 指定分支状态、层次、项目总数、首个子节点和选择保持一致 |

列表必须具有 `LBS_OWNERDRAWFIXED`，报表必须具有 `LVS_REPORT` 和 `LVS_OWNERDRAWFIXED`。拒绝可变行高、多列列表、多选列表、无数据列表、虚拟报表、分组报表、标签编辑中和无法验证的窗口。普通列表见[后台滚动](scroll.md)与[列表单选](text.md)。

树的 `path` 是从根开始的同级序号数组。例如 `[0, 1]` 指第一个根节点下的第二个子节点。最多 6 层，每一层为 0 至 31，所有序号之和不超过 48。只有已经展开过且已有子节点的静态分支才可操作，所有祖先须已展开。第一轮展开可能触发应用加载数据，因此检测到 [TVIS_EXPANDEDONCE](https://learn.microsoft.com/en-us/windows/win32/controls/tree-view-control-item-states) 未设置时拒绝。工具不会自行设置这个标志，也不允许重置、删除子节点、代选后代、编辑标签或切换复选框。

## 启用与操作

默认关闭。只给受信任且已经核对过的控件授权。先用 `bcu_bind` 绑定现有后台窗口，再用 `bcu_inspect_controls` 查看子控件的类型、父窗口和编号。目标必须是顶层窗口的直接子控件，与父窗口同进程、同线程，控件编号唯一且处于 100 至 57343。规则文件中的 `control_id` 是稳定控件编号。调用时的 `child_hwnd` 是当前实例的临时句柄，两者用途不同。

在本地服务环境中设置 `BCU_OWNER_RULES` 指向操作员审阅过的本机 UTF-8 JSON 文件，将需要的动作名加入 `BCU_WINDOW_ACTIONS`。两个条件均须满足。下例仅为虚构的演示程序，使用时只保留已确认的动作，并替换相应路径、类名、控件编号和允许值。不要把实际个人配置上传到仓库。

```json
{
  "version": 1,
  "rules": [
    {
      "executable": "C:\\Example\\Sample.exe",
      "window_class": "SampleWindow",
      "control_id": 101,
      "action": "owner.scroll",
      "max_lines": 5
    },
    {
      "executable": "C:\\Example\\Sample.exe",
      "window_class": "SampleWindow",
      "control_id": 101,
      "action": "owner.select",
      "indices": [1, 5]
    },
    {
      "executable": "C:\\Example\\Sample.exe",
      "window_class": "SampleWindow",
      "control_id": 102,
      "action": "owner.reveal",
      "indices": [0, 70]
    },
    {
      "executable": "C:\\Example\\Sample.exe",
      "window_class": "SampleWindow",
      "control_id": 103,
      "action": "owner.expand",
      "paths": [[0], [0, 1]]
    },
    {
      "executable": "C:\\Example\\Sample.exe",
      "window_class": "SampleWindow",
      "control_id": 103,
      "action": "owner.collapse",
      "paths": [[0]]
    }
  ]
}
```

每个可执行文件、窗口类、控件编号、动作的组合只能出现一次。列表和报表的 `indices` 最多 64 项，每项为 0 至 65534。树的 `paths` 最多 32 项。禁止通配符和重复键。列表单选可能改变当前选中项，调用前应核实含义。工具按序号处理，不读取项目文本。应用若在项目数不变时重排列表，序号对应的内容可能改变。

例如向 `bcu_window_preview` 发送以下参数，替换绑定和控件句柄。

```json
{
  "binding": "<binding>",
  "action": "owner.reveal",
  "params": {"child_hwnd": 123456, "index": 70}
}
```

检查预演的 `before`、`requested`、`change_needed`。获准后用 `bcu_window_apply(plan)` 一次性提交。已满足目标时不发送写入消息。查看 `verified`、`changed` 与具体的回读字段。`owner.reveal` 返回的 `after` 是首个完整可见行的索引，目标只需落在可见区内。完成后用 `bcu_release` 释放绑定。

## 边界与失败

只调用固定的 Windows 控件接口，包括 [LB_SETTOPINDEX](https://learn.microsoft.com/en-us/windows/win32/controls/lb-settopindex)、[LB_SETCURSEL](https://learn.microsoft.com/en-us/windows/win32/controls/lb-setcursel)、[LVM_ENSUREVISIBLE](https://learn.microsoft.com/en-us/windows/win32/controls/lvm-ensurevisible) 和 [TVM_EXPAND](https://learn.microsoft.com/en-us/windows/win32/controls/tvm-expand)。不提供任意消息入口。树节点的内部句柄只能由同一控件当次查询产生，不能由调用方提供或发送到其他控件。树要求相同进程架构，不访问其他进程的内存。

提交前复核进程、窗口、控件身份、规则摘要和状态。工作进程有独立超时，执行期间检查[前台与焦点](concurrency.md)。自定义应用仍可在控件消息处理期间执行自己的逻辑，跨进程核对与操作并非原子事务。不要在正在重建或频繁更新的树和列表上执行动作。出现 `outcome_unknown=true` 时先核实结果，不自动重试、反向滚动或抢回焦点。

## 开发验证

默认测试不触碰任何窗口。经授权后，仅在测试进程里设置 `BCU_TEST_OWNER=1`，可用下列命令验证自建屏幕外样本。规则文件位于临时目录，不修改正式配置。

```powershell
python -m unittest discover -s tests -p "test_owner*.py" -v
```

样本先独立启动，再由正式绑定与一次性计划接口发起操作。样本使用标准 Windows 控件、自己的绘制函数及常规窗口过程，未实现任何专供 BCU 的操作命令。测试核对固定行高测量、自绘列表滚动及单选、报表可见区、两级树展开与折叠、独立进程的最终状态、父窗口命令与树通知次数。屏幕外应用可能跳过不可见行的绘制，报表的状态回读不代表已经看过实际画面。测试不生成截图，也不表示任意第三方应用已经通过验证。
