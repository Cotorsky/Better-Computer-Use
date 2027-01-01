# 在隔离桌面检查代码样本

`bcu_vscode_diagnostics(language, source)` 用本机安装的 Microsoft VS Code 检查一段纯文本。适合发现 JSON 语法错误、TypeScript 类型不匹配和 JavaScript 语法问题。它没有权限参数可选取用户工程、安装扩展或执行脚本。要读取当前编辑器已经报告的问题，请使用[手动发布的状态快照](apps.md)。

## 启用与调用

在 Windows 的 BCU MCP 服务环境中把 `BCU_VSCODE_EXE` 设置为可信的正式版 `Code.exe` 绝对路径。使用期间需要可访问的交互式 Windows 桌面。工具不从 PATH 自动查找 `code.cmd`，以免选中其他编辑器分支。不支持便携版配置或远程 VS Code 窗口。

向 `bcu_vscode_diagnostics` 传入以下参数。

```json
{"language":"typescript","source":"const count: number = \"two\";"}
```

成功时，`ok` 表示检查已经运行，`counts.error` 才是错误数量。上例在 Microsoft VS Code 1.151.1 返回的部分字段如下。

```json
{
  "ok": true,
  "language": "typescript",
  "engine": "vscode.bundled-typescript",
  "counts": {"error": 1, "warning": 0, "information": 0, "hint": 0},
  "issues": [{"severity": "error", "line": 1, "column": 7, "code": 2322}],
  "truncated": false
}
```

诊断位置从 1 开始，列按 UTF-16 代码单元计算。逐项列出前 64 条，`truncated` 提示是否有省略，`counts` 汇总本次提供方实际返回的全部条目。诊断编号来自相应语言服务，缺失时返回 `null`。工具会过滤原文、文件名、绝对路径与诊断消息。调用参数仍然包含用户提供的样本，勿在样本中放入凭据或其他不应进入会话的内容。

| language | 检查方式 | 范围 |
|---|---|---|
| `json` | 内置 JSON 语言服务及 [VS Code 诊断 API](https://code.visualstudio.com/api/references/vscode-api) | 先用合成错误确认服务已启动，再在同一份临时文档中替换为样本并等待诊断刷新。禁用架构下载，拒绝含 `$schema` 的文本，包括转义写法及非键位置 |
| `typescript` | 当前 VS Code 自带的 [TypeScript 编译器 API](https://github.com/microsoft/TypeScript/wiki/Using-the-Compiler-API) | 内存中的单个 .ts 文档，严格模式、ES2022、无输出。可读取随编译器提供的标准类型声明 |
| `javascript` | 同一套内置编译器，启用 `allowJs` 和 `checkJs` | 内存中的单个 .js 文档。只做语法和静态语义检查，不运行样本 |

输入最多 64 KiB，按 UTF-8 计算。拒绝空白、NUL 和无效 Unicode。模块解析、第三方类型包及用户工程配置不会加载。跨文件引用可能报错，动态行为和运行时异常不在检查范围。零条错误不代表项目可以编译或运行。

## 如何保护日常桌面

每次请求创建一次性用户目录、空扩展目录和独立的 [Win32 桌面](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-createdesktopw)。通过 [STARTUPINFO.lpDesktop](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/ns-processthreadsapi-startupinfow) 将新进程绑定到该桌面。它不切换系统显示的桌面，不传入工程路径，也不关闭工作区信任检查。唯一的开发宿主入口是仓库中固定的 `isolated_diagnostics.js`。样本通过临时数据文件传递，不拼入命令行和宿主代码。用户环境变量中的密钥、编辑器连接和 Node 启动项不会传给该进程。

测试宿主不调用全局输入、剪贴板或屏幕截图。BCU 检查私有桌面中确实出现对应进程窗口，并约每 100 毫秒核对输入桌面。返回的 `isolation.input_desktop_checks` 是检查次数，不能排除采样间隙内所有瞬时变化。超过 35 秒、输入桌面变化、校验失败或私有桌面不可用时结束该次任务，不回退到前台。任务进程组和临时目录在正常结束、报错和超时后由运行器清理。异常断电或主进程被强制结束时，临时数据可能残留。

此方案只隔离窗口、用户配置和工作文件。VS Code 仍以当前本地账户运行，私有桌面不构成不可信代码执行沙箱。工具没有通用启动进程、执行任意脚本或打开任意文件的入口。每个 BCU 服务进程一次仅运行一个诊断任务。

## 复测

以下示例使用微软 VS Code 的当前用户标准安装目录。若位于 Program Files，请替换为对应安装路径。设置仅作用于当前 PowerShell 进程。

```powershell
$env:BCU_VSCODE_EXE = Join-Path $env:LOCALAPPDATA 'Programs\Microsoft VS Code\Code.exe'
$env:BCU_TEST_VSCODE = '1'
python -m unittest discover -s tests -p test_isolated_vscode.py -v
```

默认只运行五项单元测试。设置 `BCU_TEST_VSCODE=1` 后，额外两项集成测试分别验证三种语言，共启动六次隔离宿主。错误样本覆盖 JSON 缺值、TypeScript 类型不匹配、JavaScript 缺少表达式。干净样本包括一个静态检查应通过但执行时会抛出错误的 JavaScript 片段。此开关只控制测试，与 MCP 功能授权无关。

| 常见错误 | 处理 |
|---|---|
| `VSCODE_NOT_CONFIGURED`、`VSCODE_INSTALLATION_REQUIRED` | 检查服务环境变量与微软原版安装目录 |
| `SCHEMA_REFERENCES_DISABLED` | 提供不引用外部架构的 JSON 代码片段 |
| `HOST_BUSY` | 等待当前请求结束 |
| `LANGUAGE_UNAVAILABLE`、`PROBE_FAILED`、`DIAGNOSTICS_INCOMPLETE` | 检查相应内置语言服务及版本。不要将无结果解释为检查通过 |
| `ISOLATION_NOT_VERIFIED`、`INPUT_DESKTOP_CHANGED`、`ISOLATED_DIAGNOSTICS_UNAVAILABLE` | 检查 Windows 交互会话、临时目录及桌面权限。不要改用前台输入 |
