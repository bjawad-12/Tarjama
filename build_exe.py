"""
Build helper script to package the application into a standalone Windows .exe via PyInstaller.

Usage:
    python build_exe.py
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
    project_root = Path(__file__).resolve().parent
    entry_script = project_root / "app.py"
    data_dir = project_root / "data"

    if not entry_script.exists():
        print("خطأ: ملف app.py غير موجود في المجلد الرئيسي.")
        return 1

    # PyInstaller uses ';' on Windows and ':' on Linux/macOS for --add-data
    sep = ";" if os.name == "nt" else ":"
    add_data_arg = f"{data_dir}{sep}data"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "LegalDocxTranslator",
        "--add-data",
        add_data_arg,
        "--collect-all",
        "customtkinter",
        "--hidden-import",
        "sqlite3",
        "--hidden-import",
        "lxml.etree",
        "--hidden-import",
        "google.genai",
        str(entry_script),
    ]

    print("جاري بناء الملف التنفيذي المستقل عبر PyInstaller...")
    print("الأمر المنفّذ:")
    print(" ".join(cmd))

    result = subprocess.run(cmd, cwd=str(project_root))
    if result.returncode == 0:
        exe_name = "LegalDocxTranslator.exe" if os.name == "nt" else "LegalDocxTranslator"
        print(f"\nتم البناء بنجاح! ستجد الملف داخل مجلد: {project_root / 'dist' / exe_name}")
    else:
        print("\nفشل بناء الملف التنفيذي. تأكد من تثبيت PyInstaller وجميع الحزم عبر requirements.txt.")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
