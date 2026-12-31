# Better Computer Use Status

这是一个本地 VS Code 状态扩展，使用 [VS Code Extension API](https://code.visualstudio.com/api/references/vscode-api)。默认关闭。它只向指定 JSON 文件发布统计信息，不修改工作区，不运行终端命令，也没有网络监听端口。

## 试用

在仓库根目录执行 `python scripts/build_vsix.py`，即可离线生成 `dist/better-computer-use-status-0.2.0.vsix`。再次执行 `python scripts/build_vsix.py --check` 会校验归档 CRC、元数据、资源路径和本地源码一致性。该包没有签名，也没有发布到扩展商店。构建过程不会安装扩展。如选择手动安装，可使用 VS Code 的 **Extensions: Install from VSIX** 并跳到第 2 步。也可以直接用开发宿主试用。

1. 在 VS Code 1.85 及以上版本单独打开本扩展目录。按 F5 启动 Extension Development Host。无需 npm 安装依赖。
2. 在新窗口打开一个可信的本地文件夹。命令面板运行 `BCU: Publish One Status Snapshot`，记下通知里显示的本地路径。
3. 在 Better Computer Use MCP 服务环境中设置 `BCU_VSCODE_SNAPSHOT`，值为上一步的完整文件路径。重启该 MCP 服务以加载环境变量。工作区变更后需重新核对路径。
4. 调用 `bcu_vscode_snapshot()`。仅当 `status` 为 `fresh` 时使用其中的数据。单次发布 5 分钟后过期。

需要连续跟踪时，运行 `BCU: Start Live Status for This Window` 并确认。扩展每 10 秒更新一次，读端在 30 秒未更新后停用这份数据。点击状态栏的 **BCU Live** 或运行 `BCU: Stop Sharing Status` 即可停止。关闭窗口通常会写入停止标记，异常退出则由有效期保护。切换回单次发布也会关闭定时更新。

## 数据范围

发布工作区文件夹数量、可见编辑器数量，以及当前编辑器的语言、行数、光标行列、未保存标记、按级别汇总的诊断数量。行列从 1 开始，列采用 VS Code 的 UTF-16 计数。没有活动编辑器时 `active` 为 `null`。不会写入源代码、选中文字、文档路径、工程名或诊断正文。

从 0.2.0 起，`workspace_diagnostics` 会按 error、warning、information、hint 统计工作区内本地文件的诊断条数和涉及文件数。`affected_files` 是有诊断的文件总数。同一个文件可能同时有错误和警告，因此各级别的文件数不能简单相加。BCU 返回的 `highest_severity` 表示目前最高的严重级别。`coverage` 固定为 `reported_only`，仅包括 VS Code 语言服务当前已经报告的问题，不扫描文件、不启动构建。零条报告不能代替运行测试。旧版 0.1.0 的快照仍可读取，对应工作区字段为 `null`。

文件保存在扩展的工作区存储目录。无文件夹窗口使用扩展全局存储目录下按进程区分的文件。过期表示 MCP 拒绝返回数据，不代表文件自动删除。请勿将路径设为公共共享目录。仅支持本地可信工作区。

在本目录执行 `node --test status.test.js` 可测试状态过滤、计时和停止逻辑。该命令使用模拟的 VS Code 接口。Windows 下另可在仓库根目录执行 `python scripts/check_vscode_install.py`，用正式 VS Code CLI 在独立临时目录安装并列出扩展，核对清单与脚本，结束后清理临时目录。该检查不会启动编辑器或修改日常扩展配置，不覆盖真实扩展宿主中的命令激活测试。非默认安装位置可附加 `--vscode "D:\Microsoft VS Code"`。
