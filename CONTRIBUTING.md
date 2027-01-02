# 开发与验收

先阅读[执行边界](SECURITY.md)和[并发保护](docs/concurrency.md)。请使用自建样本复现问题，提交给仓库的样本中不包含个人路径、凭据、文档或软件清单。

## 修改一条适配路径

1. 在 `bcu` 中加入窄接口和严格参数校验。先考虑应用官方 API，再考虑现有窗口可验证的控件模式。读取与写入分开，禁止全局键鼠、焦点切换、任意窗口消息、进程注入和剪贴板中转。
2. 给程序路径、窗口与实际控件增加身份检查。配置缺失或规则冲突时拒绝。执行前核对预演时的状态，执行后回读真实结果。调用发出后无法确认时报告不确定，禁止重试。
3. 在 `live.py`、`support.py`、`strategy.py`、`server.py` 连接路由与预演。对于需要审查的控件增加独立规则，确保默认权限不变。
4. 至少覆盖错误目标、参数边界、状态变化、令牌重放、焦点变化和结果回读。请写明样本用的接口、哪些地方隔离模拟、真实程序中哪些行为仍不确定。

## 常规验证

从项目根目录运行。Python 环境按 [README](README.md) 准备，扩展测试还需要 Node.js。

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py -m unittest discover -s tests
node --test extensions/vscode/status.test.js
& $py scripts\build_vsix.py
& $py scripts\build_vsix.py --check
& $py -m pip wheel . --no-deps --wheel-dir dist
& $py scripts\check_publication.py
```

默认测试不应对真实用户窗口执行动作。`check_publication.py` 检查可达历史和暂存区的路径、已知敏感内容模式及非文本文件。它只报告类别与位置，仍需人工审阅。检查未提交修改前请先核对准备提交的文件列表。

## 显式开发样本

```powershell
& $py scripts\trial_upgrade.py --sample
& $py scripts\race_trials.py --rounds 3
$env:BCU_TEST_OWNER = '1'
$env:BCU_TEST_RICH = '1'
$env:BCU_TEST_EVERYTHING = '1'
& $py -m unittest discover -s tests -p 'test_owner*.py'
& $py -m unittest discover -s tests -p 'test_rich*.py'
& $py -m unittest discover -s tests -p 'test_everything*.py'
```

升级演练使用临时 CODEX_HOME，创建合成安装和离屏控件。并发演练让两个本地服务对同一测试框竞争一次性计划。Everything 集成测试使用独立模拟端点。打包版 Electron 和部分 Qt 测试还需要开发者另备指定版本运行时。参见[打包版验证](docs/chromium.md)和[Qt 路径](docs/thirdparty.md)。

测试前确认环境中没有非预期的 `BCU_TEST_*` 或 `BCU_LIVE_*` 开关。不要将开发用的测试开关写入日常插件配置。

Codex 的编辑和提交验证使用[本地 ProseMirror 表单](tests/composer-lab/README.md)，复测命令见[输入框说明](docs/codex-input.md)。表单阻止网络提交，只统计测试事件。不要把真实会话、对话 ID 或消息草稿放进测试。另见[指定播放器的合成会话](docs/media.md)和[区域检查的离屏样本](docs/panels.md)。
