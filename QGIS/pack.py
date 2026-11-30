"""Build a reproducible ZIP installable through the QGIS plugin manager."""
import re
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
PLUGIN = ROOT / "agrogrid_qgis"
FILES = ("__init__.py", "metadata.txt", "icon.svg", "geometry.py", "canvas.py", "plugin.py")


def build():
    metadata = (PLUGIN / "metadata.txt").read_text(encoding="utf-8")
    version = re.search(r"^version=(.+)$", metadata, re.MULTILINE).group(1)
    folder = ROOT / "dist"
    folder.mkdir(exist_ok=True)
    target = folder / f"agrogrid-qgis-{version}.zip"
    with ZipFile(target, "w", ZIP_DEFLATED, compresslevel=9) as archive:
        for filename in FILES:
            data = (PLUGIN / filename).read_bytes()
            if filename.endswith(".py"):
                compile(data, filename, "exec")
            entry = ZipInfo("agrogrid_qgis/" + filename, (2026, 11, 30, 0, 0, 0))
            entry.compress_type = ZIP_DEFLATED
            archive.writestr(entry, data, compresslevel=9)
    with ZipFile(target) as archive:
        assert archive.testzip() is None
        assert archive.namelist() == ["agrogrid_qgis/" + name for name in FILES]
        for name in FILES:
            assert archive.read("agrogrid_qgis/" + name) == (PLUGIN / name).read_bytes()
    print(target.name, target.stat().st_size, "bytes")


if __name__ == "__main__":
    build()
