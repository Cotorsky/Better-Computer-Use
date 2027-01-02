# 安装、升级与权限

Better Computer Use 1.1.0 使用 [Codex 本地插件](https://developers.openai.com/codex/plugins/build/) 结构。插件 ID 为 `better-computer-use@bcu-local`，包含一个 Skill 和名为 `bcu` 的本地标准输入输出服务。配套工作台、规则说明、应用适配器和手动发布版 VS Code 扩展随安装复制。Adobe、Eagle 及浏览器连接器由 Codex 单独管理。

## 1. 安装或升级现有插件

在 Windows 的 PowerShell 中，从仓库根目录执行。使用全新的专用虚拟环境，避免把其他 Python 项目的依赖或本地修改带入插件。已有本项目专用的 .venv 可以复用。确保用户目录可用，且命令行能找到 `codex.exe`。

```powershell
codex plugin --help
python -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install .
& $py scripts\install_plugin.py
```

检查预览中的版本、单窗口截图开关、系统动作、窗口动作。确认后安装并核对实际服务。

```powershell
& $py scripts\install_plugin.py --apply
codex plugin list -m bcu-local --json
& $py scripts\check_plugin.py
& $py -I scripts\check_policy.py
```

- **首次安装**默认使用空写入清单和关闭的截图开关。先从应用路由、窗口结构、音频会话等只读查询开始。
- **从 1.0.0 或 0.5.0 升级**会核对本地市场、缓存、清单摘要和配置来源。通过官方 CLI 更新，保留旧权限、规则路径和工作目录。新增的动作不会加入旧授权。重复执行相同版本和策略会复查已安装版本。
- **从更早的受管独立服务迁移**需要使用原项目路径及原 .venv。迁移会备份配置和旧 Skill，移除原有的 BCU 独立注册。手动维护的同名服务、不同来源或已修改的缓存需要先核实，安装器不会猜测来源。
- 检查使用独立的 Codex app-server，不创建聊天。已打开的对话可能继续使用之前的工具列表。调用 `bcu_capabilities` 查看当前会话实际版本。请勿重复注册同名独立 MCP。

开发时如需将同版本已审查的源码修订部署到原有受管插件，可用 `& $py scripts\install_plugin.py --refresh` 先预演，核对后追加 `--apply`。仅限同一版本和完全相同的既有权限，不能与 `--policy` 合用。完整性检查、备份和失败回退照常执行。

## 2. 明确设置所需权限

把策略保存在本机文件，例如 `my-policy.local.json`。它不会被 Git 默认收录。字段值使用字符串，动作名用英文逗号分隔，不支持星号或模糊匹配。只更新文件中指定的键，指定动作清单时会替换整个清单。以下示例只开放两个标准滚动动作。

```json
{
  "BCU_WINDOW_ACTIONS": "scroll.up,scroll.down"
}
```

```powershell
& $py scripts\install_plugin.py --policy examples\scroll-only.json
& $py scripts\install_plugin.py --policy examples\scroll-only.json --apply
& $py -I scripts\check_policy.py --readiness
```

`--readiness` 额外检查设备和媒体条件，只打印匿名数量与原因代码。不提交设备修改。若希望关闭窗口及系统写入、截图和本服务的主要文件输出目录，先阅读 [no-writes 的影响](../examples/README.md)，再使用相同命令预览对应策略文件。

| 策略键 | 用途 |
| --- | --- |
| `BCU_CAPTURE` | `"1"` 启用按需单窗口截图，`"0"` 关闭。截图可能出现在调用方上下文 |
| `BCU_WINDOW_ACTIONS` | 窗口动作清单，详见[兼容性清单](support.md)。每次写入仍需明确的操作指令与一次性计划 |
| `BCU_ALLOW_ACTIONS` | 系统写入清单。音量、静音、媒体、输入法、亮度和切网相互独立 |
| `BCU_CONTROL_RULES`、`BCU_WIDGET_RULES` | 原生按钮和主动接入组件的独立规则文件 |
| `BCU_QT_RULES`、`BCU_WPF_RULES`、`BCU_ELECTRON_RULES` | Qt、WPF 和固定 Electron 运行时的受限规则 |
| `BCU_CHROMIUM_RULES`、`BCU_OWNER_RULES`、`BCU_RICH_RULES`、`BCU_VIEWPORT_RULES` | 打包 Electron、自绘控件、富文本、滚动区域的逐目标规则 |
| `BCU_EVERYTHING_EXE`、`BCU_EDITOR_EXE` | 可选的受信任程序绝对路径。用于身份核验，不能通过它们启动任意程序 |
| `BCU_VSCODE_EXE`、`BCU_VSCODE_SNAPSHOT` | Windows 版 VS Code 诊断程序与手动发布的摘要文件。插件始终限制为手动发布 |
| `BCU_BLENDER_EXE`、`BCU_BLENDER_ROOT` | 安装的 Blender 程序和可信工程目录 |
| `BCU_COMFY_ROOT`、`BCU_EXCEL_ROOT`、`BCU_PSD_ROOT` | 允许处理相应文件的本地目录。留空时文件适配器不会取得该范围 |

路径使用本机绝对路径。外部规则文件必须已存在。默认规则目录首次创建空表，添加动作名不会自动生成访问目标的授权。仅给经过验证的程序和控件配置规则。见[自绘控件](ownerdraw.md)、[富文本](richtext.md)、[打包 Electron](chromium.md)、[独立视口](viewport.md)。

使用 [Codex 主输入框](codex-input.md)时，可独立选择 `codex.fill`、`codex.append`、`codex.edit`、`codex.delete`。可以参考[仅草稿示例](../examples/codex-drafts-only.json)，该示例会替换整个窗口动作清单。仅在确有提交需求时另加 `codex.submit`。提交将触发新任务，必须核对用户对指定对话和完整正文的明确发送指令。指定播放器复用已有五项媒体权限。

## 3. 文件、备份与恢复

未设置 `CODEX_HOME` 时默认使用用户目录下的 `.codex`。下表均为相对于它的路径。

| 路径 | 内容 |
| --- | --- |
| `bcu-local-marketplace` | 本机生成的市场源，含绝对路径与私有策略 |
| `plugins/cache/bcu-local/better-computer-use/1.1.0` | Codex 实际加载的插件，含清单、Skill、工作台和私有依赖目录 |
| `bcu-rules` | 9 种各自独立的规则文件，初始无任何授权对象 |
| `backups/bcu-upgrade-…` | 升级前的配置与原本地市场。初次安装没有旧市场 |
| `backups/bcu-plugin-…` | 从独立服务迁移时备份的配置和 Skill |

需要保留基础 Python 解释器和已配置的工作目录。插件不自动更新本地代码，移动源码不会迁移工作目录。生成的市场、缓存、日志和配置备份只限本机，不要复制进公开仓库。

执行 `& $py scripts\trial_upgrade.py --sample` 可以在临时目录测试首次安装、策略变更、失败回滚、版本迁移和单窗口样本。该命令不沿用真实用户配置。升级校验失败时安装器会尝试还原同一市场的旧版本，保留无关配置。遇到并发编辑时优先保留当前设置，请检查备份和输出。

## 4. 停用和卸载

在 Codex 插件界面停用即可暂停使用。需要完整卸载时，先结束依赖该插件的任务。以下命令卸载插件并移除专属市场登记，保留用户文件和本地源目录。

```powershell
codex plugin remove better-computer-use@bcu-local --json
codex plugin marketplace remove bcu-local --json
```

如需重新安装，先把保留的 `bcu-local-marketplace` 目录移至自己的备份位置，防止覆盖未托管的文件。若要恢复迁移前的独立服务，请在原版本环境中使用 `& $py scripts\restore_legacy.py $backupName` 预览。`$backupName` 是实际的 `bcu-plugin-日期-时间-微秒` 文件夹名称。确认后追加 `--apply`。恢复命令只合并受管区块并还原旧 Skill，不覆盖整份用户配置，也不适用于插件间升级。
