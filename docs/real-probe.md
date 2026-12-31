# Blender 后台编辑与真实应用验证

使用独立 Blender 进程及其自带 Python API，可以把已保存工程中某个静态对象的位置改到指定的本地 XYZ 坐标，验证后另存为新工程。全过程不操作当前 Blender 窗口、不共享键鼠，也无法读取尚未保存的修改。

## 配置与调用

在本地 MCP 服务的启动环境中设置以下两个变量。

| 变量 | 值 |
| --- | --- |
| `BCU_BLENDER_EXE` | 已安装且可信的 `blender.exe` 绝对路径 |
| `BCU_BLENDER_ROOT` | 专门存放可信、自包含工程的本地绝对目录。服务必须能在此创建临时副本及新文件。 |

1. 使用 `bcu_blender_inspect` 读取已保存工程里的对象名。目标名称须完全匹配。
2. 调用 `bcu_blender_location` 预览。以下示例将对象的位置设为绝对值，不累加偏移量。

```json
{
  "source": "scene.blend",
  "object_name": "Cube",
  "location": [1.25, -2.5, 3.75]
}
```

3. 检查返回的 `before`、`location` 和 `sha256`。经授权后，在同一组参数上增加 `destination` 和 `expected_sha256`。前者填写同目录内尚不存在的文件名，例如 `scene-moved.blend`，后者复制预览给出的完整 SHA-256。摘要只验证文件内容，调用方仍应核对操作目标和用户授权。
4. 完成后检查 `verified_location` 和 `output_sha256`。工作进程会重新打开暂存的导出文件，回读数值成功后才发布。Windows 下同名目标即使在导出期间刚刚出现，也会阻止发布。源文件变化会返回 `FILE_CHANGED`，需重新预览。

## 兼容范围

- 修改对象的 `location` 属性。存在父对象时，它与世界坐标可能不同。动画、约束、属性锁或库覆盖可能影响位置，当前适配器会拒绝这些目标。
- 限定输入和输出为根目录下的单层 `.blend` 文件名，每个文件最多 512 MiB。拒绝路径穿越、备用数据流、文件重解析点及硬链接。每个 Blender 子进程最多运行 60 秒。
- 只处理可信的本地工程。适配器禁用文件脚本自动执行，使用离线模式和临时用户配置。Blender 仍需解析工程内容，打开副本时可能读取外部资源。含链接库的工程在打开后会被拒绝。请勿用它打开不受信任的下载文件。
- 另存会使用本机 Blender 版本重新序列化工程，可能升级数据格式。验证仅覆盖位置和源文件摘要，不证明渲染、资源链接及其他工程数据完全等价。具体加载和另存参数见 [Blender Python API](https://docs.blender.org/api/latest/bpy.ops.wm.html)。

## 复现真实应用测试

测试只需要 `BCU_BLENDER_EXE`。运行时自动在临时目录生成独立工程，结束后清理，不使用配置的工程目录。下面使用示例安装路径。

```powershell
$env:BCU_BLENDER_EXE = 'C:\Program Files\Blender Foundation\Blender 5.2\blender.exe'
python -m bcu.real_probe
```

在 Windows 的 Blender 5.2.1 LTS 中实测，先创建一个位置为 `[0, 0, 0]` 的空对象，预览并另存后，再由新进程读取导出文件，得到 `[1.25, -2.5, 3.75]`。源文件摘要一致。自测用独立线程监听前台窗口切换，并约每 15 毫秒采样一次，实测两种计数均为零。用户在此期间自行切换窗口也可能触发 `FOREGROUND_CHANGED`。测试不读取其他程序的窗口标题或画面。

日常单元测试默认跳过真实程序。需要带上集成用例时，保持上面的路径设置并执行以下命令。

```powershell
$env:BCU_LIVE_BLENDER = '1'
python -m unittest discover -s tests -p test_real_probe.py -v
```
