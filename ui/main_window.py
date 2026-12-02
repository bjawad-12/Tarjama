"""
Clean Arabic Desktop GUI built with CustomTkinter for a non-technical print shop operator.
"""

from __future__ import annotations

import os
import platform
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable, Dict, Optional

import customtkinter as ctk

from core.config_manager import AppSettings, ConfigManager
from core.docx_handler import (
    DocxProcessingError,
    DocxTranslationReport,
    TranslationCancelledError,
    translate_docx_file,
)
from core.glossary_tm import GlossaryAndTMManager
from core.translator_engine import GeminiLegalReviewer, TranslatorEngine

ctk.set_appearance_mode("light")
ctk.set_default_color_theme("blue")

# Visual Palette
BG_APP = "#F3F5F8"
BG_CARD = "#FFFFFF"
BORDER_CARD = "#DCE2EB"
PRIMARY_NAVY = "#1E3A5F"
PRIMARY_HOVER = "#162C49"
SECONDARY_SLATE = "#E6ECF3"
SECONDARY_HOVER = "#D5DFEB"
TEXT_PRIMARY = "#182230"
TEXT_MUTED = "#526071"
SUCCESS_GREEN = "#166534"
SUCCESS_BG = "#ECFDF3"
WARNING_AMBER = "#92400E"
WARNING_BG = "#FFFBEB"
ERROR_RED = "#991B1B"
ERROR_BG = "#FEF2F2"

FONT_FAMILY = "Segoe UI" if platform.system() == "Windows" else "Arial"


def open_folder_in_explorer(file_path: Path) -> None:
    """Open the containing folder on Windows using os.startfile with safe cross-platform fallback."""
    target = file_path.resolve()
    folder = target.parent if target.parent.exists() else target
    system = platform.system()
    try:
        if system == "Windows":
            if hasattr(os, "startfile"):
                os.startfile(str(folder))  # type: ignore[attr-defined]
            elif target.exists():
                subprocess.Popen(["explorer", "/select,", str(target)])
            else:
                subprocess.Popen(["explorer", str(folder)])
        elif system == "Darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])
    except Exception:
        pass


class AddTermDialog(ctk.CTkToplevel):
    """Dialog allowing the operator to add a French -> Arabic legal term to the local glossary."""

    def __init__(
        self,
        parent: ctk.CTk,
        glossary_tm: GlossaryAndTMManager,
        current_branch_id: str,
        on_saved_callback: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(parent)
        self.glossary_tm = glossary_tm
        self.on_saved_callback = on_saved_callback

        self.title("إضافة مصطلح قانوني جديد")
        self.geometry("500x370")
        self.resizable(False, False)
        self.configure(fg_color=BG_APP)
        self.transient(parent)
        self.grab_set()

        branches = self.glossary_tm.get_branches()
        self._name_to_id: Dict[str, str] = {name: bid for bid, name in branches}
        branch_names = [name for _, name in branches]
        default_name = self.glossary_tm.get_branch_name(current_branch_id)
        if default_name not in branch_names and branch_names:
            default_name = branch_names[0]

        card = ctk.CTkFrame(
            self,
            fg_color=BG_CARD,
            corner_radius=12,
            border_width=1,
            border_color=BORDER_CARD,
        )
        card.pack(fill="both", expand=True, padx=18, pady=18)

        ctk.CTkLabel(
            card,
            text="إضافة مصطلح جديد إلى القاموس المحلي",
            font=(FONT_FAMILY, 16, "bold"),
            text_color=PRIMARY_NAVY,
            anchor="e",
        ).pack(fill="x", padx=20, pady=(18, 12))

        ctk.CTkLabel(
            card,
            text="التخصص القانوني:",
            font=(FONT_FAMILY, 13, "bold"),
            text_color=TEXT_PRIMARY,
            anchor="e",
        ).pack(fill="x", padx=20, pady=(4, 4))

        self.branch_var = ctk.StringVar(value=default_name)
        self.branch_menu = ctk.CTkOptionMenu(
            card,
            values=branch_names,
            variable=self.branch_var,
            font=(FONT_FAMILY, 13),
            dropdown_font=(FONT_FAMILY, 13),
            fg_color=SECONDARY_SLATE,
            button_color=PRIMARY_NAVY,
            button_hover_color=PRIMARY_HOVER,
            text_color=TEXT_PRIMARY,
            height=36,
        )
        self.branch_menu.pack(fill="x", padx=20, pady=(0, 12))

        ctk.CTkLabel(
            card,
            text="المصطلح بالفرنسية:",
            font=(FONT_FAMILY, 13, "bold"),
            text_color=TEXT_PRIMARY,
            anchor="e",
        ).pack(fill="x", padx=20, pady=(2, 4))

        self.fr_entry = ctk.CTkEntry(
            card,
            placeholder_text="مثال: mise en demeure",
            font=(FONT_FAMILY, 13),
            height=36,
            justify="left",
        )
        self.fr_entry.pack(fill="x", padx=20, pady=(0, 12))

        ctk.CTkLabel(
            card,
            text="الترجمة القانونية بالعربية:",
            font=(FONT_FAMILY, 13, "bold"),
            text_color=TEXT_PRIMARY,
            anchor="e",
        ).pack(fill="x", padx=20, pady=(2, 4))

        self.ar_entry = ctk.CTkEntry(
            card,
            placeholder_text="مثال: إنذار",
            font=(FONT_FAMILY, 13),
            height=36,
            justify="right",
        )
        self.ar_entry.pack(fill="x", padx=20, pady=(0, 12))

        self.feedback_label = ctk.CTkLabel(
            card,
            text="",
            font=(FONT_FAMILY, 12),
            text_color=ERROR_RED,
            anchor="e",
        )
        self.feedback_label.pack(fill="x", padx=20, pady=(0, 8))

        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=(4, 16))

        ctk.CTkButton(
            btn_row,
            text="حفظ المصطلح",
            font=(FONT_FAMILY, 13, "bold"),
            fg_color=PRIMARY_NAVY,
            hover_color=PRIMARY_HOVER,
            height=38,
            command=self._on_save,
        ).pack(side="right", expand=True, fill="x", padx=(6, 0))

        ctk.CTkButton(
            btn_row,
            text="إغلاق",
            font=(FONT_FAMILY, 13),
            fg_color=SECONDARY_SLATE,
            hover_color=SECONDARY_HOVER,
            text_color=TEXT_PRIMARY,
            height=38,
            command=self.destroy,
        ).pack(side="left", expand=True, fill="x", padx=(0, 6))

        self.fr_entry.focus_set()

    def _on_save(self) -> None:
        fr_val = self.fr_entry.get().strip()
        ar_val = self.ar_entry.get().strip()
        branch_id = self._name_to_id.get(self.branch_var.get(), "general")

        if not fr_val or not ar_val:
            self.feedback_label.configure(
                text="يرجى إدخال المصطلح الفرنسي وترجمته العربية معاً.",
                text_color=ERROR_RED,
            )
            return

        try:
            self.glossary_tm.add_term(branch_id, fr_val, ar_val)
            self.feedback_label.configure(
                text="تمت إضافة المصطلح وحفظه في القاموس المحلي بنجاح.",
                text_color=SUCCESS_GREEN,
            )
            self.fr_entry.delete(0, "end")
            self.ar_entry.delete(0, "end")
            self.fr_entry.focus_set()
            if self.on_saved_callback:
                self.on_saved_callback()
        except Exception as exc:
            self.feedback_label.configure(
                text=f"تعذر حفظ المصطلح: {exc}",
                text_color=ERROR_RED,
            )


class SettingsDialog(ctk.CTkToplevel):
    """Settings modal for Gemini API Key, local engine choice, timeout, and TM management."""

    LOCAL_ENGINE_LABELS = {
        "glossary_only": "القاموس وذاكرة الترجمة فقط (بدون إنترنت)",
        "ollama": "Ollama (نموذج محلي على الجهاز)",
        "libretranslate": "LibreTranslate (خادم ترجمة محلي)",
        "argos": "Argos Translate (ترجمة عصبية محلية)",
    }

    def __init__(
        self,
        parent: ctk.CTk,
        config_manager: ConfigManager,
        glossary_tm: GlossaryAndTMManager,
        current_branch_id: str,
        on_saved_callback: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(parent)
        self.config_manager = config_manager
        self.glossary_tm = glossary_tm
        self.current_branch_id = current_branch_id
        self.on_saved_callback = on_saved_callback
        self._label_to_engine = {v: k for k, v in self.LOCAL_ENGINE_LABELS.items()}

        self.title("إعدادات الترجمة والمحرك")
        self.geometry("580x650")
        self.resizable(False, False)
        self.configure(fg_color=BG_APP)
        self.transient(parent)
        self.grab_set()

        settings = self.config_manager.settings

        scroll = ctk.CTkScrollableFrame(self, fg_color=BG_APP)
        scroll.pack(fill="both", expand=True, padx=14, pady=14)

        # --- Cloud Gemini Card ---
        cloud_card = ctk.CTkFrame(
            scroll, fg_color=BG_CARD, corner_radius=12, border_width=1, border_color=BORDER_CARD
        )
        cloud_card.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            cloud_card,
            text="إعدادات المراجعة السحابية (Gemini API)",
            font=(FONT_FAMILY, 15, "bold"),
            text_color=PRIMARY_NAVY,
            anchor="e",
        ).pack(fill="x", padx=18, pady=(14, 8))

        ctk.CTkLabel(
            cloud_card,
            text="مفتاح Gemini API (يُحفظ محلياً على جهازك فقط):",
            font=(FONT_FAMILY, 12, "bold"),
            text_color=TEXT_PRIMARY,
            anchor="e",
        ).pack(fill="x", padx=18, pady=(2, 4))

        key_row = ctk.CTkFrame(cloud_card, fg_color="transparent")
        key_row.pack(fill="x", padx=18, pady=(0, 10))

        self._show_key = False
        self.api_key_entry = ctk.CTkEntry(
            key_row,
            placeholder_text="AIza...",
            font=(FONT_FAMILY, 13),
            show="*",
            height=36,
        )
        self.api_key_entry.insert(0, settings.gemini_api_key)
        self.api_key_entry.pack(side="right", expand=True, fill="x", padx=(6, 0))

        self.toggle_key_btn = ctk.CTkButton(
            key_row,
            text="إظهار",
            width=70,
            height=36,
            fg_color=SECONDARY_SLATE,
            hover_color=SECONDARY_HOVER,
            text_color=TEXT_PRIMARY,
            font=(FONT_FAMILY, 12),
            command=self._toggle_api_key_visibility,
        )
        self.toggle_key_btn.pack(side="left")

        ctk.CTkLabel(
            cloud_card,
            text="نموذج Gemini المستخدم للمراجعة القانونية:",
            font=(FONT_FAMILY, 12, "bold"),
            text_color=TEXT_PRIMARY,
            anchor="e",
        ).pack(fill="x", padx=18, pady=(2, 4))

        self.gemini_model_var = ctk.StringVar(value=settings.gemini_model or "gemini-2.5-flash")
        self.gemini_model_menu = ctk.CTkComboBox(
            cloud_card,
            values=["gemini-2.5-flash", "gemini-2.5-pro", "gemini-4-hydrogen"],
            variable=self.gemini_model_var,
            font=(FONT_FAMILY, 13),
            height=36,
        )
        self.gemini_model_menu.pack(fill="x", padx=18, pady=(0, 10))

        test_row = ctk.CTkFrame(cloud_card, fg_color="transparent")
        test_row.pack(fill="x", padx=18, pady=(0, 14))

        self.test_api_btn = ctk.CTkButton(
            test_row,
            text="اختبار الاتصال بـ Gemini",
            font=(FONT_FAMILY, 12, "bold"),
            fg_color=SECONDARY_SLATE,
            hover_color=SECONDARY_HOVER,
            text_color=PRIMARY_NAVY,
            height=34,
            command=self._test_gemini_connection,
        )
        self.test_api_btn.pack(side="right")

        self.api_test_status = ctk.CTkLabel(
            test_row,
            text="",
            font=(FONT_FAMILY, 12),
            text_color=TEXT_MUTED,
            anchor="e",
            wraplength=310,
        )
        self.api_test_status.pack(side="left", expand=True, fill="x", padx=(0, 10))

        # --- Local Engine Card ---
        local_card = ctk.CTkFrame(
            scroll, fg_color=BG_CARD, corner_radius=12, border_width=1, border_color=BORDER_CARD
        )
        local_card.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            local_card,
            text="إعدادات المحرك المحلي والمهلة الزمنية",
            font=(FONT_FAMILY, 15, "bold"),
            text_color=PRIMARY_NAVY,
            anchor="e",
        ).pack(fill="x", padx=18, pady=(14, 8))

        current_engine_label = self.LOCAL_ENGINE_LABELS.get(
            settings.local_engine,
            self.LOCAL_ENGINE_LABELS["glossary_only"],
        )
        self.local_engine_var = ctk.StringVar(value=current_engine_label)
        self.local_engine_menu = ctk.CTkOptionMenu(
            local_card,
            values=list(self.LOCAL_ENGINE_LABELS.values()),
            variable=self.local_engine_var,
            font=(FONT_FAMILY, 13),
            dropdown_font=(FONT_FAMILY, 12),
            fg_color=SECONDARY_SLATE,
            button_color=PRIMARY_NAVY,
            button_hover_color=PRIMARY_HOVER,
            text_color=TEXT_PRIMARY,
            height=36,
            command=self._on_engine_change,
        )
        self.local_engine_menu.pack(fill="x", padx=18, pady=(0, 10))

        self.endpoint_frame = ctk.CTkFrame(local_card, fg_color="transparent")
        self.endpoint_frame.pack(fill="x", padx=18, pady=(0, 10))

        ctk.CTkLabel(
            self.endpoint_frame,
            text="رابط خادم Ollama المحلي:",
            font=(FONT_FAMILY, 12),
            text_color=TEXT_PRIMARY,
            anchor="e",
        ).pack(fill="x", pady=(0, 4))

        self.ollama_url_entry = ctk.CTkEntry(
            self.endpoint_frame,
            font=(FONT_FAMILY, 12),
            height=34,
        )
        self.ollama_url_entry.insert(0, settings.ollama_url)
        self.ollama_url_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(
            self.endpoint_frame,
            text="اسم نموذج Ollama المحلي (مثال: qwen2.5:7b أو aya:8b):",
            font=(FONT_FAMILY, 12),
            text_color=TEXT_PRIMARY,
            anchor="e",
        ).pack(fill="x", pady=(0, 4))

        self.ollama_model_entry = ctk.CTkEntry(
            self.endpoint_frame,
            font=(FONT_FAMILY, 12),
            height=34,
        )
        self.ollama_model_entry.insert(0, settings.ollama_model)
        self.ollama_model_entry.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(
            self.endpoint_frame,
            text="رابط خادم LibreTranslate المحلي:",
            font=(FONT_FAMILY, 12),
            text_color=TEXT_PRIMARY,
            anchor="e",
        ).pack(fill="x", pady=(0, 4))

        self.libre_url_entry = ctk.CTkEntry(
            self.endpoint_frame,
            font=(FONT_FAMILY, 12),
            height=34,
        )
        self.libre_url_entry.insert(0, settings.libretranslate_url)
        self.libre_url_entry.pack(fill="x", pady=(0, 8))

        timeout_row = ctk.CTkFrame(self.endpoint_frame, fg_color="transparent")
        timeout_row.pack(fill="x", pady=(2, 4))

        ctk.CTkLabel(
            timeout_row,
            text="مهلة الاتصال بالخادم (بالثواني):",
            font=(FONT_FAMILY, 12, "bold"),
            text_color=TEXT_PRIMARY,
            anchor="e",
        ).pack(side="right")

        self.timeout_entry = ctk.CTkEntry(
            timeout_row,
            width=90,
            font=(FONT_FAMILY, 12),
            height=32,
            justify="center",
        )
        self.timeout_entry.insert(0, str(settings.request_timeout_sec))
        self.timeout_entry.pack(side="left")

        local_test_row = ctk.CTkFrame(local_card, fg_color="transparent")
        local_test_row.pack(fill="x", padx=18, pady=(0, 14))

        self.test_local_btn = ctk.CTkButton(
            local_test_row,
            text="اختبار المحرك المحلي",
            font=(FONT_FAMILY, 12, "bold"),
            fg_color=SECONDARY_SLATE,
            hover_color=SECONDARY_HOVER,
            text_color=PRIMARY_NAVY,
            height=34,
            command=self._test_local_engine,
        )
        self.test_local_btn.pack(side="right")

        self.local_test_status = ctk.CTkLabel(
            local_test_row,
            text="",
            font=(FONT_FAMILY, 12),
            text_color=TEXT_MUTED,
            anchor="e",
            wraplength=310,
        )
        self.local_test_status.pack(side="left", expand=True, fill="x", padx=(0, 10))

        self._refresh_local_fields()

        # --- Translation Memory Card ---
        tm_card = ctk.CTkFrame(
            scroll, fg_color=BG_CARD, corner_radius=12, border_width=1, border_color=BORDER_CARD
        )
        tm_card.pack(fill="x", pady=(0, 12))

        tm_count = self.glossary_tm.get_tm_count()
        tm_row = ctk.CTkFrame(tm_card, fg_color="transparent")
        tm_row.pack(fill="x", padx=18, pady=14)

        self.tm_count_label = ctk.CTkLabel(
            tm_row,
            text=f"الفقرات المحفوظة في ذاكرة الترجمة المحلية: {tm_count}",
            font=(FONT_FAMILY, 13),
            text_color=TEXT_PRIMARY,
            anchor="e",
        )
        self.tm_count_label.pack(side="right")

        ctk.CTkButton(
            tm_row,
            text="مسح ذاكرة الترجمة",
            width=135,
            height=34,
            fg_color=ERROR_BG,
            hover_color="#FEE2E2",
            text_color=ERROR_RED,
            font=(FONT_FAMILY, 12, "bold"),
            command=self._clear_tm,
        ).pack(side="left")

        # --- Footer Save/Cancel ---
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=18, pady=(0, 14))

        ctk.CTkButton(
            footer,
            text="حفظ الإعدادات",
            font=(FONT_FAMILY, 14, "bold"),
            fg_color=PRIMARY_NAVY,
            hover_color=PRIMARY_HOVER,
            height=40,
            command=self._save_and_close,
        ).pack(side="right", expand=True, fill="x", padx=(6, 0))

        ctk.CTkButton(
            footer,
            text="إلغاء",
            font=(FONT_FAMILY, 13),
            fg_color=SECONDARY_SLATE,
            hover_color=SECONDARY_HOVER,
            text_color=TEXT_PRIMARY,
            height=40,
            command=self.destroy,
        ).pack(side="left", expand=True, fill="x", padx=(0, 6))

    def _toggle_api_key_visibility(self) -> None:
        self._show_key = not self._show_key
        self.api_key_entry.configure(show="" if self._show_key else "*")
        self.toggle_key_btn.configure(text="إخفاء" if self._show_key else "إظهار")

    def _on_engine_change(self, _value: str) -> None:
        self._refresh_local_fields()

    def _refresh_local_fields(self) -> None:
        engine_id = self._label_to_engine.get(self.local_engine_var.get(), "glossary_only")
        if engine_id == "ollama":
            self.ollama_url_entry.configure(state="normal")
            self.ollama_model_entry.configure(state="normal")
            self.libre_url_entry.configure(state="disabled")
        elif engine_id == "libretranslate":
            self.ollama_url_entry.configure(state="disabled")
            self.ollama_model_entry.configure(state="disabled")
            self.libre_url_entry.configure(state="normal")
        else:
            self.ollama_url_entry.configure(state="disabled")
            self.ollama_model_entry.configure(state="disabled")
            self.libre_url_entry.configure(state="disabled")

    def _parse_timeout(self) -> int:
        raw = self.timeout_entry.get().strip()
        try:
            val = int(raw)
            return max(5, min(300, val))
        except ValueError:
            return 45

    def _build_draft_settings(self) -> AppSettings:
        cur = self.config_manager.settings
        engine_id = self._label_to_engine.get(self.local_engine_var.get(), "glossary_only")
        return AppSettings(
            gemini_api_key=self.api_key_entry.get().strip(),
            gemini_model=self.gemini_model_var.get().strip() or "gemini-2.5-flash",
            use_cloud_review=cur.use_cloud_review,
            local_engine=engine_id,
            ollama_url=self.ollama_url_entry.get().strip() or "http://localhost:11434",
            ollama_model=self.ollama_model_entry.get().strip() or "qwen2.5:7b",
            libretranslate_url=self.libre_url_entry.get().strip() or "http://localhost:5000",
            last_branch_id=cur.last_branch_id,
            last_input_dir=cur.last_input_dir,
            request_timeout_sec=self._parse_timeout(),
        )

    def _test_gemini_connection(self) -> None:
        key = self.api_key_entry.get().strip()
        model = self.gemini_model_var.get().strip() or "gemini-2.5-flash"
        timeout = self._parse_timeout()
        self.test_api_btn.configure(state="disabled")
        self.api_test_status.configure(text="جاري اختبار الاتصال...", text_color=TEXT_MUTED)

        def worker() -> None:
            try:
                reviewer = GeminiLegalReviewer(api_key=key, model_name=model, timeout=timeout)
                ok, msg = reviewer.test_connection()
            except Exception as exc:
                ok, msg = False, f"تعذر إجراء الاختبار: {exc}"
            self.after(0, lambda o=ok, m=msg: self._on_gemini_test_result(o, m))

        threading.Thread(target=worker, daemon=True).start()

    def _on_gemini_test_result(self, ok: bool, msg: str) -> None:
        if not self.winfo_exists():
            return
        self.test_api_btn.configure(state="normal")
        self.api_test_status.configure(
            text=msg,
            text_color=SUCCESS_GREEN if ok else ERROR_RED,
        )

    def _test_local_engine(self) -> None:
        draft_settings = self._build_draft_settings()
        self.test_local_btn.configure(state="disabled")
        self.local_test_status.configure(text="جاري فحص المحرك المحلي...", text_color=TEXT_MUTED)

        def worker() -> None:
            try:
                temp_engine = TranslatorEngine(self.glossary_tm, draft_settings)
                ok, msg = temp_engine.check_local_engine_status(self.current_branch_id)
            except Exception as exc:
                ok, msg = False, f"تعذر فحص المحرك المحلي: {exc}"
            self.after(0, lambda o=ok, m=msg: self._on_local_test_result(o, m))

        threading.Thread(target=worker, daemon=True).start()

    def _on_local_test_result(self, ok: bool, msg: str) -> None:
        if not self.winfo_exists():
            return
        self.test_local_btn.configure(state="normal")
        self.local_test_status.configure(
            text=msg,
            text_color=SUCCESS_GREEN if ok else ERROR_RED,
        )

    def _clear_tm(self) -> None:
        confirm = messagebox.askyesno(
            "تأكيد مسح الذاكرة",
            "هل أنت متأكد من مسح جميع الترجمات المحفوظة في ذاكرة الترجمة المحلية؟",
            parent=self,
        )
        if confirm:
            self.glossary_tm.clear_tm()
            self.tm_count_label.configure(text="الفقرات المحفوظة في ذاكرة الترجمة المحلية: 0")

    def _save_and_close(self) -> None:
        updated = self._build_draft_settings()
        self.config_manager.save(updated)
        if self.on_saved_callback:
            self.on_saved_callback()
        self.destroy()


class LegalTranslatorApp(ctk.CTk):
    """Main window for the French-to-Arabic Legal DOCX Translator."""

    def __init__(self) -> None:
        super().__init__()
        self.config_manager = ConfigManager()
        self.glossary_tm = GlossaryAndTMManager()
        self.engine = TranslatorEngine(self.glossary_tm, self.config_manager.settings)

        self._cancel_event = threading.Event()
        self._is_translating = False
        self._last_output_path: Optional[Path] = None

        self.title("المترجم القانوني للمذكرات الجامعية (.docx)")
        self.geometry("780x700")
        self.minsize(700, 620)
        self.configure(fg_color=BG_APP)

        branches = self.glossary_tm.get_branches()
        self._branch_name_to_id: Dict[str, str] = {name: bid for bid, name in branches}
        self._branch_names = [name for _, name in branches]

        self._build_ui()
        self._refresh_status_summary()

    def _build_ui(self) -> None:
        container = ctk.CTkFrame(self, fg_color=BG_APP)
        container.pack(fill="both", expand=True, padx=22, pady=18)

        # ------------------------------------------------------------------
        # 1. Header Bar
        # ------------------------------------------------------------------
        header = ctk.CTkFrame(container, fg_color="transparent")
        header.pack(fill="x", pady=(0, 14))

        title_col = ctk.CTkFrame(header, fg_color="transparent")
        title_col.pack(side="right", fill="x", expand=True)

        ctk.CTkLabel(
            title_col,
            text="المترجم القانوني للمذكرات والملخصات",
            font=(FONT_FAMILY, 21, "bold"),
            text_color=PRIMARY_NAVY,
            anchor="e",
        ).pack(fill="x")

        ctk.CTkLabel(
            title_col,
            text="ترجمة ملفات الوورد (.docx) من الفرنسية إلى العربية القانونية بتنسيق جاهز للطباعة",
            font=(FONT_FAMILY, 12),
            text_color=TEXT_MUTED,
            anchor="e",
        ).pack(fill="x", pady=(2, 0))

        actions_col = ctk.CTkFrame(header, fg_color="transparent")
        actions_col.pack(side="left")

        self.settings_btn = ctk.CTkButton(
            actions_col,
            text="الإعدادات",
            width=95,
            height=36,
            fg_color=SECONDARY_SLATE,
            hover_color=SECONDARY_HOVER,
            text_color=TEXT_PRIMARY,
            font=(FONT_FAMILY, 13, "bold"),
            command=self._open_settings_dialog,
        )
        self.settings_btn.pack(side="left", padx=(0, 8))

        self.add_term_btn = ctk.CTkButton(
            actions_col,
            text="إضافة مصطلح جديد",
            width=145,
            height=36,
            fg_color=PRIMARY_NAVY,
            hover_color=PRIMARY_HOVER,
            font=(FONT_FAMILY, 13, "bold"),
            command=self._open_add_term_dialog,
        )
        self.add_term_btn.pack(side="left")

        # ------------------------------------------------------------------
        # 2. File Selection Card
        # ------------------------------------------------------------------
        file_card = ctk.CTkFrame(
            container,
            fg_color=BG_CARD,
            corner_radius=12,
            border_width=1,
            border_color=BORDER_CARD,
        )
        file_card.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            file_card,
            text="1. اختيار ملف المحاضرة ومكان الحفظ",
            font=(FONT_FAMILY, 14, "bold"),
            text_color=PRIMARY_NAVY,
            anchor="e",
        ).pack(fill="x", padx=18, pady=(14, 10))

        ctk.CTkLabel(
            file_card,
            text="ملف الوورد الأصلي (بالفرنسية):",
            font=(FONT_FAMILY, 12, "bold"),
            text_color=TEXT_PRIMARY,
            anchor="e",
        ).pack(fill="x", padx=18, pady=(0, 4))

        in_row = ctk.CTkFrame(file_card, fg_color="transparent")
        in_row.pack(fill="x", padx=18, pady=(0, 10))

        self.input_path_var = ctk.StringVar(value="")
        self.input_entry = ctk.CTkEntry(
            in_row,
            textvariable=self.input_path_var,
            placeholder_text="اختر ملف .docx المراد ترجمته...",
            font=(FONT_FAMILY, 12),
            height=38,
        )
        self.input_entry.pack(side="right", expand=True, fill="x", padx=(8, 0))

        self.browse_in_btn = ctk.CTkButton(
            in_row,
            text="اختيار ملف...",
            width=120,
            height=38,
            fg_color=SECONDARY_SLATE,
            hover_color=SECONDARY_HOVER,
            text_color=TEXT_PRIMARY,
            font=(FONT_FAMILY, 12, "bold"),
            command=self._select_input_file,
        )
        self.browse_in_btn.pack(side="left")

        ctk.CTkLabel(
            file_card,
            text="ملف النتيجة المترجم (بالعربية):",
            font=(FONT_FAMILY, 12, "bold"),
            text_color=TEXT_PRIMARY,
            anchor="e",
        ).pack(fill="x", padx=18, pady=(0, 4))

        out_row = ctk.CTkFrame(file_card, fg_color="transparent")
        out_row.pack(fill="x", padx=18, pady=(0, 16))

        self.output_path_var = ctk.StringVar(value="")
        self.output_entry = ctk.CTkEntry(
            out_row,
            textvariable=self.output_path_var,
            placeholder_text="يُحدد تلقائياً بجانب الملف الأصلي (<الاسم>_AR.docx)...",
            font=(FONT_FAMILY, 12),
            height=38,
        )
        self.output_entry.pack(side="right", expand=True, fill="x", padx=(8, 0))

        self.browse_out_btn = ctk.CTkButton(
            out_row,
            text="حفظ باسم...",
            width=120,
            height=38,
            fg_color=SECONDARY_SLATE,
            hover_color=SECONDARY_HOVER,
            text_color=TEXT_PRIMARY,
            font=(FONT_FAMILY, 12, "bold"),
            command=self._select_output_file,
        )
        self.browse_out_btn.pack(side="left")

        # ------------------------------------------------------------------
        # 3. Legal Branch & Translation Mode Card
        # ------------------------------------------------------------------
        opt_card = ctk.CTkFrame(
            container,
            fg_color=BG_CARD,
            corner_radius=12,
            border_width=1,
            border_color=BORDER_CARD,
        )
        opt_card.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            opt_card,
            text="2. التخصص القانوني وخيارات الدقة",
            font=(FONT_FAMILY, 14, "bold"),
            text_color=PRIMARY_NAVY,
            anchor="e",
        ).pack(fill="x", padx=18, pady=(14, 10))

        branch_row = ctk.CTkFrame(opt_card, fg_color="transparent")
        branch_row.pack(fill="x", padx=18, pady=(0, 12))

        ctk.CTkLabel(
            branch_row,
            text="التخصص القانوني للمادة:",
            font=(FONT_FAMILY, 13, "bold"),
            text_color=TEXT_PRIMARY,
            anchor="e",
        ).pack(side="right", padx=(10, 0))

        saved_branch = self.glossary_tm.get_branch_name(self.config_manager.settings.last_branch_id)
        if saved_branch not in self._branch_names and self._branch_names:
            saved_branch = self._branch_names[0]

        self.branch_var = ctk.StringVar(value=saved_branch)
        self.branch_menu = ctk.CTkOptionMenu(
            branch_row,
            values=self._branch_names,
            variable=self.branch_var,
            font=(FONT_FAMILY, 13, "bold"),
            dropdown_font=(FONT_FAMILY, 13),
            fg_color=SECONDARY_SLATE,
            button_color=PRIMARY_NAVY,
            button_hover_color=PRIMARY_HOVER,
            text_color=TEXT_PRIMARY,
            width=260,
            height=36,
            command=self._on_branch_selected,
        )
        self.branch_menu.pack(side="left")

        self.cloud_review_var = ctk.BooleanVar(value=self.config_manager.settings.use_cloud_review)
        cloud_row = ctk.CTkFrame(opt_card, fg_color="transparent")
        cloud_row.pack(fill="x", padx=18, pady=(0, 6))

        self.cloud_checkbox = ctk.CTkCheckBox(
            cloud_row,
            text="تفعيل المراجعة القانونية الدقيقة عبر الإنترنت (Gemini API)",
            variable=self.cloud_review_var,
            font=(FONT_FAMILY, 13, "bold"),
            text_color=TEXT_PRIMARY,
            fg_color=PRIMARY_NAVY,
            hover_color=PRIMARY_HOVER,
            command=self._on_cloud_toggle,
        )
        self.cloud_checkbox.pack(side="right")

        self.engine_hint_label = ctk.CTkLabel(
            opt_card,
            text="",
            font=(FONT_FAMILY, 12),
            text_color=TEXT_MUTED,
            anchor="e",
        )
        self.engine_hint_label.pack(fill="x", padx=18, pady=(2, 14))

        # ------------------------------------------------------------------
        # 4. Action, Progress & Log Card
        # ------------------------------------------------------------------
        run_card = ctk.CTkFrame(
            container,
            fg_color=BG_CARD,
            corner_radius=12,
            border_width=1,
            border_color=BORDER_CARD,
        )
        run_card.pack(fill="both", expand=True)

        btn_area = ctk.CTkFrame(run_card, fg_color="transparent")
        btn_area.pack(fill="x", padx=18, pady=(16, 10))

        self.start_btn = ctk.CTkButton(
            btn_area,
            text="بدء الترجمة وحفظ الملف",
            font=(FONT_FAMILY, 15, "bold"),
            fg_color=PRIMARY_NAVY,
            hover_color=PRIMARY_HOVER,
            height=42,
            command=self._start_translation,
        )
        self.start_btn.pack(side="right", expand=True, fill="x", padx=(8, 0))

        self.open_folder_btn = ctk.CTkButton(
            btn_area,
            text="فتح مجلد الملف",
            width=140,
            height=42,
            fg_color=SUCCESS_GREEN,
            hover_color="#14532D",
            font=(FONT_FAMILY, 13, "bold"),
            state="disabled",
            command=self._open_last_output_folder,
        )
        self.open_folder_btn.pack(side="left", padx=(0, 8))

        self.cancel_btn = ctk.CTkButton(
            btn_area,
            text="إيقاف",
            width=95,
            height=42,
            fg_color=ERROR_BG,
            hover_color="#FEE2E2",
            text_color=ERROR_RED,
            font=(FONT_FAMILY, 13, "bold"),
            state="disabled",
            command=self._cancel_translation,
        )
        self.cancel_btn.pack(side="left")

        self.progress_bar = ctk.CTkProgressBar(
            run_card,
            height=12,
            progress_color=PRIMARY_NAVY,
        )
        self.progress_bar.set(0)
        self.progress_bar.pack(fill="x", padx=18, pady=(4, 6))

        self.status_label = ctk.CTkLabel(
            run_card,
            text="جاهز لبدء الترجمة.",
            font=(FONT_FAMILY, 12, "bold"),
            text_color=TEXT_MUTED,
            anchor="e",
        )
        self.status_label.pack(fill="x", padx=18, pady=(0, 6))

        self.log_box = ctk.CTkTextbox(
            run_card,
            height=130,
            font=(FONT_FAMILY, 12),
            fg_color=BG_APP,
            text_color=TEXT_PRIMARY,
            border_width=1,
            border_color=BORDER_CARD,
            corner_radius=8,
            wrap="word",
        )
        self.log_box.pack(fill="both", expand=True, padx=18, pady=(0, 14))
        self.log_box.configure(state="disabled")
        self._append_log("اختر ملف المحاضرة الفرنسي (.docx) ثم اضغط على «بدء الترجمة وحفظ الملف».")

    # ------------------------------------------------------------------
    # Helpers & Event Handlers
    # ------------------------------------------------------------------
    def _current_branch_id(self) -> str:
        return self._branch_name_to_id.get(self.branch_var.get(), "general")

    def _append_log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"[{timestamp}] {message}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _on_branch_selected(self, _value: str) -> None:
        self.config_manager.settings.last_branch_id = self._current_branch_id()
        self.config_manager.save()
        self._refresh_status_summary()

    def _on_cloud_toggle(self) -> None:
        self.config_manager.settings.use_cloud_review = bool(self.cloud_review_var.get())
        self.config_manager.save()
        self.engine.update_settings(self.config_manager.settings)
        self._refresh_status_summary()

    def _refresh_status_summary(self) -> None:
        self.engine.update_settings(self.config_manager.settings)
        branch_id = self._current_branch_id()
        term_count = self.glossary_tm.get_glossary_count(branch_id)
        engine_label = SettingsDialog.LOCAL_ENGINE_LABELS.get(
            self.config_manager.settings.local_engine,
            "القاموس وذاكرة الترجمة فقط",
        )
        cloud_text = "مفعّلة" if self.cloud_review_var.get() else "غير مفعّلة"
        self.engine_hint_label.configure(
            text=f"المحرك المحلي: {engine_label} | مصطلحات التخصص: {term_count} | المراجعة السحابية: {cloud_text}"
        )

    def _select_input_file(self) -> None:
        initial_dir = self.config_manager.settings.last_input_dir or str(Path.home())
        file_path = filedialog.askopenfilename(
            title="اختر ملف المحاضرة (.docx)",
            initialdir=initial_dir,
            filetypes=[("ملفات Word", "*.docx")],
        )
        if not file_path:
            return

        src = Path(file_path)
        self.input_path_var.set(str(src))
        self.config_manager.settings.last_input_dir = str(src.parent)
        self.config_manager.save()

        suggested_out = src.with_name(f"{src.stem}_AR.docx")
        self.output_path_var.set(str(suggested_out))
        self.status_label.configure(
            text="تم اختيار الملف بنجاح. جاهز لبدء الترجمة.",
            text_color=TEXT_MUTED,
        )
        self._append_log(f"تم تحديد ملف الإدخال: {src.name}")
        self._append_log(f"مسار الحفظ المقترح: {suggested_out.name}")

    def _select_output_file(self) -> None:
        current_out = self.output_path_var.get().strip()
        initial_dir = str(Path(current_out).parent) if current_out else str(Path.home())
        initial_name = Path(current_out).name if current_out else "translated_AR.docx"

        file_path = filedialog.asksaveasfilename(
            title="اختر مكان واسم الملف المترجم",
            initialdir=initial_dir,
            initialfile=initial_name,
            defaultextension=".docx",
            filetypes=[("ملفات Word", "*.docx")],
        )
        if file_path:
            self.output_path_var.set(file_path)
            self._append_log(f"تم تغيير مسار الحفظ إلى: {file_path}")

    def _open_add_term_dialog(self) -> None:
        AddTermDialog(
            self,
            self.glossary_tm,
            self._current_branch_id(),
            on_saved_callback=self._refresh_status_summary,
        )

    def _open_settings_dialog(self) -> None:
        SettingsDialog(
            self,
            self.config_manager,
            self.glossary_tm,
            self._current_branch_id(),
            on_saved_callback=self._refresh_status_summary,
        )

    def _set_running_state(self, running: bool) -> None:
        self._is_translating = running
        state = "disabled" if running else "normal"
        self.start_btn.configure(state=state)
        self.browse_in_btn.configure(state=state)
        self.browse_out_btn.configure(state=state)
        self.branch_menu.configure(state=state)
        self.cloud_checkbox.configure(state=state)
        self.add_term_btn.configure(state=state)
        self.settings_btn.configure(state=state)
        self.cancel_btn.configure(state="normal" if running else "disabled")
        if running:
            self.open_folder_btn.configure(state="disabled")

    def _start_translation(self) -> None:
        if self._is_translating:
            return

        in_text = self.input_path_var.get().strip()
        out_text = self.output_path_var.get().strip()
        if not in_text:
            msg = "يرجى اختيار ملف الوورد (.docx) الأصلي أولاً."
            self.status_label.configure(text=msg, text_color=ERROR_RED)
            self._append_log(msg)
            return

        input_path = Path(in_text)
        if not input_path.exists():
            msg = "الملف المحدد غير موجود. يرجى اختيار ملف صحيح."
            self.status_label.configure(text=msg, text_color=ERROR_RED)
            self._append_log(msg)
            return

        if not out_text:
            output_path = input_path.with_name(f"{input_path.stem}_AR.docx")
            self.output_path_var.set(str(output_path))
        else:
            output_path = Path(out_text)

        self.engine.update_settings(self.config_manager.settings)
        config_warning = self.engine.validate_before_run()
        if config_warning:
            self.status_label.configure(
                text="تعذر البدء: يرجى إدخال مفتاح Gemini API أو إلغاء المراجعة السحابية.",
                text_color=ERROR_RED,
            )
            self._append_log(config_warning.replace("\n", " "))
            messagebox.showwarning("تنبيه الإعدادات", config_warning, parent=self)
            return

        self._cancel_event.clear()
        self._last_output_path = None
        self._set_running_state(True)
        self.progress_bar.set(0)
        self.status_label.configure(text="جاري تحضير الملف للترجمة...", text_color=PRIMARY_NAVY)

        branch_id = self._current_branch_id()
        branch_name = self.glossary_tm.get_branch_name(branch_id)
        self._append_log(f"بدء الترجمة — التخصص: {branch_name} | الملف: {input_path.name}")

        def worker() -> None:
            try:
                report = translate_docx_file(
                    input_path=input_path,
                    output_path=output_path,
                    branch_id=branch_id,
                    translate_fn=self.engine.translate_segment,
                    progress_callback=lambda cur, tot, msg: self.after(
                        0, lambda c=cur, t=tot, m=msg: self._on_progress(c, t, m)
                    ),
                    cancel_event=self._cancel_event,
                )
                self.after(
                    0,
                    lambda r=report, b=branch_id, p=input_path: self._on_translation_success(r, b, p),
                )
            except TranslationCancelledError as exc:
                err_msg = str(exc)
                self.after(0, lambda m=err_msg: self._on_translation_cancelled(m))
            except DocxProcessingError as exc:
                err_msg = str(exc)
                self.after(0, lambda m=err_msg: self._on_translation_error(m))
            except Exception as exc:
                err_msg = f"حدث خطأ غير متوقع أثناء الترجمة: {exc}"
                self.after(0, lambda m=err_msg: self._on_translation_error(m))

        threading.Thread(target=worker, daemon=True).start()

    def _cancel_translation(self) -> None:
        if self._is_translating:
            self._cancel_event.set()
            self.status_label.configure(text="جاري إيقاف العملية...", text_color=WARNING_AMBER)
            self._append_log("طلب المستخدم إيقاف الترجمة...")
            self.cancel_btn.configure(state="disabled")

    def _on_progress(self, current: int, total: int, message: str) -> None:
        if total > 0:
            ratio = min(1.0, max(0.0, current / total))
            pct = int(ratio * 100)
            self.progress_bar.set(ratio)
            self.status_label.configure(text=f"{message} ({pct}%)", text_color=PRIMARY_NAVY)
        else:
            self.progress_bar.set(0.5)
            self.status_label.configure(text=message, text_color=PRIMARY_NAVY)

    def _on_translation_success(
        self,
        report: DocxTranslationReport,
        branch_id: str,
        input_path: Path,
    ) -> None:
        self._set_running_state(False)
        self.progress_bar.set(1.0)
        self._last_output_path = report.output_path
        self.open_folder_btn.configure(state="normal")

        # Persist last_branch_id and last_input_dir after each successful run
        self.config_manager.settings.last_branch_id = branch_id
        self.config_manager.settings.last_input_dir = str(input_path.parent)
        self.config_manager.save()

        if report.total_segments == 0:
            msg = "لم يتم العثور على نصوص فرنسية قابلة للترجمة داخل هذا الملف."
            self.status_label.configure(text=msg, text_color=WARNING_AMBER)
            self._append_log(msg)
            return

        summary = (
            f"اكتملت الترجمة بنجاح ({report.translated_segments} من أصل {report.total_segments} فقرة) — "
            f"ذاكرة الترجمة: {report.tm_hits} | المحلي: {report.local_hits} | "
            f"Gemini: {report.gemini_hits} | تنبيهات الرجوع المحلي: {report.fallback_warnings}."
        )
        if report.fallback_warnings > 0:
            self.status_label.configure(
                text=f"تمت الترجمة مع تنبيهات اتصال ({report.fallback_warnings} فقرة).",
                text_color=WARNING_AMBER,
            )
        else:
            self.status_label.configure(
                text="تمت الترجمة وحفظ الملف بنجاح (100%).",
                text_color=SUCCESS_GREEN,
            )

        self._append_log(summary)
        self._append_log(f"تم الحفظ في: {report.output_path}")

    def _on_translation_cancelled(self, message: str) -> None:
        self._set_running_state(False)
        self.progress_bar.set(0)
        self.status_label.configure(text=message, text_color=WARNING_AMBER)
        self._append_log(message)

    def _on_translation_error(self, message: str) -> None:
        self._set_running_state(False)
        self.progress_bar.set(0)
        self.status_label.configure(text=message, text_color=ERROR_RED)
        self._append_log(f"خطأ: {message}")

    def _open_last_output_folder(self) -> None:
        if self._last_output_path is not None:
            open_folder_in_explorer(self._last_output_path)


def run_app() -> None:
    app = LegalTranslatorApp()
    app.mainloop()
