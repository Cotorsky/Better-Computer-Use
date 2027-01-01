# 历史独立服务的注册、核对与回退

1.0.0 的日常安装请看[插件安装与核对](plugin.md)。本页适用于独立运行的老版本及迁移前的准备。插件已启用时，不要再注册同名独立服务。

先按 README 在项目 .venv 中安装。以下示例用于尚未注册的电脑。在 Windows PowerShell 或 PowerShell 7 的项目根目录执行。服务用绝对路径调用安装后的包，移动目录前请移除旧注册。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py scripts/check_codex.py
& $py -I scripts/register.py --audio
```

第一条检查使用独立临时 CODEX_HOME，通过 Codex app-server 查询工具清单，不新建对话。第二条只打印预览。注册需在同一命令后加 --apply。有同名 Skill、服务器或不能保留的配置时会中止。也可以用 --blender 指定可信的 blender.exe 绝对路径。

- 没有 --audio 时系统写操作全部关闭。有此选项时，允许系统音量和静音、单会话音量和静音、媒体播放、暂停、播放暂停切换、上一首及下一首。任何实际变更均需要对应任务授权。
- 输入布局、亮度和网络切换不在这份白名单内。预演只验证语法。
- 截图默认关闭。不要对已要求禁用截图的环境追加截图选项。窗口元数据和控件枚举独立可用。
- 仅在项目 workspace 下创建 Excel、ComfyUI、Blender 工作目录。目录不进入版本控制。只处理用户明确委托的文件。
- VS Code 扩展和授权发布是独立的可选环节，参见 [扩展说明](../extensions/vscode/README.md)。安装 Skill 不会自动启用编辑器数据共享。

```powershell
codex mcp get bcu
& $py scripts/check_codex.py --registered
& $py -I scripts/check_policy.py
```

第二条只把实际 bcu 命令、参数和环境复制到隔离的 Codex app-server 内做发现测试。第三条通过真实 stdio 验证服务策略，只使用无效绑定和设置预演，不提交写入。当前聊天的工具清单可能仍是启动时的快照。以新加载的客户端实际列出的工具为准。

## 从 0.2 受管配置升级

重新安装本项目之后，先预览下列命令。确认当前环境使用此项目 .venv，再按需追加 --apply。旧版注册的截图、系统设置权限和文件目录全部保留。新配置与已有设置冲突时会停止。更新会备份原 Skill 和配置。

```powershell
& $py -I scripts/register.py --upgrade --windows --vscode "$env:LOCALAPPDATA\Programs\Microsoft VS Code\Code.exe"
```

--windows 只授权 explorer.refresh、explorer.select、scroll.up、scroll.down 四个动作，每次执行前仍需单独预演。--vscode 只配置隔离诊断，不安装或启动日常扩展。安装位置以实际路径为准。

## 从 0.3 升级

```powershell
& $py -I scripts/register.py --upgrade --controls --manual-status --psd
```

上例只预览。经用户明确授权再加 --apply。--controls 追加 10 个动作类型，保留原来动作，自动为初次配置创建两个空规则文件。空规则不授予特定按钮或应用组件访问权。--manual-status 指向微软 VS Code 默认配置的全局存储，限制只读取手动摘要，扩展需单独安装。--psd 只允许在项目 workspace/Photoshop 中检查文件头。旧的截图及系统操作配置保持原样。

## 回退

```powershell
& $py -I scripts/register.py --remove
& $py -I scripts/register.py --remove --apply
```

第一条只检查。第二条在 Codex 用户目录的 backups 下新建带时间的备份目录，移出配套 Skill，移除配置中有明确起止标记的 bcu 区块。不删除工作文件或恢复整个旧配置。已修改区块格式或标记时可能拒绝操作，需要人工核对。配置备份可能包含其他服务的私有设置，请保留在本机。
