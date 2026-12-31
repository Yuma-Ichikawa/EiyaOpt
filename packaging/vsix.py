"""Build the VS Code extension: dist/eiyaopt-vscode-VERSION.vsix. No Node.js needed."""

import json
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "plugins/vscode"
TYPES = {
    ".json": "application/json", ".js": "application/javascript", ".md": "text/markdown",
    ".png": "image/png", ".txt": "text/plain", ".vsixmanifest": "text/xml",
}  # fmt: skip


def _manifest(p: dict) -> str:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
  <Metadata>
    <Identity Language="en-US" Id="{p["name"]}" Version="{p["version"]}" Publisher="{p["publisher"]}"/>
    <DisplayName>{escape(p["displayName"])}</DisplayName>
    <Description xml:space="preserve">{escape(p["description"])}</Description>
    <Tags>{escape(",".join(p["keywords"]))}</Tags>
    <Categories>{escape(",".join(p["categories"]))}</Categories>
    <License>extension/LICENSE.txt</License>
    <Icon>extension/icon.png</Icon>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{escape(p["engines"]["vscode"])}"/>
      <Property Id="Microsoft.VisualStudio.Services.Links.Source" Value="{p["repository"]["url"]}"/>
    </Properties>
  </Metadata>
  <Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Content.License" Path="extension/LICENSE.txt" Addressable="true"/>
    <Asset Type="Microsoft.VisualStudio.Services.Icons.Default" Path="extension/icon.png" Addressable="true"/>
  </Assets>
</PackageManifest>
"""


def main(folder: Path = ROOT / "dist") -> Path:
    scope: dict = {}
    exec((ROOT / "src/eiyaopt/_version.py").read_text(encoding="utf8"), scope)  # noqa: S102
    package = json.loads((SOURCE / "package.json").read_text(encoding="utf8"))
    package["version"] = scope["__version__"]
    types = "".join(
        f'<Default Extension="{k}" ContentType="{v}"/>' for k, v in sorted(TYPES.items())
    )
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"eiyaopt-vscode-{package['version']}.vsix"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="utf-8"?><Types xmlns='
            f'"http://schemas.openxmlformats.org/package/2006/content-types">{types}</Types>',
        )
        z.writestr("extension.vsixmanifest", _manifest(package))
        z.writestr("extension/package.json", json.dumps(package, indent=2, ensure_ascii=False))
        z.write(ROOT / "LICENSE", "extension/LICENSE.txt")
        for path in sorted(SOURCE.rglob("*")):
            name = path.relative_to(SOURCE).as_posix()
            if path.is_file() and name != "package.json" and not name.startswith("test/"):
                z.write(path, f"extension/{name}")
    return target


if __name__ == "__main__":
    print(main(*(Path(x) for x in sys.argv[1:2])))
