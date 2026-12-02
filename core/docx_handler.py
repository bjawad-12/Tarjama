"""
DOCX reader/writer that preserves document structure, tables, lists, and inline drawings
while applying proper Arabic Right-to-Left (RTL) direction and alignment.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph


class DocxProcessingError(Exception):
    """User-friendly Arabic error raised when reading/writing .docx fails."""


class TranslationCancelledError(Exception):
    """Raised cleanly when the operator cancels an active translation."""


@dataclass
class DocxTranslationReport:
    output_path: Path
    total_segments: int
    translated_segments: int
    tm_hits: int
    local_hits: int
    gemini_hits: int
    fallback_warnings: int


# Regex matching segments with no meaningful translatable letters (numbers/punctuation only)
_NON_TRANSLATABLE_RE = re.compile(r"^[\s\d\W_]+$", flags=re.UNICODE)
_HAS_LATIN_LETTER_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]")


def is_translatable_text(text: str) -> bool:
    """Return True if the paragraph text contains actual translatable letters."""
    stripped = (text or "").strip()
    if not stripped:
        return False
    if _NON_TRANSLATABLE_RE.match(stripped):
        return False
    return bool(_HAS_LATIN_LETTER_RE.search(stripped))


def _set_element_bool_prop(parent, tag_name: str, val: str = "1") -> None:
    """Set or update an OOXML boolean property like <w:bidi w:val='1'/> or <w:rtl w:val='1'/>."""
    existing = parent.find(qn(tag_name))
    if existing is None:
        existing = OxmlElement(tag_name)
        parent.append(existing)
    existing.set(qn("w:val"), val)


def apply_paragraph_rtl(paragraph: Paragraph) -> None:
    """
    Configure paragraph-level RTL (w:bidi), right alignment (preserving CENTER/JUSTIFY),
    and run-level RTL (w:rtl) + Complex Script font hints for crisp Arabic rendering in Word.
    """
    p_pr = paragraph._p.get_or_add_pPr()
    _set_element_bool_prop(p_pr, "w:bidi", "1")

    current_align = paragraph.alignment
    if current_align in (None, WD_ALIGN_PARAGRAPH.LEFT):
        paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    for run in paragraph.runs:
        r_pr = run._r.get_or_add_rPr()
        _set_element_bool_prop(r_pr, "w:rtl", "1")

        # Ensure Complex Script font hints mirror Latin font or default cleanly for Arabic
        r_fonts = r_pr.find(qn("w:rFonts"))
        if r_fonts is None:
            r_fonts = OxmlElement("w:rFonts")
            r_pr.insert(0, r_fonts)
        if not r_fonts.get(qn("w:cs")):
            latin_font = r_fonts.get(qn("w:ascii")) or r_fonts.get(qn("w:hAnsi")) or "Arial"
            r_fonts.set(qn("w:cs"), latin_font)

        # Mirror font size to Complex Script size (w:szCs) if w:sz is set
        sz = r_pr.find(qn("w:sz"))
        if sz is not None and r_pr.find(qn("w:szCs")) is None:
            sz_cs = OxmlElement("w:szCs")
            sz_cs.set(qn("w:val"), sz.get(qn("w:val"), "24"))
            r_pr.append(sz_cs)


def apply_table_rtl(table: Table) -> None:
    """Set Right-to-Left column order (<w:bidiVisual/>) on Word tables."""
    tbl_pr = table._tbl.tblPr
    if tbl_pr is not None and tbl_pr.find(qn("w:bidiVisual")) is None:
        tbl_pr.append(OxmlElement("w:bidiVisual"))


def _clear_run_text_nodes_only(run) -> None:
    """
    Remove only <w:t> text elements inside a run while preserving
    embedded images (<w:drawing>, <w:pict>), tabs, and line breaks.
    """
    for child in list(run._r):
        if child.tag == qn("w:t"):
            run._r.remove(child)


def replace_paragraph_text_preserving_style(paragraph: Paragraph, translated_text: str) -> None:
    """
    Write `translated_text` into the paragraph while keeping paragraph style,
    numbering/bullets, and primary run formatting + any embedded drawings intact.
    """
    runs = list(paragraph.runs)
    if not runs:
        paragraph.add_run(translated_text)
        apply_paragraph_rtl(paragraph)
        return

    # Pick the first run that contains non-empty text (or fallback to run 0)
    target_run = None
    for run in runs:
        if run.text and run.text.strip():
            target_run = run
            break
    if target_run is None:
        target_run = runs[0]

    # Clear <w:t> elements across runs without touching drawings/breaks
    for run in runs:
        _clear_run_text_nodes_only(run)

    # Set translated text on the target run via a clean <w:t> node
    t_elem = OxmlElement("w:t")
    t_elem.set(qn("xml:space"), "preserve")
    t_elem.text = translated_text
    target_run._r.append(t_elem)

    apply_paragraph_rtl(paragraph)


def _collect_table_paragraphs_and_tables(
    tables: List[Table],
    out_paragraphs: List[Paragraph],
    out_tables: List[Table],
) -> None:
    """Recursively collect paragraphs and nested tables from Word tables."""
    for table in tables:
        out_tables.append(table)
        for row in table.rows:
            for cell in row.cells:
                out_paragraphs.extend(cell.paragraphs)
                if cell.tables:
                    _collect_table_paragraphs_and_tables(cell.tables, out_paragraphs, out_tables)


def collect_document_elements(doc: Document) -> Tuple[List[Paragraph], List[Table]]:
    """
    Collect all body paragraphs, table cell paragraphs (including nested tables),
    and header/footer paragraphs in deterministic document order.
    """
    paragraphs: List[Paragraph] = []
    tables: List[Table] = []

    paragraphs.extend(doc.paragraphs)
    _collect_table_paragraphs_and_tables(doc.tables, paragraphs, tables)

    for section in doc.sections:
        for container in (section.header, section.footer):
            if container is not None:
                paragraphs.extend(container.paragraphs)
                _collect_table_paragraphs_and_tables(container.tables, paragraphs, tables)

    # Deduplicate merged table cells that python-docx may yield multiple times
    seen_p_ids: set[int] = set()
    unique_paragraphs: List[Paragraph] = []
    for p in paragraphs:
        elem_id = id(p._p)
        if elem_id not in seen_p_ids:
            seen_p_ids.add(elem_id)
            unique_paragraphs.append(p)

    seen_t_ids: set[int] = set()
    unique_tables: List[Table] = []
    for t in tables:
        elem_id = id(t._tbl)
        if elem_id not in seen_t_ids:
            seen_t_ids.add(elem_id)
            unique_tables.append(t)

    return unique_paragraphs, unique_tables


def translate_docx_file(
    input_path: Path,
    output_path: Path,
    branch_id: str,
    translate_fn: Callable[[str, str], Tuple[str, str, bool]],
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> DocxTranslationReport:
    """
    Translate a French .docx file into an RTL Arabic .docx file.

    `translate_fn(text, branch_id)` must return:
        (translated_text, source_tag, had_fallback_warning)
    where `source_tag` is one of: 'tm', 'local', 'gemini', 'glossary_fallback'.
    """
    if not input_path.exists() or not input_path.is_file():
        raise DocxProcessingError("تعذر العثور على ملف الوورد المحدد. يرجى التأكد من المسار.")

    if input_path.suffix.lower() != ".docx":
        raise DocxProcessingError("صيغة الملف غير مدعومة. يرجى اختيار ملف بصيغة (.docx) فقط.")

    try:
        doc = Document(str(input_path))
    except Exception as exc:
        raise DocxProcessingError(
            "تعذر فتح ملف الوورد. تأكد من أن الملف سليم وغير مفتوح في برنامج آخر أو محمي بكلمة مرور."
        ) from exc

    all_paragraphs, all_tables = collect_document_elements(doc)
    translatable_paragraphs = [p for p in all_paragraphs if is_translatable_text(p.text)]

    for table in all_tables:
        apply_table_rtl(table)

    total = len(translatable_paragraphs)
    tm_hits = 0
    local_hits = 0
    gemini_hits = 0
    fallback_warnings = 0
    translated_count = 0

    if progress_callback:
        progress_callback(0, total, "جاري تحليل فقرات وجداول الملف...")

    for idx, paragraph in enumerate(translatable_paragraphs, start=1):
        if cancel_event is not None and cancel_event.is_set():
            raise TranslationCancelledError("تم إيقاف عملية الترجمة بناءً على طلب المستخدم.")

        original_text = paragraph.text
        translated_text, source_tag, had_warning = translate_fn(original_text, branch_id)

        if source_tag == "tm":
            tm_hits += 1
        elif source_tag == "gemini":
            gemini_hits += 1
        else:
            local_hits += 1

        if had_warning:
            fallback_warnings += 1

        if translated_text and translated_text.strip():
            replace_paragraph_text_preserving_style(paragraph, translated_text)
            translated_count += 1
        else:
            apply_paragraph_rtl(paragraph)

        if progress_callback:
            progress_callback(idx, total, f"جاري ترجمة الفقرة {idx} من {total}...")

    # Also ensure non-empty Arabic/mixed paragraphs get RTL if needed
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(output_path))
    except PermissionError as exc:
        raise DocxProcessingError(
            "تعذر حفظ الملف المترجم لأن ملف الوجهة مفتوح حالياً في برنامج Word أو لا توجد صلاحية للكتابة."
        ) from exc
    except Exception as exc:
        raise DocxProcessingError(f"حدث خطأ غير متوقع أثناء حفظ الملف المترجم: {exc}") from exc

    return DocxTranslationReport(
        output_path=output_path,
        total_segments=total,
        translated_segments=translated_count,
        tm_hits=tm_hits,
        local_hits=local_hits,
        gemini_hits=gemini_hits,
        fallback_warnings=fallback_warnings,
    )
