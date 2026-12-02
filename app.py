"""
Main entry point for the French-to-Arabic Legal DOCX Translator desktop application.
"""

from __future__ import annotations

import sys


def main() -> int:
    try:
        from ui.main_window import run_app
    except ImportError as exc:
        print(
            "تعذر تشغيل الواجهة الرسومية بسبب نقص إحدى المكتبات المطلوبة.\n"
            "يرجى تثبيت المتطلبات أولاً عبر الأمر:\n"
            "pip install -r requirements.txt\n"
            f"التفاصيل: {exc}",
            file=sys.stderr,
        )
        return 1

    run_app()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
