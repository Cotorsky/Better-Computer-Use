# Qt 和 Electron 协作适配

本页的 widget.* 适配需要应用作者主动接入。优先使用已有专用接口。没有接收器时另看 [Qt 原生](thirdparty.md) 和 [Electron 原生](electron-stock.md)。早期默认 UIA 客户端在 Qt 样本上发生过前台激活，未开放这条路径。当前原生方案需要关闭客户端自动设焦、独立规则和执行前后检查。

## 交互模型

应用端选择允许操作的控件，并在本地建立与 PID 和窗口句柄绑定的命名管道。客户端同时核对系统报告的进程、可执行文件路径、窗口类、动作、控件名和管道服务端 PID。应用端验证私有令牌。双方必须都配置了相同的规则。预演后最多 30 秒内才能使用一次，提交前复查目标状态。应用的业务事件仍可能产生副作用，接入者只应登记不涉及发送、支付、文件覆盖或敏感信息的控件。

- Qt 端通过 bcu/qt_provider.py 接入 PySide6。给 QtProvider 传入顶层窗口、私有令牌和组件映射并保持实例存活。示例见 [Qt 样本](../tests/_qt_sample.py)。不要登记密码框、带校验器的输入或会弹出窗口的控件。
- Electron 端使用 [主进程适配器](../providers/electron/main.cjs) 和 [预加载脚本](../providers/electron/preload.cjs)。仅针对明确允许的本地 file 页面，保持 contextIsolation 和 sandbox 开启，nodeIntegration 关闭。预先用 data-bcu 标记可用元素。示例见 [测试页面](../tests/electron-fixture/index.html)。页面导航会解除绑定。
- 点击按钮的样本以独立计数器加一为验收条件。未提供此类回读机制的按钮无法执行。列表项目以 0 为起点，滚动每次最多 10 个单位。绝对位置、文字输入和选择在应用内部处理。

BCU_WIDGET_RULES 指向本机私有 JSON 文件，初始为空。示例中的占位符不能直接运行。私有令牌由应用和本机规则文件通过可信的本地渠道配置，使用 32 个随机字节的 64 位十六进制表示。不得发到聊天、日志或 Git。不要为共享解释器或任意第三方软件配置宽泛规则。

```json
{
  "apps": [{
    "exe": "C:\\Program Files\\Example\\Example.exe",
    "class": "<精确窗口类>",
    "token": "<仅本地配置>",
    "widgets": {
      "edit": ["widget.append"],
      "list": ["widget.select", "widget.scroll"],
      "check": ["widget.check"],
      "button": ["widget.invoke"]
    }
  }]
}
```

## 复现

在 Windows 项目根目录将 PySide6-Essentials 放入 build/qt-runtime，或将核验过的官方 Electron Windows x64 运行时解压到 build/electron-lab/runtime。测试设备使用 Qt 6.12.1、Electron 41.0.0。这些依赖只用于测试，日常 MCP 不安装 Qt 或 Electron。

```powershell
$env:BCU_TEST_QT = "1"
$env:BCU_TEST_ELECTRON = "1"
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_widgets.py -v
```

样本先创建独立窗口，随后才绑定，通过一次性计划逐一执行和复核。未接入的第三方应用只能走其他已验证接口。辅助功能树可识别某个按钮并不能证明它可以安全点击。
