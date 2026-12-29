"""SQLite3 persistence layer for Lexis i+1."""

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union

from tutor.models import SRSCard
from tutor.srs import get_due_cards


class Storage:
    """Thread-safe SQLite storage helper (opens short-lived connections per call)."""

    def __init__(self, db_path: Union[str, Path]):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS profile (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    cefr_level TEXT NOT NULL DEFAULT 'A2',
                    diagnostic_completed INTEGER NOT NULL DEFAULT 0,
                    diagnostic_score INTEGER,
                    streak_days INTEGER NOT NULL DEFAULT 0,
                    last_study_date TEXT
                );

                CREATE TABLE IF NOT EXISTS settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    gemini_api_key TEXT,
                    ai_provider TEXT NOT NULL DEFAULT 'openrouter',
                    ai_model TEXT NOT NULL DEFAULT 'google/gemini-2.0-flash-001',
                    api_key TEXT,
                    openrouter_api_key TEXT,
                    openrouter_model TEXT NOT NULL DEFAULT 'google/gemini-2.0-flash-001',
                    gemini_direct_api_key TEXT,
                    gemini_model TEXT NOT NULL DEFAULT 'gemini-2.5-flash',
                    primary_provider TEXT NOT NULL DEFAULT 'openrouter',
                    secondary_provider TEXT NOT NULL DEFAULT 'gemini',
                    ai_enabled INTEGER NOT NULL DEFAULT 0,
                    working_models_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS vocabulary (
                    lemma TEXT PRIMARY KEY,
                    pt_meaning TEXT NOT NULL DEFAULT '',
                    pos TEXT NOT NULL DEFAULT 'word',
                    cefr TEXT NOT NULL DEFAULT 'A2',
                    status TEXT NOT NULL DEFAULT 'known',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS topic_progress (
                    topic_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    best_score REAL NOT NULL DEFAULT 0.0,
                    attempts_count INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY,
                    topic_id TEXT NOT NULL,
                    exercise_ids_json TEXT NOT NULL,
                    hints_used_json TEXT NOT NULL DEFAULT '[]',
                    completed INTEGER NOT NULL DEFAULT 0,
                    mastered INTEGER NOT NULL DEFAULT 0,
                    score REAL NOT NULL DEFAULT 0.0,
                    review_items_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    completed_at TEXT
                );

                CREATE TABLE IF NOT EXISTS attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    exercise_id TEXT NOT NULL,
                    user_answer TEXT NOT NULL,
                    is_correct INTEGER NOT NULL,
                    used_hint INTEGER NOT NULL,
                    error_type TEXT,
                    grammar_tags_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS srs_cards (
                    item_key TEXT PRIMARY KEY,
                    item_type TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    interval_days INTEGER NOT NULL,
                    ease_factor REAL NOT NULL,
                    repetitions INTEGER NOT NULL,
                    lapses INTEGER NOT NULL,
                    due_at TEXT NOT NULL,
                    last_reviewed_at TEXT,
                    context_sentence TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS ai_practice_sessions (
                    id TEXT PRIMARY KEY,
                    topic_filter TEXT,
                    questions_json TEXT NOT NULL,
                    answers_json TEXT NOT NULL DEFAULT '{}',
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    completed INTEGER NOT NULL DEFAULT 0,
                    score REAL NOT NULL DEFAULT 0.0,
                    srs_added_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    completed_at TEXT
                );

                CREATE TABLE IF NOT EXISTS event_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    level TEXT NOT NULL,
                    source TEXT NOT NULL,
                    message TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                """
            )
            conn.execute(
                "INSERT OR IGNORE INTO profile (id, cefr_level, diagnostic_completed, streak_days) VALUES (1, 'A2', 0, 0)"
            )
            # Idempotent migration for legacy databases lacking OpenRouter or dual-key columns
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(settings)").fetchall()}
            if "ai_provider" not in cols:
                conn.execute("ALTER TABLE settings ADD COLUMN ai_provider TEXT NOT NULL DEFAULT 'openrouter'")
            if "ai_model" not in cols:
                conn.execute(
                    "ALTER TABLE settings ADD COLUMN ai_model TEXT NOT NULL DEFAULT 'google/gemini-2.0-flash-001'"
                )
            if "api_key" not in cols:
                conn.execute("ALTER TABLE settings ADD COLUMN api_key TEXT")
                conn.execute("UPDATE settings SET api_key = gemini_api_key WHERE api_key IS NULL AND gemini_api_key IS NOT NULL")
            if "openrouter_api_key" not in cols:
                conn.execute("ALTER TABLE settings ADD COLUMN openrouter_api_key TEXT")
            if "openrouter_model" not in cols:
                conn.execute(
                    "ALTER TABLE settings ADD COLUMN openrouter_model TEXT NOT NULL DEFAULT 'google/gemini-2.0-flash-001'"
                )
            if "gemini_direct_api_key" not in cols:
                conn.execute("ALTER TABLE settings ADD COLUMN gemini_direct_api_key TEXT")
            if "gemini_model" not in cols:
                conn.execute(
                    "ALTER TABLE settings ADD COLUMN gemini_model TEXT NOT NULL DEFAULT 'gemini-2.5-flash'"
                )
            if "primary_provider" not in cols:
                conn.execute("ALTER TABLE settings ADD COLUMN primary_provider TEXT NOT NULL DEFAULT 'openrouter'")
            if "secondary_provider" not in cols:
                conn.execute("ALTER TABLE settings ADD COLUMN secondary_provider TEXT NOT NULL DEFAULT 'gemini'")
            if "working_models_json" not in cols:
                conn.execute("ALTER TABLE settings ADD COLUMN working_models_json TEXT NOT NULL DEFAULT '{}'")

            conn.execute(
                """
                INSERT OR IGNORE INTO settings (
                    id, gemini_api_key, ai_provider, ai_model, api_key,
                    openrouter_api_key, openrouter_model, gemini_direct_api_key, gemini_model,
                    primary_provider, secondary_provider, ai_enabled
                ) VALUES (1, NULL, 'openrouter', 'google/gemini-2.0-flash-001', NULL, NULL, 'google/gemini-2.0-flash-001', NULL, 'gemini-2.5-flash', 'openrouter', 'gemini', 0)
                """
            )
            # Migrate any legacy single key/model into its corresponding provider slot
            row = conn.execute(
                "SELECT ai_provider, ai_model, api_key, gemini_api_key, openrouter_api_key, gemini_direct_api_key FROM settings WHERE id = 1"
            ).fetchone()
            legacy_key = row["api_key"] or row["gemini_api_key"]
            legacy_prov = (row["ai_provider"] or "openrouter").strip().lower()
            if legacy_key and not row["openrouter_api_key"] and not row["gemini_direct_api_key"]:
                if legacy_prov == "gemini":
                    conn.execute(
                        "UPDATE settings SET gemini_direct_api_key = ?, primary_provider = 'gemini', secondary_provider = 'openrouter' WHERE id = 1",
                        (legacy_key,),
                    )
                    if row["ai_model"] and "/" not in row["ai_model"]:
                        conn.execute("UPDATE settings SET gemini_model = ? WHERE id = 1", (row["ai_model"],))
                else:
                    conn.execute(
                        "UPDATE settings SET openrouter_api_key = ?, openrouter_model = ?, primary_provider = 'openrouter', secondary_provider = 'gemini' WHERE id = 1",
                        (legacy_key, row["ai_model"] or "google/gemini-2.0-flash-001"),
                    )
            conn.commit()

    # ---------- Profile ----------
    def get_profile(self) -> Dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM profile WHERE id = 1").fetchone()
        return {
            "cefr_level": row["cefr_level"],
            "diagnostic_completed": bool(row["diagnostic_completed"]),
            "diagnostic_score": row["diagnostic_score"],
            "streak_days": row["streak_days"],
            "last_study_date": row["last_study_date"],
        }

    def update_profile(
        self,
        cefr_level: Optional[str] = None,
        diagnostic_completed: Optional[bool] = None,
        diagnostic_score: Optional[int] = None,
    ) -> Dict[str, Any]:
        with self._connect() as conn:
            if cefr_level is not None:
                conn.execute("UPDATE profile SET cefr_level = ? WHERE id = 1", (cefr_level,))
            if diagnostic_completed is not None:
                conn.execute(
                    "UPDATE profile SET diagnostic_completed = ? WHERE id = 1",
                    (1 if diagnostic_completed else 0,),
                )
            if diagnostic_score is not None:
                conn.execute("UPDATE profile SET diagnostic_score = ? WHERE id = 1", (diagnostic_score,))
            conn.commit()
        return self.get_profile()

    def record_study_day(self, today_str: Optional[str] = None) -> Dict[str, Any]:
        if today_str is None:
            today_str = datetime.now(timezone.utc).date().isoformat()
        with self._connect() as conn:
            row = conn.execute("SELECT streak_days, last_study_date FROM profile WHERE id = 1").fetchone()
            last_date = row["last_study_date"]
            streak = row["streak_days"]
            if last_date == today_str:
                return self.get_profile()
            today_dt = datetime.fromisoformat(today_str).date()
            if last_date:
                prev_dt = datetime.fromisoformat(last_date).date()
                if today_dt == prev_dt + timedelta(days=1):
                    streak += 1
                else:
                    streak = 1
            else:
                streak = 1
            conn.execute(
                "UPDATE profile SET streak_days = ?, last_study_date = ? WHERE id = 1",
                (streak, today_str),
            )
            conn.commit()
        return self.get_profile()

    # ---------- Settings ----------
    @staticmethod
    def _mask_key(key: Optional[str]) -> str:
        val = key or ""
        if not val:
            return ""
        return val[:4] + "..." if len(val) > 4 else "****"

    def get_settings_internal(self) -> Dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT gemini_api_key, api_key, ai_provider, ai_model,
                       openrouter_api_key, openrouter_model,
                       gemini_direct_api_key, gemini_model,
                       primary_provider, secondary_provider, ai_enabled
                FROM settings WHERE id = 1
                """
            ).fetchone()

        primary = (row["primary_provider"] or row["ai_provider"] or "openrouter").strip().lower()
        if primary not in {"openrouter", "gemini"}:
            primary = "openrouter"
        secondary = (row["secondary_provider"] or "none").strip().lower()
        if secondary not in {"openrouter", "gemini", "none"} or secondary == primary:
            secondary = "none"

        or_key = row["openrouter_api_key"]
        or_model = row["openrouter_model"] or "google/gemini-2.0-flash-001"
        gem_key = row["gemini_direct_api_key"]
        gem_model = row["gemini_model"] or "gemini-2.5-flash"

        effective_key = gem_key if primary == "gemini" else or_key
        effective_model = gem_model if primary == "gemini" else or_model

        return {
            "api_key": effective_key,
            "gemini_api_key": effective_key,
            "ai_provider": primary,
            "ai_model": effective_model,
            "primary_provider": primary,
            "secondary_provider": secondary,
            "openrouter_api_key": or_key,
            "openrouter_model": or_model,
            "gemini_direct_api_key": gem_key,
            "gemini_model": gem_model,
            "ai_enabled": bool(row["ai_enabled"]),
        }

    def get_working_models(self) -> Dict[str, List[str]]:
        with self._connect() as conn:
            row = conn.execute("SELECT working_models_json FROM settings WHERE id = 1").fetchone()
        raw = row["working_models_json"] if row else "{}"
        try:
            parsed = json.loads(raw or "{}")
        except (TypeError, ValueError):
            parsed = {}
        if not isinstance(parsed, dict):
            parsed = {}
        out: Dict[str, List[str]] = {"openrouter": [], "gemini": []}
        for prov in ("openrouter", "gemini"):
            items = parsed.get(prov)
            if isinstance(items, list):
                out[prov] = [str(m).strip() for m in items if str(m).strip()]
        return out

    def record_working_model(self, provider: str, model: str, limit: int = 20) -> Dict[str, List[str]]:
        prov = str(provider or "").strip().lower()
        mod = str(model or "").strip()
        models = self.get_working_models()
        if prov not in {"openrouter", "gemini"} or not mod:
            return models
        updated = [mod] + [m for m in models[prov] if m != mod]
        models[prov] = updated[:limit]
        with self._connect() as conn:
            conn.execute(
                "UPDATE settings SET working_models_json = ? WHERE id = 1",
                (json.dumps(models),),
            )
            conn.commit()
        return models

    def get_settings_public(self) -> Dict[str, Any]:
        raw = self.get_settings_internal()
        key = raw["api_key"] or ""
        or_key = raw["openrouter_api_key"] or ""
        gem_key = raw["gemini_direct_api_key"] or ""
        return {
            "ai_provider": raw["primary_provider"],
            "ai_model": raw["ai_model"],
            "primary_provider": raw["primary_provider"],
            "secondary_provider": raw["secondary_provider"],
            "has_api_key": bool(key or or_key or gem_key),
            "key_preview": self._mask_key(key),
            "ai_enabled": raw["ai_enabled"],
            "working_models": self.get_working_models(),
            "providers": {
                "openrouter": {
                    "has_api_key": bool(or_key),
                    "key_preview": self._mask_key(or_key),
                    "model": raw["openrouter_model"],
                },
                "gemini": {
                    "has_api_key": bool(gem_key),
                    "key_preview": self._mask_key(gem_key),
                    "model": raw["gemini_model"],
                },
            },
        }

    def set_settings(
        self,
        api_key: Optional[str] = None,
        gemini_api_key: Optional[str] = None,
        ai_provider: Optional[str] = None,
        ai_model: Optional[str] = None,
        ai_enabled: Optional[bool] = None,
        clear_api_key: bool = False,
        openrouter_api_key: Optional[str] = None,
        openrouter_model: Optional[str] = None,
        gemini_direct_api_key: Optional[str] = None,
        gemini_model: Optional[str] = None,
        primary_provider: Optional[str] = None,
        secondary_provider: Optional[str] = None,
        clear_provider: Optional[str] = None,
    ) -> Dict[str, Any]:
        current = self.get_settings_internal()
        target_prov = current["primary_provider"]
        if ai_provider is not None:
            cand = ai_provider.strip().lower()
            if cand not in {"openrouter", "gemini"}:
                raise ValueError(f"Unsupported AI provider: {ai_provider}")
            target_prov = cand

        new_primary = current["primary_provider"]
        if primary_provider is not None:
            cand_p = primary_provider.strip().lower()
            if cand_p not in {"openrouter", "gemini"}:
                raise ValueError(f"Unsupported primary provider: {primary_provider}")
            new_primary = cand_p
        elif ai_provider is not None:
            new_primary = target_prov

        new_secondary = current["secondary_provider"]
        if secondary_provider is not None:
            cand_s = secondary_provider.strip().lower()
            if cand_s not in {"openrouter", "gemini", "none"}:
                raise ValueError(f"Unsupported secondary provider: {secondary_provider}")
            new_secondary = cand_s
        if new_secondary == new_primary:
            new_secondary = "none"

        or_key = current["openrouter_api_key"]
        gem_key = current["gemini_direct_api_key"]
        or_model = current["openrouter_model"]
        gem_model = current["gemini_model"]

        # Explicit per-provider updates
        if openrouter_api_key is not None and openrouter_api_key.strip():
            or_key = openrouter_api_key.strip()
        if openrouter_model is not None and openrouter_model.strip():
            or_model = openrouter_model.strip()
        if gemini_direct_api_key is not None and gemini_direct_api_key.strip():
            gem_key = gemini_direct_api_key.strip()
        if gemini_model is not None and gemini_model.strip():
            gem_model = gemini_model.strip()

        # Legacy single-field updates route to target_prov without clobbering the other slot
        legacy_key = api_key if (api_key is not None and api_key.strip()) else gemini_api_key
        if clear_api_key:
            cp = (clear_provider or "").strip().lower()
            if cp == "openrouter":
                or_key = None
            elif cp == "gemini":
                gem_key = None
            else:
                or_key = None
                gem_key = None
        elif legacy_key is not None and legacy_key.strip():
            if target_prov == "gemini":
                gem_key = legacy_key.strip()
            else:
                or_key = legacy_key.strip()

        if ai_model is not None and ai_model.strip():
            if target_prov == "gemini":
                if "/" not in ai_model.strip():
                    gem_model = ai_model.strip()
            else:
                or_model = ai_model.strip()

        effective_key = gem_key if new_primary == "gemini" else or_key
        effective_model = gem_model if new_primary == "gemini" else or_model
        new_enabled = current["ai_enabled"] if ai_enabled is None else bool(ai_enabled)

        with self._connect() as conn:
            conn.execute(
                """
                UPDATE settings
                SET ai_provider = ?, ai_model = ?, api_key = ?, gemini_api_key = ?,
                    openrouter_api_key = ?, openrouter_model = ?,
                    gemini_direct_api_key = ?, gemini_model = ?,
                    primary_provider = ?, secondary_provider = ?,
                    ai_enabled = ?
                WHERE id = 1
                """,
                (
                    new_primary,
                    effective_model,
                    effective_key,
                    effective_key,
                    or_key,
                    or_model,
                    gem_key,
                    gem_model,
                    new_primary,
                    new_secondary,
                    1 if new_enabled else 0,
                ),
            )
            conn.commit()
        return self.get_settings_public()

    # ---------- Vocabulary ----------
    def seed_vocabulary(self, rows: Iterable[Tuple[str, str, str, str, str]], overwrite: bool = False) -> None:
        now = datetime.now(timezone.utc).isoformat()
        sql = (
            "INSERT OR REPLACE INTO vocabulary (lemma, pt_meaning, pos, cefr, status, updated_at) VALUES (?, ?, ?, ?, ?, ?)"
            if overwrite
            else "INSERT OR IGNORE INTO vocabulary (lemma, pt_meaning, pos, cefr, status, updated_at) VALUES (?, ?, ?, ?, ?, ?)"
        )
        payload = [(l.lower(), pt, pos, cefr, status, now) for (l, pt, pos, cefr, status) in rows]
        with self._connect() as conn:
            conn.executemany(sql, payload)
            conn.commit()

    def get_known_words(self) -> Set[str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT lemma FROM vocabulary WHERE status = 'known'").fetchall()
        return {r["lemma"] for r in rows}

    def get_translations_map(self) -> Dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT lemma, pt_meaning FROM vocabulary").fetchall()
        return {r["lemma"]: r["pt_meaning"] for r in rows if r["pt_meaning"]}

    def get_word(self, lemma: str) -> Optional[Dict[str, Any]]:
        low = lemma.strip().lower()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM vocabulary WHERE lemma = ?", (low,)).fetchone()
        if not row:
            return None
        return dict(row)

    def set_word_status(
        self,
        lemma: str,
        status: str,
        pt_meaning: Optional[str] = None,
        pos: str = "word",
        cefr: str = "A2",
    ) -> Dict[str, Any]:
        if status not in {"known", "learning", "unknown"}:
            raise ValueError(f"Invalid vocab status: {status}")
        low = lemma.strip().lower()
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            existing = conn.execute("SELECT * FROM vocabulary WHERE lemma = ?", (low,)).fetchone()
            if existing:
                new_pt = pt_meaning if pt_meaning is not None else existing["pt_meaning"]
                conn.execute(
                    "UPDATE vocabulary SET status = ?, pt_meaning = ?, updated_at = ? WHERE lemma = ?",
                    (status, new_pt, now, low),
                )
            else:
                conn.execute(
                    "INSERT INTO vocabulary (lemma, pt_meaning, pos, cefr, status, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (low, pt_meaning or "", pos, cefr, status, now),
                )
            conn.commit()
            row = conn.execute("SELECT * FROM vocabulary WHERE lemma = ?", (low,)).fetchone()
        return dict(row)

    def list_vocabulary(
        self,
        status: Optional[str] = None,
        query: Optional[str] = None,
        limit: int = 500,
        sort_by: str = "lemma",
        sort_dir: str = "asc",
    ) -> List[Dict[str, Any]]:
        clauses = []
        params: List[Any] = []
        if status and status in {"known", "learning", "unknown"}:
            clauses.append("status = ?")
            params.append(status)
        if query and query.strip():
            q = f"%{query.strip().lower()}%"
            clauses.append("(LOWER(lemma) LIKE ? OR LOWER(pt_meaning) LIKE ?)")
            params.extend([q, q])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        direction = "DESC" if str(sort_dir or "asc").strip().lower() == "desc" else "ASC"
        key = str(sort_by or "lemma").strip().lower()
        if key == "pt_meaning":
            order_by = f"LOWER(pt_meaning) {direction}, LOWER(lemma) ASC"
        elif key == "cefr":
            cefr_expr = (
                "CASE UPPER(cefr) "
                "WHEN 'A1' THEN 10 "
                "WHEN 'A2-' THEN 19 WHEN 'A2' THEN 20 WHEN 'A2+' THEN 21 "
                "WHEN 'B1-' THEN 29 WHEN 'B1' THEN 30 WHEN 'B1+' THEN 31 "
                "WHEN 'B2-' THEN 39 WHEN 'B2' THEN 40 WHEN 'B2+' THEN 41 "
                "WHEN 'C1' THEN 50 WHEN 'C2' THEN 60 ELSE 99 END"
            )
            order_by = f"{cefr_expr} {direction}, LOWER(lemma) ASC"
        else:
            order_by = f"LOWER(lemma) {direction}"

        sql = f"SELECT lemma, pt_meaning, pos, cefr, status, updated_at FROM vocabulary {where} ORDER BY {order_by} LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def get_vocab_counts(self) -> Dict[str, int]:
        with self._connect() as conn:
            rows = conn.execute("SELECT status, COUNT(*) AS cnt FROM vocabulary GROUP BY status").fetchall()
        counts = {"known": 0, "learning": 0, "unknown": 0, "total": 0}
        for r in rows:
            counts[r["status"]] = r["cnt"]
            counts["total"] += r["cnt"]
        return counts

    # ---------- Topic progress ----------
    def set_topic_progress(
        self,
        topic_id: str,
        status: str,
        best_score: Optional[float] = None,
        increment_attempts: bool = False,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT status, best_score, attempts_count FROM topic_progress WHERE topic_id = ?",
                (topic_id,),
            ).fetchone()
            if existing:
                new_status = "mastered" if existing["status"] == "mastered" else status
                new_best = max(existing["best_score"], best_score) if best_score is not None else existing["best_score"]
                new_attempts = existing["attempts_count"] + (1 if increment_attempts else 0)
                conn.execute(
                    "UPDATE topic_progress SET status = ?, best_score = ?, attempts_count = ?, updated_at = ? WHERE topic_id = ?",
                    (new_status, new_best, new_attempts, now, topic_id),
                )
            else:
                conn.execute(
                    "INSERT INTO topic_progress (topic_id, status, best_score, attempts_count, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (topic_id, status, best_score or 0.0, 1 if increment_attempts else 0, now),
                )
            conn.commit()

    def reset_topic_progress(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM topic_progress")
            conn.commit()

    def get_topic_progress_map(self) -> Dict[str, Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM topic_progress").fetchall()
        return {r["topic_id"]: dict(r) for r in rows}

    # ---------- Sessions & Attempts ----------
    def create_session(self, topic_id: str, exercise_ids: List[str]) -> str:
        sid = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions (id, topic_id, exercise_ids_json, hints_used_json, created_at) VALUES (?, ?, ?, '[]', ?)",
                (sid, topic_id, json.dumps(exercise_ids), now),
            )
            conn.commit()
        return sid

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            return None
        return {
            "id": row["id"],
            "topic_id": row["topic_id"],
            "exercise_ids": json.loads(row["exercise_ids_json"]),
            "hints_used": json.loads(row["hints_used_json"]),
            "completed": bool(row["completed"]),
            "mastered": bool(row["mastered"]),
            "score": row["score"],
            "review_items": json.loads(row["review_items_json"]),
            "created_at": row["created_at"],
            "completed_at": row["completed_at"],
        }

    def mark_hint_used(self, session_id: str, exercise_id: str) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT hints_used_json FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if not row:
                return
            hints = set(json.loads(row["hints_used_json"]))
            hints.add(exercise_id)
            conn.execute(
                "UPDATE sessions SET hints_used_json = ? WHERE id = ?",
                (json.dumps(sorted(hints)), session_id),
            )
            conn.commit()

    def append_exercise_to_session(self, session_id: str, exercise_id: str) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT exercise_ids_json FROM sessions WHERE id = ?", (session_id,)).fetchone()
            if not row:
                return
            ex_ids = json.loads(row["exercise_ids_json"])
            if exercise_id not in ex_ids:
                ex_ids.append(exercise_id)
                conn.execute(
                    "UPDATE sessions SET exercise_ids_json = ? WHERE id = ?",
                    (json.dumps(ex_ids), session_id),
                )
                conn.commit()

    def record_attempt(
        self,
        session_id: str,
        exercise_id: str,
        user_answer: str,
        is_correct: bool,
        used_hint: bool,
        error_type: Optional[str],
        grammar_tags: List[str],
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO attempts (session_id, exercise_id, user_answer, is_correct, used_hint, error_type, grammar_tags_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    exercise_id,
                    user_answer,
                    1 if is_correct else 0,
                    1 if used_hint else 0,
                    error_type,
                    json.dumps(grammar_tags),
                    now,
                ),
            )
            conn.commit()

    def get_session_attempts(self, session_id: str) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM attempts WHERE session_id = ? ORDER BY id ASC",
                (session_id,),
            ).fetchall()
        return [
            {
                "id": r["id"],
                "session_id": r["session_id"],
                "exercise_id": r["exercise_id"],
                "user_answer": r["user_answer"],
                "is_correct": bool(r["is_correct"]),
                "used_hint": bool(r["used_hint"]),
                "error_type": r["error_type"],
                "grammar_tags": json.loads(r["grammar_tags_json"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def complete_session(
        self,
        session_id: str,
        score: float,
        mastered: bool,
        review_items: List[str],
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE sessions
                SET completed = 1, mastered = ?, score = ?, review_items_json = ?, completed_at = ?
                WHERE id = ?
                """,
                (1 if mastered else 0, score, json.dumps(review_items), now, session_id),
            )
            conn.commit()

    # ---------- SRS ----------
    def upsert_srs_card(self, card: SRSCard) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO srs_cards
                (item_key, item_type, prompt, answer, interval_days, ease_factor, repetitions, lapses, due_at, last_reviewed_at, context_sentence)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    card.item_key,
                    card.item_type,
                    card.prompt,
                    card.answer,
                    card.interval_days,
                    card.ease_factor,
                    card.repetitions,
                    card.lapses,
                    card.due_at,
                    card.last_reviewed_at,
                    card.context_sentence,
                ),
            )
            conn.commit()

    def get_srs_card(self, item_key: str) -> Optional[SRSCard]:
        with self._connect() as conn:
            r = conn.execute("SELECT * FROM srs_cards WHERE item_key = ?", (item_key,)).fetchone()
        if not r:
            return None
        return SRSCard(
            item_key=r["item_key"],
            item_type=r["item_type"],
            prompt=r["prompt"],
            answer=r["answer"],
            interval_days=r["interval_days"],
            ease_factor=r["ease_factor"],
            repetitions=r["repetitions"],
            lapses=r["lapses"],
            due_at=r["due_at"],
            last_reviewed_at=r["last_reviewed_at"],
            context_sentence=r["context_sentence"],
        )

    def get_all_srs_cards(self) -> List[SRSCard]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM srs_cards ORDER BY due_at ASC").fetchall()
        return [
            SRSCard(
                item_key=r["item_key"],
                item_type=r["item_type"],
                prompt=r["prompt"],
                answer=r["answer"],
                interval_days=r["interval_days"],
                ease_factor=r["ease_factor"],
                repetitions=r["repetitions"],
                lapses=r["lapses"],
                due_at=r["due_at"],
                last_reviewed_at=r["last_reviewed_at"],
                context_sentence=r["context_sentence"],
            )
            for r in rows
        ]

    def get_due_srs_cards(self, now: Optional[datetime] = None) -> List[SRSCard]:
        return get_due_cards(self.get_all_srs_cards(), now=now)

    # ---------- AI Practice Sessions ----------
    def get_recurring_errors(self, limit: int = 8) -> List[Dict[str, Any]]:
        stats: Dict[str, Dict[str, Any]] = {}
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT grammar_tags_json, created_at FROM attempts WHERE is_correct = 0 ORDER BY id DESC LIMIT 100"
            ).fetchall()
            ai_rows = conn.execute(
                "SELECT answers_json, created_at FROM ai_practice_sessions ORDER BY created_at DESC LIMIT 20"
            ).fetchall()

        def _bump(tag_name: str, source: str, ts: str) -> None:
            entry = stats.setdefault(
                tag_name,
                {"tag": tag_name, "count": 0, "lesson_count": 0, "ai_count": 0, "last_seen_at": ""},
            )
            entry["count"] += 1
            entry[source] += 1
            if ts and ts > entry["last_seen_at"]:
                entry["last_seen_at"] = ts

        for r in rows:
            ts = str(r["created_at"] or "")
            for tag in json.loads(r["grammar_tags_json"] or "[]"):
                t = str(tag).strip()
                if t:
                    _bump(t, "lesson_count", ts)
        for r in ai_rows:
            ts = str(r["created_at"] or "")
            ans_map = json.loads(r["answers_json"] or "{}")
            for ans in ans_map.values():
                if not ans.get("is_correct") and ans.get("error_tag"):
                    t = str(ans["error_tag"]).strip()
                    if t:
                        _bump(t, "ai_count", ts)

        ordered = sorted(stats.values(), key=lambda item: (-item["count"], item["tag"]))
        return ordered[:limit]

    def get_recent_error_tags(self, limit: int = 8) -> List[str]:
        return [item["tag"] for item in self.get_recurring_errors(limit=limit)]

    def create_ai_practice_session(
        self,
        topic_filter: Optional[str],
        questions: List[Dict[str, Any]],
        meta: Dict[str, Any],
    ) -> str:
        sid = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ai_practice_sessions (id, topic_filter, questions_json, answers_json, meta_json, created_at)
                VALUES (?, ?, ?, '{}', ?, ?)
                """,
                (sid, topic_filter, json.dumps(questions), json.dumps(meta), now),
            )
            conn.commit()
        return sid

    def get_ai_practice_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM ai_practice_sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            return None
        return {
            "id": row["id"],
            "topic_filter": row["topic_filter"],
            "questions": json.loads(row["questions_json"]),
            "answers": json.loads(row["answers_json"]),
            "meta": json.loads(row["meta_json"]),
            "completed": bool(row["completed"]),
            "score": row["score"],
            "srs_added_count": row["srs_added_count"],
            "created_at": row["created_at"],
            "completed_at": row["completed_at"],
        }

    def record_ai_practice_answer(
        self,
        session_id: str,
        question_id: str,
        result: Dict[str, Any],
        increment_srs: bool = False,
    ) -> None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT answers_json, srs_added_count FROM ai_practice_sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
            if not row:
                return
            answers = json.loads(row["answers_json"])
            answers[question_id] = result
            new_srs = row["srs_added_count"] + (1 if increment_srs else 0)
            conn.execute(
                "UPDATE ai_practice_sessions SET answers_json = ?, srs_added_count = ? WHERE id = ?",
                (json.dumps(answers), new_srs, session_id),
            )
            conn.commit()

    def complete_ai_practice_session(self, session_id: str, score: float) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                "UPDATE ai_practice_sessions SET completed = 1, score = ?, completed_at = ? WHERE id = ?",
                (score, now, session_id),
            )
            conn.commit()

    # ---------- Event Logs ----------
    def add_log(
        self,
        level: str,
        source: str,
        message: str,
        detail: str = "",
        max_entries: int = 500,
    ) -> Dict[str, Any]:
        norm_level = str(level or "info").strip().lower()
        if norm_level not in {"error", "warning", "info"}:
            norm_level = "info"
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO event_logs (level, source, message, detail, created_at) VALUES (?, ?, ?, ?, ?)",
                (norm_level, str(source or "app"), str(message or ""), str(detail or ""), now),
            )
            log_id = cur.lastrowid
            conn.execute(
                """
                DELETE FROM event_logs
                WHERE id NOT IN (SELECT id FROM event_logs ORDER BY id DESC LIMIT ?)
                """,
                (max(1, int(max_entries)),),
            )
            conn.commit()
        return {
            "id": log_id,
            "level": norm_level,
            "source": str(source or "app"),
            "message": str(message or ""),
            "detail": str(detail or ""),
            "created_at": now,
        }

    def list_logs(self, level: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        norm = str(level or "").strip().lower()
        clauses = []
        params: List[Any] = []
        if norm in {"error", "warning", "info"}:
            clauses.append("level = ?")
            params.append(norm)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(500, int(limit))))
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT id, level, source, message, detail, created_at FROM event_logs {where} ORDER BY id DESC LIMIT ?",
                params,
            ).fetchall()
        return [dict(r) for r in rows]

    def get_log_counts(self) -> Dict[str, int]:
        counts = {"total": 0, "error": 0, "warning": 0, "info": 0}
        with self._connect() as conn:
            rows = conn.execute("SELECT level, COUNT(*) AS cnt FROM event_logs GROUP BY level").fetchall()
        for r in rows:
            lvl = r["level"]
            if lvl in counts:
                counts[lvl] = r["cnt"]
                counts["total"] += r["cnt"]
        return counts

    def clear_logs(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM event_logs")
            conn.commit()
            return int(cur.rowcount or 0)

    # ---------- Export / Reset ----------
    def export_state(self) -> Dict[str, Any]:
        return {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "profile": self.get_profile(),
            "settings": self.get_settings_public(),
            "topics": self.get_topic_progress_map(),
            "vocabulary": self.list_vocabulary(limit=5000),
            "srs_cards": [c.to_dict() for c in self.get_all_srs_cards()],
        }

    def import_state(self, data: Any) -> Dict[str, Any]:
        if not isinstance(data, dict):
            raise ValueError("Arquivo de backup inválido: formato JSON esperado é um objeto.")

        valid_sections = {"profile", "topics", "vocabulary", "srs_cards"}
        if not any(k in data for k in valid_sections):
            raise ValueError("Arquivo de backup inválido: nenhum dado de progresso encontrado.")

        now = datetime.now(timezone.utc).isoformat()
        profile_updated = False
        topics_imported = 0
        vocabulary_imported = 0
        srs_cards_imported = 0

        profile_vals: Optional[Tuple[str, int, Optional[int], int, Optional[str]]] = None
        if "profile" in data:
            prof = data["profile"]
            if not isinstance(prof, dict):
                raise ValueError("Campo 'profile' inválido no backup.")
            cefr = str(prof.get("cefr_level") or "A2").strip() or "A2"
            diag_done = 1 if prof.get("diagnostic_completed") else 0
            diag_score_raw = prof.get("diagnostic_score")
            diag_score = int(diag_score_raw) if diag_score_raw is not None else None
            streak_days = max(0, int(prof.get("streak_days") or 0))
            last_study_date = str(prof["last_study_date"]) if prof.get("last_study_date") else None
            profile_vals = (cefr, diag_done, diag_score, streak_days, last_study_date)

        topic_rows: Optional[List[Tuple[str, str, float, int, str]]] = None
        if "topics" in data:
            topics = data["topics"]
            if not isinstance(topics, dict):
                raise ValueError("Campo 'topics' inválido no backup.")
            allowed_topic_statuses = {"locked", "unlocked", "in_progress", "mastered"}
            topic_rows = []
            for tid, info in topics.items():
                if not isinstance(info, dict):
                    raise ValueError(f"Progresso inválido para o tópico '{tid}'.")
                status = str(info.get("status") or "").strip().lower()
                if status not in allowed_topic_statuses:
                    raise ValueError(f"Status inválido '{status}' para o tópico '{tid}'.")
                topic_rows.append(
                    (
                        str(tid),
                        status,
                        float(info.get("best_score") or 0.0),
                        max(0, int(info.get("attempts_count") or 0)),
                        str(info.get("updated_at") or now),
                    )
                )

        vocab_rows: Optional[List[Tuple[str, str, str, str, str, str]]] = None
        if "vocabulary" in data:
            vocab = data["vocabulary"]
            if not isinstance(vocab, list):
                raise ValueError("Campo 'vocabulary' inválido no backup.")
            allowed_vocab_statuses = {"known", "learning", "unknown"}
            vocab_rows = []
            for item in vocab:
                if not isinstance(item, dict) or not str(item.get("lemma") or "").strip():
                    raise ValueError("Item de vocabulário inválido no backup.")
                status = str(item.get("status") or "known").strip().lower()
                if status not in allowed_vocab_statuses:
                    raise ValueError(f"Status de vocabulário inválido '{status}'.")
                vocab_rows.append(
                    (
                        str(item["lemma"]).strip().lower(),
                        str(item.get("pt_meaning") or ""),
                        str(item.get("pos") or "word"),
                        str(item.get("cefr") or "A2"),
                        status,
                        str(item.get("updated_at") or now),
                    )
                )

        srs_rows: Optional[List[Tuple[str, str, str, str, int, float, int, int, str, Optional[str], str]]] = None
        if "srs_cards" in data:
            cards = data["srs_cards"]
            if not isinstance(cards, list):
                raise ValueError("Campo 'srs_cards' inválido no backup.")
            srs_rows = []
            for card in cards:
                if not isinstance(card, dict) or not str(card.get("item_key") or "").strip():
                    raise ValueError("Cartão SRS inválido no backup.")
                srs_rows.append(
                    (
                        str(card["item_key"]).strip(),
                        str(card.get("item_type") or "vocab"),
                        str(card.get("prompt") or ""),
                        str(card.get("answer") or ""),
                        max(1, int(card.get("interval_days") or 1)),
                        float(card.get("ease_factor") or 2.5),
                        max(0, int(card.get("repetitions") or 0)),
                        max(0, int(card.get("lapses") or 0)),
                        str(card.get("due_at") or now),
                        str(card["last_reviewed_at"]) if card.get("last_reviewed_at") else None,
                        str(card.get("context_sentence") or ""),
                    )
                )

        with self._connect() as conn:
            if profile_vals is not None:
                conn.execute(
                    """
                    UPDATE profile
                    SET cefr_level = ?, diagnostic_completed = ?, diagnostic_score = ?,
                        streak_days = ?, last_study_date = ?
                    WHERE id = 1
                    """,
                    profile_vals,
                )
                profile_updated = True
            if topic_rows is not None:
                conn.execute("DELETE FROM topic_progress")
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO topic_progress (topic_id, status, best_score, attempts_count, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    topic_rows,
                )
                topics_imported = len(topic_rows)
            if vocab_rows is not None:
                conn.execute("DELETE FROM vocabulary")
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO vocabulary (lemma, pt_meaning, pos, cefr, status, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    vocab_rows,
                )
                vocabulary_imported = len(vocab_rows)
            if srs_rows is not None:
                conn.execute("DELETE FROM srs_cards")
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO srs_cards (
                        item_key, item_type, prompt, answer, interval_days, ease_factor,
                        repetitions, lapses, due_at, last_reviewed_at, context_sentence
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    srs_rows,
                )
                srs_cards_imported = len(srs_rows)
            conn.commit()

        return {
            "profile_updated": profile_updated,
            "topics_imported": topics_imported,
            "vocabulary_imported": vocabulary_imported,
            "srs_cards_imported": srs_cards_imported,
        }

    def reset_learning_state(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                DELETE FROM topic_progress;
                DELETE FROM sessions;
                DELETE FROM attempts;
                DELETE FROM srs_cards;
                DELETE FROM ai_practice_sessions;
                UPDATE profile SET cefr_level = 'A2', diagnostic_completed = 0, diagnostic_score = NULL, streak_days = 0, last_study_date = NULL WHERE id = 1;
                """
            )
            conn.commit()
