"""Verify a local VSIX in an isolated, disposable VS Code CLI profile on Windows."""

import argparse
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from build_vsix import build, verify


def find_vscode():
    # PATH often contains other editors' code.cmd first.
    candidates = [
        Path(os.environ[variable]) / subfolder / "Microsoft VS Code"
        for variable, subfolder in [("LOCALAPPDATA", "Programs"), ("ProgramFiles", "")]
        if variable in os.environ
    ]
    for folder in candidates:
        if (folder / "Code.exe").is_file():
            return folder
    raise RuntimeError("Specify the Microsoft VS Code directory with --vscode")


def check(vscode, artifact, test_host=False):
    exe = vscode / "Code.exe"
    if not exe.is_file() or (vscode / "data").exists():
        raise RuntimeError("Expected a non-portable Microsoft VS Code installation")
    candidates = [vscode / "resources" / "app" / "out" / "cli.js"]
    candidates.extend(vscode.glob("*/resources/app/out/cli.js"))
    cli = max((path for path in candidates if path.is_file()),
              key=lambda path: path.stat().st_mtime)
    product = json.loads((cli.parents[1] / "product.json").read_bytes())
    if product["nameLong"] != "Visual Studio Code":
        raise RuntimeError("Expected Microsoft Visual Studio Code")
    with ZipFile(artifact) as archive:
        expected = json.loads(archive.read("extension/package.json"))
    identifier = expected["publisher"] + "." + expected["name"]

    with TemporaryDirectory(prefix="bcu-vscode-") as temp:
        root = Path(temp)
        extensions = root / "extensions"
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
            ("VSCODE_", "ELECTRON_", "NODE_OPTIONS", "NODE_PATH"))}
        for key in ("USERPROFILE", "HOME", "LOCALAPPDATA", "APPDATA", "TEMP", "TMP"):
            env[key] = temp
        env["ELECTRON_RUN_AS_NODE"] = "1"

        def run(*args):
            result = subprocess.run(
                [exe, cli, "--user-data-dir", root / "profile", "--extensions-dir", extensions,
                 "--disable-telemetry", "--disable-updates", *args],
                cwd=temp, env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=60,
                creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:
                message = (result.stderr or result.stdout).decode("utf-8", errors="replace")
                raise RuntimeError(message.replace(temp, "<temporary profile>")[:500])
            return result.stdout.decode("utf-8", errors="replace").strip().splitlines()

        version = run("--version")[0]
        if run("--list-extensions"):
            raise RuntimeError("Expected an empty temporary profile")
        run("--install-extension", artifact)
        installed = run("--list-extensions", "--show-versions")
        if installed != [identifier + "@" + expected["version"]]:
            raise RuntimeError("Unexpected extension list")
        folders = [p for p in extensions.iterdir() if p.is_dir() and p.name.startswith(identifier)]
        if len(folders) != 1:
            raise RuntimeError("Expected exactly one matching installed extension")
        folder = folders[0]
        package = json.loads((folder / "package.json").read_bytes())
        for field in ("name", "publisher", "version", "main", "engines", "contributes"):
            if package[field] != expected[field]:
                raise RuntimeError("Installed manifest differs from package")
        with ZipFile(artifact) as archive:
            for filename in ("extension.js", "status.js"):
                if (folder / filename).read_bytes() != archive.read("extension/" + filename):
                    raise RuntimeError("Installed code differs from package")
        print("VS Code", version, "installed and listed", installed[0], "in a disposable profile")
        if test_host:
            from vscode_host_fixture import test_in_private_desktop
            test_in_private_desktop(exe, root, env)
        else:
            print("Manifest and code verified. Editor UI and live extension host were not launched.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vscode", type=Path, help="Microsoft VS Code installation directory")
    parser.add_argument("--test-host", action="store_true",
                        help="Run extension tests on a separate, undisplayed Win32 desktop")
    args = parser.parse_args()
    name, data = build()
    artifact = Path(__file__).absolute().parents[1] / "dist" / name
    verify(artifact.read_bytes(), data)
    check(args.vscode or find_vscode(), artifact, args.test_host)
