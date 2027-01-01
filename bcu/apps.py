"""Application adapters and host handoffs. Discovery is always non-mutating."""

from copy import deepcopy

from . import catalog
from ._comfy import comfy_json
from ._vscode import vscode_snapshot

__all__ = ["app_route", "comfy_json", "vscode_snapshot"]

_ROUTES = {
    "wpf": {
        "mode":"verified_uia", "interface":"WPF native UIA",
        "probe":["bcu_wpf_capabilities"], "verify":["verified","foreground_changes_seen"],
        "steps":["仅处理命中规则的标准 TextBox、CheckBox、单选 ListBox 和列表滚动。窗口标识改变需要重新核对。"],
    },
    "notepad++": {
        "mode":"bound_window",
        "interface":"Notepad++ / Scintilla",
        "probe":["bcu_inspect_controls","bcu_editor_status"],
        "verify":["verified","before","after"],
        "steps":["只操作通过路径验证的单个 UTF-8 编辑区。仅在应用已安装且可信时启用。文本追加不切换输入法。"],
    },
    "qt": {
        "mode": "verified_uia_or_provider", "interface": "Qt UIA / PySide6 QtProvider",
        "probe": ["bcu_qt_capabilities"], "verify": ["verified","foreground_changes_seen"],
        "steps": ["原生 UIA 只使用关闭自动聚焦且命中精确规则的控件。一般按钮仍需应用侧主动接入。"],
    },
    "electron": {
        "mode": "verified_uia_or_provider", "interface": "Electron native UIA / local provider",
        "probe": ["bcu_electron_capabilities"], "verify": ["verified","foreground_changes_seen"],
        "steps": ["仅处理可核实的本地页面。原生 UIA 需精确规则，其他操作需应用主动登记，不注入脚本。"],
    },
    "explorer": {
        "mode": "bound_window",
        "interface": "Shell.Application / Shell view",
        "probe": ["bcu_explorer_status"],
        "verify": ["selected_count", "minimized", "foreground_changes_seen"],
        "steps": ["先枚举标签，多标签须指定交叉验证过的 tab_id。先读状态，再预演。刷新不得更换选择，选中需要明确指定目标。"],
    },
    "win32": {
        "mode": "bound_window",
        "interface": "Win32 native control",
        "probe": ["bcu_inspect_controls"],
        "verify": ["before", "after", "verified"],
        "steps": ["通过控件类型和规则验证后，按需预演原生文本追加、列表或下拉选择、复选框、刷新或滚动。"],
    },
    "eagle": {
        "mode": "host_handoff",
        "interface": "Eagle MCP",
        "probe": ["get_app_info"],
        "verify": ["item_get", "folder_get"],
        "steps": ["使用已连接的 Eagle MCP。先确认应用状态，按授权范围操作素材，回读精确项目 ID。"],
    },
    "after_effects": {
        "mode": "host_handoff",
        "interface": "AfterEffectsMCP",
        "probe": ["ae_project_info", "ae_list_items"],
        "verify": ["ae_render_frame", "ae_review_motion", "ae_proof"],
        "steps": [
            "确认已有 MCP 已连接，读取工程和合成 ID，核对目标图层。",
            "使用宿主提供的专用图层或关键帧工具。每次视觉改动后检查渲染帧。",
            "涉及时间变化时复查运动，完成前检查合成。未授权时不覆盖工程。",
        ],
    },
    "photoshop": {
        "mode": "host_handoff",
        "interface": "Photoshop MCP",
        "probe": ["photoshop_ping", "photoshop_list_documents", "photoshop_get_document_info", "photoshop_get_layers"],
        "verify": ["photoshop_get_document_info", "photoshop_get_preview"],
        "steps": [
            "通过宿主现有 MCP 核对文档 ID、图层和画布。",
            "优先指定文档和图层 ID。若操作要求激活窗口或弹出对话框，停在预览阶段。",
            "再次检查文档与预览，只有明确授权才写入原文件。",
        ],
    },
    "browser": {
        "mode": "host_handoff",
        "interface": "existing_browser_extension",
        "probe": ["cua.listTabs", "cua.getTab"],
        "verify": ["tab DOM or accessibility snapshot"],
        "steps": [
            "使用宿主已连接的浏览器扩展，按浏览器、标签页 ID 和目标网址确认范围。",
            "在该标签页内按角色、名称或 DOM 定位操作。避免激活用户正在使用的窗口。",
            "复查网址及目标元素状态，遇到需要人工接管的步骤时停止。",
        ],
    },
    "vscode": {
        "mode": "local_read_only",
        "interface": "VS Code Extension API",
        "probe": ["bcu_vscode_snapshot", "bcu_vscode_diagnostics"],
        "verify": ["status", "age_seconds", "expires_in_seconds", "workspace_diagnostics"],
        "steps": [
            "仅使用用户手动发布的编辑器摘要。BCU_VSCODE_SNAPSHOT 指向全局存储中的 status.json。",
            "只读取有效快照，核对 active 和 workspace_diagnostics。计数仅涵盖编辑器已报告的问题。",
            "此扩展不读取正文、不执行命令、不改动编辑器。",
        ],
    },
    "comfyui": {
        "mode": "local_copy_only",
        "interface": "ComfyUI settings or workflow JSON",
        "probe": ["bcu_comfy_json"],
        "verify": ["source_sha256", "output_sha256", "changed_paths"],
        "steps": [
            "限定 BCU_COMFY_ROOT。用空 changes 查看当前文件可修改字段及源摘要。",
            "通过 JSON Pointer 指定已有标量。先预览，再带源摘要另存为同目录新 JSON。",
            "复核摘要和变更路径。工具不会加载配置、排队执行工作流或覆盖源文件。",
        ],
    },
    "excel": {
        "mode": "local_new_file_only",
        "interface": "Excel COM",
        "probe": ["bcu_excel_create"],
        "verify": ["verified", "foreground_changes_seen", "output_sha256"],
        "steps": [
            "先传入二维纯值数组进行预览。授权后使用 data_sha256 作为 expected_sha256，在 BCU_EXCEL_ROOT 下新建 .xlsx。",
            "不接受公式、不接管当前 Excel、不修改已有工作簿。回读失败时不发布文件。"
        ],
    },
    "blender": {
        "mode": "local_copy_only",
        "interface": "Blender Python API (bpy)",
        "probe": ["bcu_blender_inspect", "bcu_blender_location"],
        "live_project": {"mode": "host_handoff", "probe": ["bpy.data.scenes", "bpy.data.objects"]},
        "verify": ["bpy.data.objects.get", "rendered preview"],
        "steps": [
            "离线检查时设置 BCU_BLENDER_EXE 和 BCU_BLENDER_ROOT，仅传入目录中的 .blend 文件名。",
            "移动对象时先预览本地坐标，再用源文件摘要另存为新的 .blend 文件并验证。",
            "磁盘摘要不含未保存的编辑。当前工程须交给已授权的 Blender 集成读取。",
            "优先使用 bpy.data 和对象属性，避免依赖前台区域、选择状态的操作。",
            "复查对象数据或渲染预览，另存结果前确认目标。BCU 不执行任意 Python。",
        ],
    },
}

_ROUTES.update(catalog.application_routes())
_ALIASES = {
    **catalog.ALIASES,
    "afterfx": "after_effects", "explorer": "explorer", "资源管理器": "explorer", "pyside6":"qt",
    "notepadplusplus":"notepad++","npp":"notepad++",
    "文件资源管理器": "explorer", "chrome": "browser",
    "ae": "after_effects", "aftereffects": "after_effects", "adobeaftereffects": "after_effects",
    "ps": "photoshop", "adobephotoshop": "photoshop",
    "edge": "browser", "msedge": "browser",
    "code": "vscode", "visualstudiocode": "vscode", "comfy": "comfyui",
}


def app_route(app: str) -> dict:
    """Describe preferred interfaces without contacting, activating or launching apps."""
    if not isinstance(app, str):
        raise ValueError("app must be a string")
    key = catalog.normalize(app)
    key = _ALIASES.get(key, key)
    if key == "all":
        return {"routes": [app_route(name) for name in _ROUTES]}
    if key not in _ROUTES:
        raise ValueError("Unsupported app. Use all to list routes.")
    return {
        "app": key,
        "availability": "not_checked",
        "foreground_fallback": False,
        **deepcopy(_ROUTES[key]),
    }
