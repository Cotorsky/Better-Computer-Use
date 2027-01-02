# 隔离编辑器样本

这个目录只供开发者复测。它构建一个本地 Electron 窗口，挂载官方 ProseMirror 编辑器和独立表单。页面不加载远程资源，表单阻止默认提交，模拟发送只增加内存计数并清空合成草稿。每次运行使用新的非输入桌面和临时用户目录，不需要打开任何日常客户端。

## 复测

在项目根目录准备已验证的 Electron 41 x64 运行时。测试复用 [固定运行时检查](../../scripts/probe_electron_stock.py)，路径为 `build/electron-lab/runtime/electron.exe`，SHA-256 必须为 `456cb634c74c746e6b9672ce691a91b7d4a7d6342083a4dfabe155f61d83f061`。只使用官方 Electron 发布文件。前置依赖安装到被 Git 忽略的开发目录，构建的 JS 不会进入发布包。

```powershell
npm.cmd install --prefix build/composer-pm --ignore-scripts --no-fund --no-audit --save-exact prosemirror-model@1.26.0 prosemirror-state@1.4.4 prosemirror-schema-basic@1.2.5 prosemirror-view@1.46.0 esbuild@0.28.2
$env:BCU_TEST_COMPOSER_LAB = '1'
$env:BCU_TEST_CODEX_INPUT = '1'
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p test_composer_lab.py -v
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_codex_input*.py' -v
```

普通测试只检查固定的页面结构、已知参数和输入范围。显式设置环境变量后，还会启动桌面样本。测试通过本机 COM 关闭自动设置焦点后调用 ValuePattern.SetValue。应用本身通过独立的事件日志记录 DOM、模型与焦点状态。未使用调试端口、预加载桥、剪贴板或系统键鼠输入。

针对后台 UIA 读回滞后，测试用的第一个读取器会强制报告原有文字。第二个只读进程首次比对时也模拟原稿，随后重新从真实的合成编辑器读取。实际应用模型照常更新。一个样本要求确认成功，另一个样本故意传入不匹配的摘要。两者都必须只写一次且不提交。该故障模拟没有配置到生产插件。

## 如何解释结果

- 测试中，普通 input 和 textarea 通过 input 事件更新模型。仅监听 input 的 contenteditable 在原生读回正确时依然可能保留旧模型。不能把任意网页上的 API 返回值视为编辑器已经接收。
- ProseMirror 对 DOM 变化产生正确的 transaction，样本同步检查 `state.doc.textContent`、段落结构、光标、应用草稿和发送计数。多行的硬换行通过 `doc.textBetween(0,doc.content.size,"\n","\n")` 核对，`doc.textContent` 本身不包含该叶节点的换行文本。
- 单个空段落在这些样本的三个 UIA 读取接口中均体现为一个换行字符，编辑器内部文档为空。其他产品不能依此推断空白。
- 分开验证当前逻辑焦点为编辑器、其他输入框或无输入框的情况。逻辑焦点测试不会激活操作系统窗口，不能替代真实交互桌面上的前台验证。原生调用可能改变目标内部光标位置。这里不尝试恢复或模拟用户按键。
- 仅在合成窗口内验证。这里没有证据表明操作任意应用时网页状态、附件、富文本、撤销历史或未发送草稿都能保持不变。

## 三个容易误判的边界

1. 非聚焦状态下，ProseMirror 内部选择可能仍为非空区间。样本中的内部选区从 6 到 10。UIA 聚焦时可以看到一个非折叠区间，未聚焦时只能看到零个区间。因此不能通过零个区间推断应用里没有选区。
2. 普通 CSS 会把多个空格折叠。对照组指定 white-space 为 pre-wrap 后，模型和 UIA 才均保留开头、结尾及连续空格。即使三个可访问性接口回读一致，也不能推断所有应用的空白处理相同。
3. 带粗体的段落在 UIA 中可以只表现为多个普通文本节点。合成负面对照中，使用纯字符串写入并保留原文前缀后，粗体从 [6,10) 扩张到 [6,17)。只读测试验证了 [GetAttributeValue](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomationtextrange-getattributevalue) 对混合字重不会给出单一整数；[FontWeight 对应的属性编号](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-textattribute-ids) 是 40007。不能仅凭文本节点的角色确认格式安全。
