"""
Per-branch JSON glossary management and SQLite Translation Memory (tm.db).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core.path_utils import (
    get_bundled_glossaries_dir,
    get_tm_db_path,
    get_user_glossaries_dir,
)

DEFAULT_BRANCH_ORDER = [
    "obligations_contracts",
    "commercial_law",
    "administrative_law",
    "procedures",
    "general",
]

DEFAULT_BRANCH_NAMES = {
    "obligations_contracts": "الالتزامات والعقود",
    "commercial_law": "القانون التجاري",
    "administrative_law": "القانون الإداري",
    "procedures": "الإجراءات",
    "general": "عام",
}


@dataclass(frozen=True)
class GlossaryTerm:
    fr: str
    ar: str
    is_user_added: bool = False


def normalize_text(text: str) -> str:
    """Normalize text consistently for TM hashing and glossary lookups."""
    normalized = unicodedata.normalize("NFC", text or "")
    normalized = (
        normalized.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u00a0", " ")
    )
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def compute_source_hash(text: str) -> str:
    """Compute a deterministic SHA-256 hash of normalized source text."""
    norm = normalize_text(text).lower()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


class GlossaryAndTMManager:
    """
    Manages:
      1. Bundled read-only JSON legal glossaries merged with writable user additions.
      2. Persistent SQLite Translation Memory (tm.db) keyed by legal branch & source hash.
    """

    def __init__(
        self,
        bundled_dir: Optional[Path] = None,
        user_glossary_dir: Optional[Path] = None,
        tm_db_path: Optional[Path] = None,
    ) -> None:
        self.bundled_dir = bundled_dir or get_bundled_glossaries_dir()
        self.user_glossary_dir = user_glossary_dir or get_user_glossaries_dir()
        self.tm_db_path = tm_db_path or get_tm_db_path()

        self._lock = threading.RLock()
        self._branch_names: Dict[str, str] = dict(DEFAULT_BRANCH_NAMES)
        self._glossaries: Dict[str, List[GlossaryTerm]] = {}

        self.user_glossary_dir.mkdir(parents=True, exist_ok=True)
        self._init_tm_db()
        self.reload_glossaries()

    # ------------------------------------------------------------------
    # Glossary management
    # ------------------------------------------------------------------
    def _load_glossary_file(self, path: Path) -> Tuple[Optional[str], Optional[str], List[Tuple[str, str]]]:
        if not path.exists():
            return None, None, []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None, None, []

        if not isinstance(data, dict):
            return None, None, []

        branch_id = str(data.get("branch_id") or path.stem).strip()
        branch_name_ar = str(data.get("branch_name_ar") or DEFAULT_BRANCH_NAMES.get(branch_id, branch_id)).strip()
        terms: List[Tuple[str, str]] = []
        raw_terms = data.get("terms", [])
        if isinstance(raw_terms, list):
            for item in raw_terms:
                if isinstance(item, dict):
                    fr = normalize_text(str(item.get("fr", "")))
                    ar = normalize_text(str(item.get("ar", "")))
                    if fr and ar:
                        terms.append((fr, ar))
        return branch_id, branch_name_ar, terms

    def reload_glossaries(self) -> None:
        """Load bundled glossaries and overlay user-added custom terms."""
        with self._lock:
            merged: Dict[str, Dict[str, GlossaryTerm]] = {}
            branch_names: Dict[str, str] = dict(DEFAULT_BRANCH_NAMES)

            # 1. Load bundled default glossaries
            if self.bundled_dir.exists():
                for json_file in sorted(self.bundled_dir.glob("*.json")):
                    branch_id, branch_name_ar, pairs = self._load_glossary_file(json_file)
                    if not branch_id:
                        continue
                    if branch_name_ar:
                        branch_names[branch_id] = branch_name_ar
                    bucket = merged.setdefault(branch_id, {})
                    for fr, ar in pairs:
                        bucket[fr.lower()] = GlossaryTerm(fr=fr, ar=ar, is_user_added=False)

            # 2. Overlay user-added glossaries (user terms override defaults)
            if self.user_glossary_dir.exists():
                for json_file in sorted(self.user_glossary_dir.glob("*.json")):
                    branch_id, branch_name_ar, pairs = self._load_glossary_file(json_file)
                    if not branch_id:
                        continue
                    if branch_name_ar and branch_id not in branch_names:
                        branch_names[branch_id] = branch_name_ar
                    bucket = merged.setdefault(branch_id, {})
                    for fr, ar in pairs:
                        bucket[fr.lower()] = GlossaryTerm(fr=fr, ar=ar, is_user_added=True)

            # Ensure all default branches exist even if bundled folder was empty
            for bid in DEFAULT_BRANCH_ORDER:
                merged.setdefault(bid, {})

            self._branch_names = branch_names
            self._glossaries = {
                bid: sorted(
                    terms_map.values(),
                    key=lambda t: len(t.fr),
                    reverse=True,
                )
                for bid, terms_map in merged.items()
            }

    def get_branches(self) -> List[Tuple[str, str]]:
        """Return ordered list of (branch_id, branch_name_ar)."""
        with self._lock:
            ordered_ids = [b for b in DEFAULT_BRANCH_ORDER if b in self._branch_names]
            extra_ids = sorted(b for b in self._branch_names if b not in DEFAULT_BRANCH_ORDER)
            return [(bid, self._branch_names[bid]) for bid in (ordered_ids + extra_ids)]

    def get_branch_name(self, branch_id: str) -> str:
        """Return Arabic display name for a branch_id."""
        with self._lock:
            return self._branch_names.get(branch_id, branch_id)

    def get_branch_id_by_name(self, branch_name_ar: str) -> str:
        """Resolve branch_id from its Arabic display name."""
        with self._lock:
            for bid, name in self._branch_names.items():
                if name == branch_name_ar:
                    return bid
            return "general"

    def get_terms_for_branch(self, branch_id: str, include_general: bool = True) -> List[GlossaryTerm]:
        """Return terms for the given branch (optionally merged with 'general')."""
        with self._lock:
            seen: set[str] = set()
            combined: List[GlossaryTerm] = []
            for term in self._glossaries.get(branch_id, []):
                key = term.fr.lower()
                if key not in seen:
                    seen.add(key)
                    combined.append(term)
            if include_general and branch_id != "general":
                for term in self._glossaries.get("general", []):
                    key = term.fr.lower()
                    if key not in seen:
                        seen.add(key)
                        combined.append(term)
            combined.sort(key=lambda t: len(t.fr), reverse=True)
            return combined

    def add_term(self, branch_id: str, fr_term: str, ar_term: str) -> GlossaryTerm:
        """Add or update a French->Arabic legal term in the writable user glossary."""
        fr_clean = normalize_text(fr_term)
        ar_clean = normalize_text(ar_term)
        if not fr_clean or not ar_clean:
            raise ValueError("يجب إدخال المصطلح الفرنسي وترجمته العربية.")

        with self._lock:
            branch_id = branch_id if branch_id in self._branch_names else "general"
            user_file = self.user_glossary_dir / f"{branch_id}.json"

            existing_terms: List[Dict[str, str]] = []
            if user_file.exists():
                try:
                    raw = json.loads(user_file.read_text(encoding="utf-8"))
                    if isinstance(raw, dict) and isinstance(raw.get("terms"), list):
                        for entry in raw["terms"]:
                            if isinstance(entry, dict) and entry.get("fr") and entry.get("ar"):
                                existing_terms.append(
                                    {
                                        "fr": normalize_text(str(entry["fr"])),
                                        "ar": normalize_text(str(entry["ar"])),
                                    }
                                )
                except (OSError, ValueError):
                    existing_terms = []

            updated = False
            for entry in existing_terms:
                if entry["fr"].lower() == fr_clean.lower():
                    entry["fr"] = fr_clean
                    entry["ar"] = ar_clean
                    updated = True
                    break
            if not updated:
                existing_terms.append({"fr": fr_clean, "ar": ar_clean})

            payload = {
                "branch_id": branch_id,
                "branch_name_ar": self.get_branch_name(branch_id),
                "terms": existing_terms,
            }
            temp_file = user_file.with_suffix(".json.tmp")
            temp_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temp_file, user_file)

            self.reload_glossaries()
            return GlossaryTerm(fr=fr_clean, ar=ar_clean, is_user_added=True)

    def find_matching_terms(self, text: str, branch_id: str) -> List[GlossaryTerm]:
        """
        Find all glossary terms occurring in `text` for the given legal branch
        (plus general legal terms), matching whole words/phrases longest-first.
        """
        norm_text = normalize_text(text)
        if not norm_text:
            return []

        candidates = self.get_terms_for_branch(branch_id, include_general=True)
        matched: List[GlossaryTerm] = []
        occupied_spans: List[Tuple[int, int]] = []

        for term in candidates:
            pattern = r"(?<![\wÀ-ÿ])" + re.escape(term.fr) + r"(?![\wÀ-ÿ])"
            for match in re.finditer(pattern, norm_text, flags=re.IGNORECASE):
                start, end = match.span()
                overlaps = any(not (end <= s or start >= e) for s, e in occupied_spans)
                if not overlaps:
                    occupied_spans.append((start, end))
                    matched.append(term)
                    break

        return matched

    def apply_glossary_fallback(self, text: str, branch_id: str) -> str:
        """
        Offline zero-dependency fallback: replaces recognized French legal phrases
        with their Arabic legal equivalents, longest phrases first.
        """
        norm_text = normalize_text(text)
        if not norm_text:
            return text

        candidates = self.get_terms_for_branch(branch_id, include_general=True)
        # Exact whole-segment match first
        norm_lower = norm_text.lower()
        for term in candidates:
            if term.fr.lower() == norm_lower:
                return term.ar

        # Replace using placeholder tokens first so earlier Arabic text isn't re-matched
        result = norm_text
        replacements: List[Tuple[str, str]] = []
        for idx, term in enumerate(candidates):
            pattern = r"(?<![\wÀ-ÿ])" + re.escape(term.fr) + r"(?![\wÀ-ÿ])"
            if re.search(pattern, result, flags=re.IGNORECASE):
                token = f"__GLOSS_{idx}__"
                result = re.sub(pattern, token, result, flags=re.IGNORECASE)
                replacements.append((token, term.ar))

        for token, ar_value in replacements:
            result = result.replace(token, ar_value)
        return result

    def get_glossary_count(self, branch_id: Optional[str] = None) -> int:
        with self._lock:
            if branch_id:
                return len(self._glossaries.get(branch_id, []))
            return sum(len(v) for v in self._glossaries.values())

    # ------------------------------------------------------------------
    # SQLite Translation Memory (tm.db)
    # ------------------------------------------------------------------
    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.tm_db_path), timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_tm_db(self) -> None:
        self.tm_db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            with self._get_connection() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS translation_memory (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        branch_id TEXT NOT NULL,
                        source_hash TEXT NOT NULL,
                        source_text TEXT NOT NULL,
                        target_text TEXT NOT NULL,
                        engine_used TEXT NOT NULL,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE(branch_id, source_hash)
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_tm_branch_hash
                    ON translation_memory(branch_id, source_hash)
                    """
                )
                conn.commit()

    def lookup_tm(self, branch_id: str, source_text: str) -> Optional[Tuple[str, str]]:
        """
        Look up a cached translation in tm.db by branch_id and normalized source hash.
        Returns (target_text, engine_used) or None.
        """
        norm = normalize_text(source_text)
        if not norm:
            return None
        source_hash = compute_source_hash(norm)
        with self._lock:
            try:
                with self._get_connection() as conn:
                    row = conn.execute(
                        """
                        SELECT target_text, engine_used
                        FROM translation_memory
                        WHERE branch_id = ? AND source_hash = ?
                        """,
                        (branch_id, source_hash),
                    ).fetchone()
                    if row:
                        return str(row["target_text"]), str(row["engine_used"])
            except sqlite3.Error:
                return None
        return None

    def save_tm(self, branch_id: str, source_text: str, target_text: str, engine_used: str) -> None:
        """Insert or update a translation entry in tm.db."""
        norm_source = normalize_text(source_text)
        norm_target = target_text.strip()
        if not norm_source or not norm_target:
            return
        source_hash = compute_source_hash(norm_source)
        with self._lock:
            try:
                with self._get_connection() as conn:
                    conn.execute(
                        """
                        INSERT INTO translation_memory (branch_id, source_hash, source_text, target_text, engine_used, updated_at)
                        VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                        ON CONFLICT(branch_id, source_hash) DO UPDATE SET
                            target_text = excluded.target_text,
                            engine_used = excluded.engine_used,
                            updated_at = CURRENT_TIMESTAMP
                        """,
                        (branch_id, source_hash, norm_source, norm_target, engine_used),
                    )
                    conn.commit()
            except sqlite3.Error:
                pass

    def get_tm_count(self) -> int:
        """Return total number of segments cached in tm.db."""
        with self._lock:
            try:
                with self._get_connection() as conn:
                    row = conn.execute("SELECT COUNT(*) AS cnt FROM translation_memory").fetchone()
                    return int(row["cnt"]) if row else 0
            except sqlite3.Error:
                return 0

    def clear_tm(self) -> None:
        """Delete all entries from tm.db."""
        with self._lock:
            try:
                with self._get_connection() as conn:
                    conn.execute("DELETE FROM translation_memory")
                    conn.commit()
            except sqlite3.Error:
                pass
