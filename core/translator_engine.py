"""
Dual French->Arabic Legal Translation Engine:
  - Layer 1: Local Translation Memory (tm.db) + Per-Branch Legal Glossary
  - Layer 2: Pluggable Local Translator (Glossary-Only fallback, Ollama, LibreTranslate, Argos)
  - Layer 3: Optional Cloud Legal Refinement via Gemini API (passing legal branch & glossary terms)
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from typing import List, Optional, Tuple

from core.config_manager import AppSettings
from core.glossary_tm import GlossaryAndTMManager, GlossaryTerm, normalize_text

try:
    from google import genai
    from google.genai import types as genai_types

    _HAS_GOOGLE_GENAI_SDK = True
except ImportError:
    genai = None  # type: ignore[assignment]
    genai_types = None  # type: ignore[assignment]
    _HAS_GOOGLE_GENAI_SDK = False


class TranslationConfigError(Exception):
    """Raised when user-requested cloud/engine configuration is invalid or missing."""


class BaseLocalTranslator(ABC):
    """Pluggable interface for offline/local French->Arabic translation engines."""

    engine_id: str = "base"

    @abstractmethod
    def translate(
        self,
        text: str,
        branch_name_ar: str,
        matched_terms: List[GlossaryTerm],
    ) -> str:
        """Translate French text into Arabic locally."""

    def health_check(self) -> Tuple[bool, str]:
        """Return (is_available, friendly_arabic_message)."""
        return True, "المحرك المحلي جاهز للعمل."


class GlossaryOnlyTranslator(BaseLocalTranslator):
    """
    Zero-dependency offline fallback engine using per-branch JSON glossaries.
    Never fails even with no internet or external models installed.
    """

    engine_id = "glossary_fallback"

    def __init__(self, glossary_tm: GlossaryAndTMManager, branch_id: str) -> None:
        self.glossary_tm = glossary_tm
        self.branch_id = branch_id

    def translate(
        self,
        text: str,
        branch_name_ar: str,
        matched_terms: List[GlossaryTerm],
    ) -> str:
        return self.glossary_tm.apply_glossary_fallback(text, self.branch_id)

    def health_check(self) -> Tuple[bool, str]:
        return True, "القاموس القانوني المحلي جاهز (يعمل بدون إنترنت)."


class OllamaLocalTranslator(BaseLocalTranslator):
    """Connects to a locally running Ollama server (e.g., qwen2.5:7b or aya:8b)."""

    engine_id = "local_ollama"

    def __init__(self, base_url: str, model_name: str, timeout: int = 45) -> None:
        self.base_url = (base_url or "http://localhost:11434").rstrip("/")
        self.model_name = (model_name or "qwen2.5:7b").strip()
        self.timeout = max(10, timeout)

    def health_check(self) -> Tuple[bool, str]:
        try:
            req = urllib.request.Request(f"{self.base_url}/api/tags", method="GET")
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status == 200:
                    return True, f"تم الاتصال بخادم Ollama المحلي بنجاح ({self.model_name})."
            return False, "خادم Ollama استجاب برمز غير متوقع."
        except Exception:
            return False, "تعذر الاتصال بخادم Ollama المحلي. تأكد من تشغيل البرنامج على جهازك."

    def translate(
        self,
        text: str,
        branch_name_ar: str,
        matched_terms: List[GlossaryTerm],
    ) -> str:
        glossary_hint = ""
        if matched_terms:
            pairs = "\n".join(f"- {t.fr} => {t.ar}" for t in matched_terms)
            glossary_hint = f"\nالتزم حرفياً بالمصطلحات القانونية التالية:\n{pairs}\n"

        prompt = (
            f"ترجم النص القانوني التالي من اللغة الفرنسية إلى اللغة العربية القانونية الفصحى "
            f"(التخصص: {branch_name_ar}).\n"
            f"أعد النص العربي المترجم فقط دون أي شرح أو مقدمات أو علامات اقتباس إضافية."
            f"{glossary_hint}\n"
            f"النص الفرنسي:\n{text}"
        )

        payload = json.dumps(
            {
                "model": self.model_name,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.1},
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            f"{self.base_url}/api/generate",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            translated = str(data.get("response", "")).strip()
            if not translated:
                raise RuntimeError("استجابة فارغة من Ollama")
            return translated


class LibreTranslateLocalTranslator(BaseLocalTranslator):
    """Connects to a local LibreTranslate HTTP service."""

    engine_id = "local_libretranslate"

    def __init__(self, base_url: str, timeout: int = 30) -> None:
        self.base_url = (base_url or "http://localhost:5000").rstrip("/")
        self.timeout = max(10, timeout)

    def health_check(self) -> Tuple[bool, str]:
        try:
            req = urllib.request.Request(f"{self.base_url}/languages", method="GET")
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status == 200:
                    return True, "تم الاتصال بخادم LibreTranslate المحلي بنجاح."
            return False, "خادم LibreTranslate لم يستجب بشكل صحيح."
        except Exception:
            return False, "تعذر الاتصال بخادم LibreTranslate المحلي. تأكد من تشغيله."

    def translate(
        self,
        text: str,
        branch_name_ar: str,
        matched_terms: List[GlossaryTerm],
    ) -> str:
        payload = json.dumps(
            {
                "q": text,
                "source": "fr",
                "target": "ar",
                "format": "text",
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/translate",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            translated = str(data.get("translatedText", "")).strip()
            if not translated:
                raise RuntimeError("استجابة فارغة من LibreTranslate")
            return translated


class ArgosLocalTranslator(BaseLocalTranslator):
    """Optional offline neural translation via argostranslate if installed."""

    engine_id = "local_argos"

    def health_check(self) -> Tuple[bool, str]:
        try:
            import argostranslate.translate as argos_translate  # type: ignore

            langs = argos_translate.get_installed_languages()
            fr = next((l for l in langs if l.code == "fr"), None)
            ar = next((l for l in langs if l.code == "ar"), None)
            if fr and ar and fr.get_translation(ar):
                return True, "محرك Argos Translate (فرنسي -> عربي) جاهز للعمل دون إنترنت."
            return False, "حزمة اللغة (فرنسي -> عربي) غير مثبتة في Argos Translate."
        except ImportError:
            return False, "مكتبة Argos Translate غير مثبتة في هذه البيئة."

    def translate(
        self,
        text: str,
        branch_name_ar: str,
        matched_terms: List[GlossaryTerm],
    ) -> str:
        import argostranslate.translate as argos_translate  # type: ignore

        translated = argos_translate.translate(text, "fr", "ar")
        if not translated or not translated.strip():
            raise RuntimeError("فشلت ترجمة Argos")
        return translated.strip()


class GeminiLegalReviewer:
    """
    Cloud legal translation & refinement pass using Google Gemini API.
    Supports both the official `google-genai` SDK and a clean REST fallback.
    """

    def __init__(self, api_key: str, model_name: str = "gemini-2.5-flash", timeout: int = 45) -> None:
        self.api_key = (api_key or "").strip()
        self.model_name = (model_name or "gemini-2.5-flash").strip()
        self.timeout = max(15, timeout)

    def _build_prompts(
        self,
        french_text: str,
        branch_name_ar: str,
        matched_terms: List[GlossaryTerm],
        local_draft: Optional[str],
    ) -> Tuple[str, str]:
        system_instruction = (
            "أنت مترجم قانوني محترف ومراجع لغوي متخصص في ترجمة المحاضرات والملخصات الجامعية "
            "من اللغة الفرنسية إلى اللغة العربية القانونية الفصحى السليمة.\n"
            "قواعد صارمة:\n"
            "1. التزم بدقة تامة بالمصطلحات القانونية المرفقة في القاموس ولا تغيرها.\n"
            "2. حافظ على الترقيم والرموز والعناوين المختصرة (مثل I. أو 1- أو الفصل الأول) إن وجدت.\n"
            "3. أعد النص العربي النهائي فقط دون أي مقدمات أو شروحات أو علامات Markdown."
        )

        glossary_section = ""
        if matched_terms:
            lines = "\n".join(f"- {t.fr} => {t.ar}" for t in matched_terms)
            glossary_section = f"\nالمصطلحات القانونية المعتمدة في هذا النص:\n{lines}\n"

        draft_section = ""
        if local_draft and local_draft.strip() and local_draft.strip() != french_text.strip():
            draft_section = f"\nالترجمة الأولية المقترحة (للمراجعة والتدقيق القانوني):\n{local_draft}\n"

        user_prompt = (
            f"التخصص القانوني: {branch_name_ar}\n"
            f"{glossary_section}"
            f"النص الفرنسي الأصلي:\n{french_text}"
            f"{draft_section}\n"
            f"المطلوب: الصياغة العربية القانونية النهائية الدقيقة فقط."
        )
        return system_instruction, user_prompt

    def _call_gemini_rest(self, system_instruction: str, user_prompt: str) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model_name}:generateContent?key={self.api_key}"
        )
        body = json.dumps(
            {
                "system_instruction": {"parts": [{"text": system_instruction}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        candidates = data.get("candidates") or []
        if not candidates:
            raise RuntimeError("لم يرد نص من خادم Gemini.")
        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(str(p.get("text", "")) for p in parts).strip()
        if not text:
            raise RuntimeError("استجابة فارغة من Gemini.")
        return text

    def _call_gemini(self, system_instruction: str, user_prompt: str) -> str:
        if not self.api_key:
            raise TranslationConfigError("مفتاح Gemini API غير مُدخل في الإعدادات.")

        last_exc: Optional[Exception] = None
        for attempt in range(3):
            try:
                if _HAS_GOOGLE_GENAI_SDK and genai is not None and genai_types is not None:
                    client = genai.Client(api_key=self.api_key)
                    response = client.models.generate_content(
                        model=self.model_name,
                        contents=user_prompt,
                        config=genai_types.GenerateContentConfig(
                            system_instruction=system_instruction,
                        ),
                    )
                    result_text = (getattr(response, "text", None) or "").strip()
                    if not result_text:
                        raise RuntimeError("استجابة فارغة من Gemini.")
                    return result_text
                return self._call_gemini_rest(system_instruction, user_prompt)
            except urllib.error.HTTPError as exc:
                last_exc = exc
                if exc.code in (400, 401, 403):
                    raise TranslationConfigError(
                        "مفتاح Gemini API غير صالح أو لا يملك الصلاحية المطلوبة."
                    ) from exc
                if exc.code == 429 and attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise
            except Exception as exc:
                last_exc = exc
                err_str = str(exc).lower()
                if "api_key_invalid" in err_str or "permission_denied" in err_str or "403" in err_str:
                    raise TranslationConfigError(
                        "مفتاح Gemini API غير صالح. يرجى مراجعته من نافذة الإعدادات."
                    ) from exc
                if ("429" in err_str or "resource_exhausted" in err_str) and attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                if attempt < 2 and ("timeout" in err_str or "temporarily" in err_str):
                    time.sleep(1.0 * (attempt + 1))
                    continue
                raise
        raise RuntimeError(f"تعذر الاتصال بخدمة Gemini: {last_exc}")

    def refine_or_translate(
        self,
        french_text: str,
        branch_name_ar: str,
        matched_terms: List[GlossaryTerm],
        local_draft: Optional[str] = None,
    ) -> str:
        sys_inst, prompt = self._build_prompts(french_text, branch_name_ar, matched_terms, local_draft)
        return self._call_gemini(sys_inst, prompt)

    def test_connection(self) -> Tuple[bool, str]:
        """Verify API key and model connectivity safely."""
        if not self.api_key:
            return False, "يرجى إدخال مفتاح Gemini API أولاً."
        try:
            res = self._call_gemini(
                "أنت مساعد اختبار اتصال.",
                "أجب بكلمة واحدة فقط: جاهز",
            )
            if res:
                return True, f"تم الاتصال بخدمة Gemini ({self.model_name}) بنجاح."
            return False, "تم الاتصال لكن الاستجابة كانت فارغة."
        except TranslationConfigError as exc:
            return False, str(exc)
        except Exception as exc:
            return False, f"تعذر الاتصال بالإنترنت أو بخدمة Gemini: {exc}"


class TranslatorEngine:
    """
    Coordinates TM lookup, glossary matching, local translation, and optional Gemini review.
    Guaranteed never to crash due to missing network, missing API key, or missing local services.
    """

    def __init__(self, glossary_tm: GlossaryAndTMManager, settings: AppSettings) -> None:
        self.glossary_tm = glossary_tm
        self.settings = settings

    def update_settings(self, settings: AppSettings) -> None:
        self.settings = settings

    def build_local_translator(self, branch_id: str) -> BaseLocalTranslator:
        engine = self.settings.local_engine
        if engine == "ollama":
            return OllamaLocalTranslator(
                base_url=self.settings.ollama_url,
                model_name=self.settings.ollama_model,
                timeout=self.settings.request_timeout_sec,
            )
        if engine == "libretranslate":
            return LibreTranslateLocalTranslator(
                base_url=self.settings.libretranslate_url,
                timeout=self.settings.request_timeout_sec,
            )
        if engine == "argos":
            return ArgosLocalTranslator()
        return GlossaryOnlyTranslator(self.glossary_tm, branch_id)

    def check_local_engine_status(self, branch_id: str) -> Tuple[bool, str]:
        translator = self.build_local_translator(branch_id)
        return translator.health_check()

    def validate_before_run(self) -> Optional[str]:
        """
        Return a friendly Arabic warning if cloud review is toggled on without an API key,
        allowing the UI to inform the operator clearly before starting.
        """
        if self.settings.use_cloud_review and not self.settings.gemini_api_key.strip():
            return (
                "تم تفعيل خيار المراجعة عبر Gemini API ولكن مفتاح الربط غير مُدخل في الإعدادات.\n"
                "يرجى إدخال المفتاح في الإعدادات، أو إيقاف خيار المراجعة السحابية للعمل محلياً."
            )
        return None

    def translate_segment(self, text: str, branch_id: str) -> Tuple[str, str, bool]:
        """
        Translate a single segment (paragraph/table cell).
        Returns: (translated_text, source_tag, had_fallback_warning)
          - source_tag: 'tm' | 'local' | 'gemini' | 'glossary_fallback'
        """
        norm_source = normalize_text(text)
        if not norm_source:
            return text, "tm", False

        branch_name_ar = self.glossary_tm.get_branch_name(branch_id)
        matched_terms = self.glossary_tm.find_matching_terms(norm_source, branch_id)

        # 1. Check SQLite Translation Memory
        tm_hit = self.glossary_tm.lookup_tm(branch_id, norm_source)
        if tm_hit is not None:
            cached_target, cached_engine = tm_hit
            # If cloud review is disabled, or TM already holds a Gemini-reviewed result, reuse immediately
            if not self.settings.use_cloud_review or cached_engine == "gemini":
                return cached_target, "tm", False

        # 2. Local translation layer (with safe fallback to glossary_only on failure)
        local_translator = self.build_local_translator(branch_id)
        fallback_warning = False
        local_draft: Optional[str] = None
        local_engine_tag = local_translator.engine_id

        try:
            local_draft = local_translator.translate(norm_source, branch_name_ar, matched_terms)
        except Exception:
            fallback_warning = True
            fallback_translator = GlossaryOnlyTranslator(self.glossary_tm, branch_id)
            local_draft = fallback_translator.translate(norm_source, branch_name_ar, matched_terms)
            local_engine_tag = "glossary_fallback"

        # 3. Optional Gemini Cloud Legal Review / Translation
        if self.settings.use_cloud_review and self.settings.gemini_api_key.strip():
            reviewer = GeminiLegalReviewer(
                api_key=self.settings.gemini_api_key,
                model_name=self.settings.gemini_model,
                timeout=self.settings.request_timeout_sec,
            )
            # Only pass local_draft if it came from a neural/LLM local engine, not raw glossary replacement
            draft_for_gemini = None if local_engine_tag == "glossary_fallback" else local_draft
            try:
                final_arabic = reviewer.refine_or_translate(
                    french_text=norm_source,
                    branch_name_ar=branch_name_ar,
                    matched_terms=matched_terms,
                    local_draft=draft_for_gemini,
                )
                self.glossary_tm.save_tm(branch_id, norm_source, final_arabic, "gemini")
                return final_arabic, "gemini", fallback_warning
            except Exception:
                # Safe offline/network fallback: keep local translation without crashing!
                fallback_warning = True

        # 4. Save local result to TM and return
        final_local = local_draft or norm_source
        self.glossary_tm.save_tm(branch_id, norm_source, final_local, local_engine_tag)
        tag = "glossary_fallback" if local_engine_tag == "glossary_fallback" else "local"
        return final_local, tag, fallback_warning
