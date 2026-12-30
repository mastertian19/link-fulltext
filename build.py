#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""重新打包 链接全文提取.exe（Python 入口，避开 bat 中文编码坑）"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
ICON = ROOT / "assets" / "app_icon.ico"
dist = ROOT / "dist"
build = ROOT / "build"
spec = ROOT

icon_tmp = Path(tempfile.gettempdir()) / "lft_icon.ico"
shutil.copyfile(ICON, icon_tmp)

cmd = [
    sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile", "--windowed",
    "--icon", str(icon_tmp),
    "--name", "链接全文提取",
    "--collect-data", "trafilatura",
    "--collect-submodules", "websocket",
]
for m in ("torch", "transformers", "tensorflow", "keras", "pandas", "matplotlib",
          "sklearn", "cv2", "numpy", "IPython", "jupyter", "notebook"):
    cmd += ["--exclude-module", m]
cmd += ["--distpath", str(dist), "--workpath", str(build), "--specpath", str(spec), "link_gui.py"]

print("Running:", " ".join(cmd))
rc = subprocess.call(cmd, cwd=str(SRC))
sys.exit(rc)
