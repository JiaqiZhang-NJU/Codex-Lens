"""Build one executable from this tree. Run in a dedicated venv on Windows."""

from pathlib import Path
import subprocess
import sys

here = Path(__file__).resolve().parent
dest = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else here / "dist"
subprocess.run(
    [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--noupx",
        "--name",
        "CodexLens",
        "--icon",
        str(here / "app.ico"),
        "--distpath",
        str(dest),
        "--workpath",
        str(here / ".build" / "objects"),
        "--specpath",
        str(here / ".build"),
        "--add-data",
        str(here / "web") + ":web",
        "--add-data",
        str(here / "app.ico") + ":.",
        "--hidden-import",
        "zstandard.backend_c",
        "--log-level",
        "WARN",
        str(here / "app.py"),
    ],
    cwd=here,
    check=True,
)
