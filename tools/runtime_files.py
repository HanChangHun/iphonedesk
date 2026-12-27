"""Allowlisted runtime files for the Windows installer and the offline development build."""

import shutil
from email.parser import BytesParser
from pathlib import PurePosixPath
from zipfile import ZipFile

SKIP_DIRS = {
    "__pycache__",
    "test",
    "tests",
    "test_data",
    "demos",
    "demo",
    "examples",
    "gifs",
    "overrides",
    "benchmarks",
    "selftest",
    "bench",
    "samples",
    ".github",
}
QT_MODULES = {"Core", "Widgets", "Gui", "Test", "Network", "Svg", "OpenGL", "OpenGLWidgets"}
QT_PLUGINS = {
    "platforms/qwindows.dll",
    "platforms/qoffscreen.dll",
    "imageformats/qico.dll",
    "imageformats/qjpeg.dll",
    "imageformats/qgif.dll",
    "imageformats/qwebp.dll",
    "imageformats/qsvg.dll",
    "iconengines/qsvgicon.dll",
    "styles/qmodernwindowsstyle.dll",
}


def include_file(p):
    if (
        not p.parts
        or any(part in ("..", ".") or ":" in part or "\\" in part for part in p.parts)
        or p.is_absolute()
    ):
        raise ValueError("Invalid wheel path")
    if p.parts[0].endswith(".dist-info"):
        return True
    if p.parts[0].endswith(".data"):
        if p.parts[1] not in {"scripts", "data"}:
            raise ValueError("Inspect new wheel layout")
        return False
    if any(part.casefold() in SKIP_DIRS for part in p.parts[:-1]):
        return False
    if p.suffix.lower() in {".pth", ".pyc", ".pyo", ".pyi", ".exe", ".cmd", ".bat", ".lnk", ".pdb", ".ps1"}:
        return False
    # pymobiledevice3 needs Pillow's Image API, but neither build needs ImageMath (CVE-2026-137940).
    if p.parts[0] == "PIL" and (p.name == "ImageMath.py" or p.name.startswith("_imagingmath.")):
        return False
    if p.parts[0] == "PySide6":
        if len(p.parts) == 2:
            if p.name.startswith("Qt6") and p.suffix == ".dll":
                return p.stem[3:] in QT_MODULES
            if p.name.startswith("Qt") and p.suffix == ".pyd":
                return p.stem[2:] in QT_MODULES
            return p.suffix in {".dll", ".py"} and p.name not in {"opengl32sw.dll", "pyside6qml.abi3.dll"}
        return p.parts[1] == "plugins" and "/".join(p.parts[2:]) in QT_PLUGINS
    return True


def packages(wheels, site):
    licenses = []
    seen = set()
    for wheel in wheels:
        with ZipFile(wheel) as archive:
            (meta,) = [n for n in archive.namelist() if n.endswith(".dist-info/METADATA")]
            info = BytesParser().parsebytes(archive.read(meta), headersonly=True)
            terms = info.get("License-Expression") or info.get("License") or "See project metadata"
            terms = " ".join(terms.split())[:140]
            licenses.append(f"{info['Name']} {info['Version']}   {terms}\n  {meta.split('/')[0]}")
            for entry in archive.infolist():
                p = PurePosixPath(entry.filename)
                if entry.is_dir() or not include_file(p):
                    continue
                target = site / p
                if target in seen or not target.resolve().is_relative_to(site):
                    raise ValueError(f"Unexpected package path {p}")
                seen.add(target)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
    return licenses
