"""Public application aliases and preferred routes. A match never authorizes writes."""
from __future__ import annotations

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Profile:
    key: str
    label: str
    family: str
    images: tuple[str, ...]
    names: tuple[str, ...] = ()
    media: bool = False


# Public program names only. Never generate this table from a user's inventory.
PROFILES = (
    Profile("explorer","File Explorer","explorer",("explorer",),("文件资源管理器","资源管理器")),
    Profile("browser","Edge / Chrome","browser",("msedge","chrome"),("Microsoft Edge","Google Chrome")),
    Profile("after_effects","After Effects","after_effects",("AfterFX",),("Adobe After Effects",)),
    Profile("photoshop","Photoshop","photoshop",("Photoshop",),("Adobe Photoshop",)),
    Profile("eagle","Eagle","eagle",("Eagle",)),
    Profile("vscode","Visual Studio Code","vscode",("Code",),("Microsoft Visual Studio Code","VS Code")),
    Profile("blender","Blender","blender",("blender",)),
    Profile("comfyui","ComfyUI","comfyui",("ComfyUI",)),
    Profile("excel","Excel","excel",("EXCEL",),("Microsoft Excel",)),
    Profile("word","Microsoft Word","office",("WINWORD",),("Word",)),
    Profile("onenote","Microsoft OneNote","office",("ONENOTE",),("OneNote",)),
    Profile("notepad","Windows Notepad","native",("notepad",),("记事本","Notepad","Microsoft.WindowsNotepad")),
    Profile("notepad++","Notepad++","notepad++",("notepad++",)),
    Profile("qq","QQ","packaged",("QQ",),("腾讯QQ",)),
    Profile("chatgpt","ChatGPT","packaged",("ChatGPT",),("OpenAI.ChatGPT",)),
    Profile("codex","Codex","packaged",("Codex",),("OpenAI.Codex",)),
    Profile("claude","Claude","packaged",("Claude",),("AnthropicPBC.Claude",)),
    Profile("discord","Discord","packaged",("Discord","DiscordPTB","DiscordCanary")),
    Profile("lmstudio","LM Studio","packaged",("LM Studio","lmstudio")),
    Profile("qoder","Qoder","packaged",("Qoder","Qoder CN","QoderCN"),("Qoder CN","Qoder CN IDE")),
    Profile("teams","Microsoft Teams","webview",("ms-teams","Teams"),("MSTeams",)),
    Profile("wechat","WeChat","custom",("WeChat","Weixin"),("微信","WeChat")),
    Profile("baidunetdisk","Baidu Netdisk","custom",("BaiduNetdisk",),("百度网盘","百度云管家")),
    Profile("quarkdrive","Quark Cloud Drive","custom",("QuarkCloudDrive","clouddrive_desktop_widget"),("夸克网盘",)),
    Profile("clashverge","Clash Verge","webview",("clash-verge",)),
    Profile("mipc","Xiaomi PC Manager","webview",("MiPcContinuity","MiPCManager"),("小米互联服务",)),
    Profile("everything","Everything","native",("Everything","Everything64")),
    Profile("idm","Internet Download Manager","native",("IDMan",),("IDM",)),
    Profile("bandizip","Bandizip","native",("Bandizip",)),
    Profile("filezilla","FileZilla","native",("FileZilla",)),
    Profile("potplayer","PotPlayer","custom",("PotPlayerMini","PotPlayerMini64"),("PotPlayer 64 bit",),True),
    Profile("cloudmusic","NetEase Cloud Music","mixed",("cloudmusic",),("网易云音乐",),True),
    Profile("qqlive","Tencent Video","mixed",("QQLive",),("腾讯视频",),True),
    Profile("bilibili","Bilibili","mixed",("bilibili",),("哔哩哔哩",),True),
    Profile("spotify","Spotify","packaged",("Spotify",),(),True),
    Profile("obs","OBS Studio","mixed",("obs64","obs32"),("OBS",)),
    Profile("pureref","PureRef","mixed",("PureRef",)),
    Profile("svp","SVP","mixed",("SVPManager",),("SVP 4 Pro","SVP 4")),
    Profile("pikpak","PikPak","mixed",("PikPak",)),
    Profile("steam","Steam","custom",("Steam","SteamWebHelper")),
    Profile("qbittorrent","qBittorrent","mixed",("qbittorrent",)),
    Profile("meeting","Tencent Meeting","mixed",("WeMeetApp","WeMeet"),("腾讯会议",)),
    Profile("acrobat","Adobe Acrobat","custom",("Acrobat","AcroRd32")),
    Profile("premiere","Premiere Pro","custom",("Adobe Premiere Pro",),("Adobe Premiere Pro",)),
    Profile("illustrator","Illustrator","custom",("Illustrator",),("Adobe Illustrator",)),
    Profile("audition","Audition","custom",("Adobe Audition",),("Adobe Audition",)),
    Profile("visualstudio","Visual Studio","mixed",("devenv",),("Visual Studio Community","Visual Studio Professional")),
)
BY_ID = {p.key:p for p in PROFILES}
EXTRA_FAMILIES = frozenset({"packaged","office","native","mixed","custom","webview"})
HELPER_CLASSES = frozenset({"Tao Thread Event Target","XiaomiPCManagerTray","ThumbnailDeviceHelperWnd",
                             "Chrome_MessageWindow","CEF-OSC-WIDGET","Internet Explorer_Hidden"})


def normalize(name):
    return re.sub(r"[ _-]+","",name.strip().casefold().removesuffix(".exe"))


def _aliases():
    out={}
    for profile in PROFILES:
        for key in (profile.key,profile.label,*profile.images,*profile.names):
            tag=normalize(key)
            if out.setdefault(tag,profile.key)!=profile.key:
                raise RuntimeError("Ambiguous catalog alias")
    return out


ALIASES=_aliases()
IMAGE_MAP={name.casefold():p.key for p in PROFILES for name in p.images}


def from_image(executable):
    # Match process names exactly. Human input aliases are never executable evidence.
    if not isinstance(executable,str) or not executable.casefold().endswith(".exe"):
        return None
    return BY_ID.get(IMAGE_MAP.get(executable[:-4].casefold()))


def _codex_product(pid):
    """True for Codex, False for confirmed ChatGPT and None for an unknown product."""
    try:
        import win32api
        from pathlib import PureWindowsPath
        from .control_native import _image
        path=_image(pid)
        if PureWindowsPath(path).name.casefold()!="chatgpt.exe" or path.startswith("\\\\"):
            return None
        products=set()
        for lang,page in win32api.GetFileVersionInfo(path,r"\VarFileInfo\Translation"):
            prop="\\StringFileInfo\\%04x%04x\\ProductName" % (lang,page)
            try:
                product=win32api.GetFileVersionInfo(path,prop).strip().casefold()
            except Exception:
                products.add("unknown")
                continue
            if product in ("codex","openai codex"):
                return True
            products.add(product)
        if products and products<={"chatgpt","openai chatgpt"}:
            return False
    except Exception:
        return None
    return None


def from_process(executable,pid):
    found=from_image(executable)
    if found and found.key=="chatgpt":
        product=_codex_product(pid) if type(pid) is int and pid>0 else None
        if product is None:
            return None
        if product:
            return BY_ID["codex"]
    return found


def browser_image(name):
    return {"msedge":"msedge.exe","edge":"msedge.exe","microsoftedge":"msedge.exe",
            "chrome":"chrome.exe","googlechrome":"chrome.exe"}.get(normalize(name))


def application_routes():
    names={
        "packaged": "Packaged desktop UI / verified Chromium controls",
        "office": "Document API or authorized file copy",
        "native": "Verified Win32 controls",
        "mixed": "Window-specific toolkit inspection",
        "custom": "Application API or scoped accessibility metadata",
        "webview": "WebView host inspection",
    }
    for p in PROFILES:
        if p.family not in EXTRA_FAMILIES:
            continue
        if p.key=="codex":
            yield p.key, {
                "mode":"profile","display_name":p.label,"family":p.family,
                "interface":"Codex main composer only / packaged Windows app",
                "probe":["bcu_codex_status"],"verify":["verified","independent_readback","outcome_unknown"],
                "generic_writes":False,"requires_unique_thread":True,"system_media_candidate":False,
                "steps":["绑定已打开的唯一对话和主输入框。编辑仅使用草稿预演。",
                         "本人明确要求发送指定正文时单独预演。忙碌时拒绝，结果不明时不重试。"],
            }
            continue
        yield p.key, {
            "mode":"profile","display_name":p.label,"family":p.family,
            "interface":names[p.family],"probe":["bcu_window_diagnose"],
            "verify":["verified","concurrency"],"system_media_candidate":p.media,
            "steps":["先绑定唯一窗口并只读核对控件。安装或运行状态不能授权写入。没有安全接口时停止。"],
        }


def backend(w,kind):
    """Conservative family used for window operations, not inferred product identity."""
    if kind=="unverified_host":
        return "inspect_only"
    if w.class_name in HELPER_CLASSES:
        return "helper"
    p=BY_ID.get(kind)
    if not p or p.family not in EXTRA_FAMILIES:
        return kind
    if kind=="codex" or p.family in ("office","webview"):
        return "inspect_only"
    if w.class_name.startswith("Chrome_WidgetWin_"):
        return "chromium" if p.family in ("packaged","mixed") else "inspect_only"
    if p.family in ("mixed","custom","native") and w.class_name.startswith("Qt6"):
        return "qt"
    if p.family in ("mixed","native") and w.class_name.startswith("HwndWrapper["):
        return "wpf"
    if p.family in ("custom","mixed"):
        return "owner_only"
    if p.family=="native":
        return "win32"
    return "inspect_only"
