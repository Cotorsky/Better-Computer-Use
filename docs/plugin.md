# Better Computer Use 本地插件

版本 0.5.0 使用 [Codex 插件结构](https://developers.openai.com/codex/plugins/build/)，标识为 `better-computer-use@bcu-local`。本地市场包含一个插件，插件提供一个 Skill 和一个名为 `bcu` 的标准输入输出服务。工作台、适配器、说明、已构建的手动发布版 VS Code 扩展和 Python 依赖随本机安装一起复制。已有 Adobe、Eagle 和浏览器连接仍由 Codex 管理。操作这些应用时先匹配目标，再交给对应连接器。

## 日常怎么用

- “先查后台那个窗口有哪些能操作的控件，不要截图或写入。”
- “将‘本次检查完成’追加到我指定的文本框末尾，不要按回车，不要发送。”
- “把后台报表滚动到第 71 行，保留所有已选项。”
- “只把指定应用的音量调到 25%，保持系统音量和静音状态。”

需要先确认唯一窗口、控件或音频会话。候选控件只证明结构上可能支持操作。应用可能阻止后台调用，匹配失败时不会使用鼠标键盘兜底。对已经打开的窗口不静默启动另一个实例。

## 组成和作用范围

| 位置 | 用途 |
| --- | --- |
| `CODEX_HOME/bcu-local-marketplace` | 本地市场源及插件安装文件。只在本机使用，含绝对路径 |
| `CODEX_HOME/plugins/cache/bcu-local/better-computer-use/0.5.0` | Codex 正式加载的插件，包含清单、生成的 .mcp.json、Skill 和私有依赖目录 |
| `CODEX_HOME/bcu-rules` | 原生控件、协作组件、Qt、WPF 和 Electron 五份本地规则文件。首次安装为空，不自动为现用软件授权 |
| `CODEX_HOME/backups/bcu-plugin-…` | 迁移前的配置和独立 Skill。可能含其他服务的私有配置，不能发到仓库 |
| `workspace` | 沿用该项目中配置的 Excel、Blender、Photoshop 和 ComfyUI 目录。工作文件不会被打进插件 |

未设置 CODEX_HOME 时使用用户目录下的 .codex。安装清单中的启动命令指向插件缓存内的 Python 启动器，参数为 `-I -B -m bcu.server`。安装时从本机 .venv 复制依赖和当前 bcu 包，仍需保留基础 Python 解释器和对应的工作目录。缓存不能直接复制到其他账号或不同电脑。插件不启动网络监听，也不安装常驻输入服务。

日常方案开启按需单窗口截图、音量与媒体控制、输入布局接口、受限窗口操作。系统继续使用全局输入布局时，按窗口切换不会产生执行令牌。亮度与网络修改保持关闭。VS Code 摘要仅手动发布。详情和适用条件见[清单](support.md)。

## 安装说明

下列命令从私有仓库根目录执行，要求有支持插件的 `codex.exe` 及专用 Windows .venv。脚本只对本项目已识别的受管独立服务做迁移。新环境可先按照[独立服务说明](setup.md)创建工作目录和受管注册。当前已启用插件的账户无需重复执行迁移。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py scripts\install_plugin.py --rehearse
& $py scripts\trial_plugin.py --sample
& $py scripts\install_plugin.py
```

第一条在临时 Codex 目录验证只读插件的安装、发现和卸载。第二条使用合成旧配置与自建离屏样本，演练迁移、按窗口截图、中文直写、拒绝受保护输入、卸载和选择性恢复。第三条检查当前配置并只打印权限预览，日常用户设置保持不变。

只有在明确同意上述日常权限后，才执行迁移。

```powershell
& $py scripts\install_plugin.py --apply
```

脚本会备份、检查受管旧配置、移除重复注册、使用官方 CLI 添加本地市场和插件、核验安装文件与用户的其他配置，并启动独立 Codex app-server 核对插件、Skill 和工具发现。此过程不新建聊天。当配置未并发修改时，迁移失败会尝试回退。账号中已有同名插件或来源目录时会停止，不覆盖现有安装。

## 验证

```powershell
codex plugin list -m bcu-local --json
& $py scripts\check_plugin.py
& $py -I scripts\check_policy.py --readiness
```

第一条检查插件启用状态。第二条通过新启动的 Codex 进程核对唯一来源、版本和工具。第三条使用实际服务参数验证权限与匿名设备条件，不提交硬件修改。仅查看 `codex mcp get bcu` 无法核实插件来源。已打开的对话可能沿用较早的工具清单，以该会话的 `bcu_capabilities` 返回值为准。

## 停用与选择性恢复

只需停用时可在 Codex 插件界面停用 Better Computer Use。完整回到迁移前的独立服务时，先核实备份名称，确认旧版 Python 环境仍在原路径，并在无需继续使用插件时卸载专属插件和市场。

```powershell
codex plugin remove better-computer-use@bcu-local --json
codex plugin marketplace remove bcu-local --json
& $py scripts\restore_legacy.py $backupName
```

其中 `$backupName` 使用迁移打印的 `bcu-plugin-日期-时间-微秒` 目录名，不含路径。最后一步只预览。确认后对该命令追加 `--apply`。恢复工具另存回退前配置，只恢复已识别的旧 BCU 区块和旧 Skill，保留其他设置及安装后新增的条目。该流程不删除源市场目录、工作文件、规则或备份，不重装旧软件版本。
