"""Build or check the local, unsigned VS Code status extension without npm or network."""

import argparse
import hashlib
import io
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).absolute().parents[1]
SOURCE = ROOT / "extensions" / "vscode"
FILES = ("package.json", "extension.js", "status.js", "README.md")
VSIX = "http://schemas.microsoft.com/developer/vsx-schema/2011"
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
CODE = "Microsoft.VisualStudio.Code"


def xml(root):
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def manifest(package):
    root = ET.Element("PackageManifest", Version="2.0.0", xmlns=VSIX)
    meta = ET.SubElement(root, "Metadata")
    ET.SubElement(meta, "Identity", Language="en-US", Id=package["name"],
                  Version=package["version"], Publisher=package["publisher"])
    ET.SubElement(meta, "DisplayName").text = package["displayName"]
    ET.SubElement(meta, "Description").text = package["description"]
    ET.SubElement(meta, "Categories").text = "Other"
    properties = ET.SubElement(meta, "Properties")
    for name, value in {
        "Engine": package["engines"]["vscode"],
        "ExtensionKind": ",".join(package["extensionKind"]),
        "ExecutesCode": "true",
    }.items():
        ET.SubElement(properties, "Property", Id=CODE + "." + name, Value=value)
    ET.SubElement(ET.SubElement(root, "Installation"), "InstallationTarget", Id=CODE)
    ET.SubElement(root, "Dependencies")
    assets = ET.SubElement(root, "Assets")
    ET.SubElement(assets, "Asset", Type=CODE + ".Manifest", Path="extension/package.json",
                  Addressable="true")
    ET.SubElement(assets, "Asset", Type="Microsoft.VisualStudio.Services.Content.Details",
                  Path="extension/README.md", Addressable="true")
    return xml(root)


def content_types():
    root = ET.Element("Types", xmlns=TYPES)
    for extension, mime in {
        ".json": "application/json", ".js": "text/javascript",
        ".md": "text/markdown", ".vsixmanifest": "text/xml",
    }.items():
        ET.SubElement(root, "Default", Extension=extension, ContentType=mime)
    return xml(root)


def build():
    # A fixed allow-list excludes test files, local editor settings and credentials.
    entries = {"extension/" + name: (SOURCE / name).read_bytes() for name in FILES}
    package = json.loads(entries["extension/package.json"])
    if (package["name"] != "better-computer-use-status"
            or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", package["version"])
            or package["main"] != "./extension.js" or package.get("dependencies")):
        raise ValueError("Extension layout changed. Review the offline package allow-list.")
    entries["extension.vsixmanifest"] = manifest(package)
    entries["[Content_Types].xml"] = content_types()
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        for name, blob in sorted(entries.items()):
            item = ZipInfo(name)  # Stable timestamps, file order, attributes and bytes.
            item.create_system = 0
            archive.writestr(item, blob)
    return package["name"] + "-" + package["version"] + ".vsix", data.getvalue()


def verify(blob, expected):
    if blob != expected:
        raise ValueError("VSIX differs from the source build")
    with ZipFile(io.BytesIO(blob)) as archive:
        if archive.testzip() is not None:
            raise ValueError("VSIX failed CRC check")
        manifest_xml = ET.fromstring(archive.read("extension.vsixmanifest"))
        types = ET.fromstring(archive.read("[Content_Types].xml"))
        metadata = manifest_xml.find(f"{{{VSIX}}}Metadata/{{{VSIX}}}Identity")
        target = manifest_xml.find(f"{{{VSIX}}}Installation/{{{VSIX}}}InstallationTarget")
        package = json.loads(archive.read("extension/package.json"))
        if (metadata is None or metadata.get("Id") != package["name"]
                or metadata.get("Version") != package["version"]
                or metadata.get("Publisher") != package["publisher"]
                or target is None or target.get("Id") != CODE
                or types.tag != f"{{{TYPES}}}Types"):
            raise ValueError("Invalid VSIX metadata")
        assets = manifest_xml.findall(f"{{{VSIX}}}Assets/{{{VSIX}}}Asset")
        if not all(asset.get("Path") in archive.namelist() for asset in assets):
            raise ValueError("Missing VSIX asset")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Only verify an existing package")
    args = parser.parse_args()
    name, data = build()
    output = ROOT / "dist" / name
    if not args.check:
        output.parent.mkdir(exist_ok=True)
        stream = NamedTemporaryFile(dir=output.parent, delete=False)
        temp = Path(stream.name)
        try:
            with stream:
                stream.write(data)
            verify(temp.read_bytes(), data)
            temp.replace(output)
        finally:
            temp.unlink(missing_ok=True)
    verify(output.read_bytes(), data)
    print(f"{hashlib.sha256(data).hexdigest()}  dist/{name}")


if __name__ == "__main__":
    main()
