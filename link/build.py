"""Builds cutline-link.pyz: one file that runs with any Python 3.9+. Same input, same bytes.

    python3 link/build.py path/to/cutline-link.pyz
"""
import io
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAIN = "import sys\nfrom cutline_link.__main__ import main\nsys.exit(main())\n"


def build(target: Path) -> None:
    # Written by hand instead of with zipapp, which stores file times and so gives new bytes every build.
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        files = {p.relative_to(HERE).as_posix(): p.read_bytes() for p in (HERE / "cutline_link").rglob("*")
                 if p.is_file() and "__pycache__" not in p.parts and not p.name.startswith(".")}
        for name, content in sorted({**files, "__main__.py": MAIN.encode()}.items()):
            info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3  # the same on Windows
            info.external_attr = 0o644 << 16
            z.writestr(info, content)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"#!/usr/bin/env python3\n" + data.getvalue())
    target.chmod(0o755)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 link/build.py path/to/cutline-link.pyz")
    build(Path(sys.argv[1]))
