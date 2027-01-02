<p align="center"><img src="plugin/assets/mark.svg" width="80" height="80" alt="Better Computer Use"></p>

# Better Computer Use for Windows

**Keep using the foreground app while Codex works on a verified background target.** [中文说明](README.md)

BCU is a local Codex plugin with a skill, a stdio MCP server and a small task workbench. It prefers the application's own API. For a supported window it binds a specific instance, checks a control, previews one operation and verifies the result. It does not move the system pointer, send global keystrokes, change the clipboard, or require a virtual machine.

## Install

Use PowerShell on an interactive Windows desktop with Python 3.11+, Git and a Codex CLI with `codex plugin`. The release was tested on Windows 11 x64 with Python 3.13. Use a dedicated environment.

```powershell
git clone https://github.com/Cotorsky/Better-Computer-Use.git
Set-Location Better-Computer-Use
python -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install .
& $py scripts\install_plugin.py
```

The last command previews the policy. Review it, then install and check discovery.

```powershell
& $py scripts\install_plugin.py --apply
& $py scripts\check_plugin.py
& $py -I scripts\check_policy.py
```

A new installation starts with screenshots and window/system writes disabled. An upgrade keeps existing grants. The local plugin includes private dependencies and uses the machine's base Python interpreter. The VS Code status extension is optional and only publishes manually. Do not add a second standalone MCP entry. Existing conversations may retain an older tool list.

Try asking Codex to “inspect the controls in the specified background window without screenshots or changes, then explain which operations are candidates.”

## What is supported

Version 1.1 adds a [dedicated Codex composer](docs/codex-input.md), [anonymous panel inspection](docs/panels.md) for 21 desktop products and [player-specific controls](docs/media.md). All new window grants are opt-in. The plugin exposes 47 MCP tools.

| Task | Available route and scope |
| --- | --- |
| Discover applications | On-demand catalog matches, window and tray counts, UI Automation pattern summaries. No command lines or document text in inventory results |
| Edit an open Codex draft | Bind a Windows Store app window and match a unique local thread ID and title. Fill an empty composer, append, replace or remove one known phrase. Keep the app in its existing position |
| Submit an exact Codex draft | Requires a separate grant and an explicit send request specifying the conversation and full text. Reject busy, focused and ambiguous targets. No queueing or retries. Submission tested on an offline fixture only. A cleared editor cannot prove delivery |
| Type Chinese | Direct Unicode append in compatible controls, without changing the keyboard layout or IME. Never submit a form as a side effect of typing |
| Work with formatted text | Bound RichEdit ranges, exact phrase matching with a dedicated rule, verified selection and formatting-preserving append. Does not automate a live Word document |
| Scroll and select | Standard Win32 controls, verified WinForms wrappers, reviewed owner-drawn lists, report rows, loaded tree branches and specific UIA viewports |
| Qt, WPF, packaged Electron | Tested controls only. UIA automatic focus is disabled. Application-specific rules and verified state transitions remain necessary. Electron selection is limited to an audited fixture |
| Browser, Adobe and Eagle | Route to a separately configured browser extension or dedicated connector, then recheck the exact tab or document |
| Files and diagnostics | Excel value-only new workbooks, Blender and ComfyUI copies, PSD/PSB metadata and isolated VS Code checks |
| Sound and playback | Match the exact audio session or player. The plugin never substitutes an unrelated player or system volume for a missing target |
| Everything | Optional count-first filename search against a trusted existing process. Transport tested with a synthetic endpoint |

## Enable a narrow policy

For example, this policy replaces the entire window action list with standard scrolling. All unspecified settings remain unchanged.

```powershell
& $py scripts\install_plugin.py --policy examples\scroll-only.json
& $py scripts\install_plugin.py --policy examples\scroll-only.json --apply
```

A product match or a UIA pattern does not grant permission. Additional rule files start empty. Application bindings expire. Window plans last 30 seconds and system plans 60 seconds. Plans are single-use. If the application takes focus, the target changes, or an outcome is uncertain, stop and check state before taking any further action.

## Validate

```powershell
& $py -m unittest discover -s tests
node --test extensions/vscode/status.test.js
& $py scripts\trial_upgrade.py --sample
```

The last command uses temporary Codex homes and an off-screen fixture. It exercises rollback and single-window captures locally. Actual application behavior varies. A control can change internal focus without bringing the native window to the foreground. Custom canvases, games, elevated processes and protected desktops have no generic solution here.

[Installation and rollback](docs/plugin.md) · [Support matrix](docs/support.md) · [Evidence](docs/validation.md) · [Security boundaries](SECURITY.md) · [Contributing](CONTRIBUTING.md)
