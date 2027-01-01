# Better Computer Use Status 0.4.0

这是仅手动发布的 VS Code 扩展。默认不共享内容。没有定时刷新、网络监听、自动发布或编辑器事件订阅。

在受信任的本地工作区，通过命令面板运行 **BCU: Publish One Status Snapshot**。一次发布在五分钟内有效，换到其他窗口不会自动更新。发布后可用 **BCU: Stop Sharing Status** 写入停止标记，立即撤回。新发布替换同一配置下的上一份摘要。过期后 MCP 拒绝使用旧数据，磁盘记录仍在，直到撤回或替换。

包含编辑器数量、当前语言、光标行列、行数、未保存标志、问题数及涉及文件数。排除正文、路径、选中文字和诊断消息。数据仅基于编辑器已报告的诊断。列使用 UTF-16 计数。

默认配置的文件位于 Code 用户数据下的 User/globalStorage/better-computer-use.better-computer-use-status/status.json。设置 BCU_VSCODE_SNAPSHOT 指向该文件。不同 VS Code 配置可能使用不同目录。支持在仓库中用 python scripts/build_vsix.py 离线打包，python scripts/check_vscode_install.py --test-host 在独立临时配置下验证安装和发布。包未签名，未在商店发布。
