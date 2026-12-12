"""SQLite 저장소: 환자와 검사 기록."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS patients (
    patient_id TEXT PRIMARY KEY,
    name       TEXT NOT NULL DEFAULT '',
    sex        TEXT NOT NULL DEFAULT '',
    birth_date TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS exams (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id  TEXT NOT NULL REFERENCES patients(patient_id) ON UPDATE CASCADE,
    exam_date   TEXT NOT NULL,              -- YYYY-MM-DD
    exam_time   TEXT NOT NULL DEFAULT '',   -- HH:MM:SS
    age         INTEGER,
    examiner    TEXT NOT NULL DEFAULT '',
    comments    TEXT NOT NULL DEFAULT '',
    eye         TEXT NOT NULL DEFAULT '',   -- R / L
    position    TEXT NOT NULL DEFAULT '중심',
    source      TEXT NOT NULL DEFAULT '',   -- 취득 / 불러오기 / 이관
    method      TEXT NOT NULL DEFAULT '미분석',  -- 미분석 / 자동 / 수동
    pachy       REAL,                       -- 각막두께 µm
    image_path  TEXT NOT NULL DEFAULT '',   -- 데이터 폴더 기준 상대경로
    um_per_px   REAL NOT NULL DEFAULT 0,
    roi_json    TEXT NOT NULL DEFAULT '',
    centers_json TEXT NOT NULL DEFAULT '',
    num INTEGER, cd REAL, ave REAL, sd REAL, cv REAL, amax REAL, amin REAL, hex6 REAL,
    legacy_json TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_exams_patient ON exams(patient_id, exam_date);
CREATE INDEX IF NOT EXISTS ix_exams_date ON exams(exam_date);
"""

RESULT_FIELDS = ("num", "cd", "ave", "sd", "cv", "amax", "amin", "hex6")
EXAM_FIELDS = (
    "patient_id", "exam_date", "exam_time", "age", "examiner", "comments", "eye",
    "position", "source", "method", "pachy", "image_path", "um_per_px", "roi_json",
    "centers_json", *RESULT_FIELDS, "legacy_json",
)


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # ---- 환자 -------------------------------------------------------------
    def get_patient(self, patient_id: str) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM patients WHERE patient_id = ?", (patient_id,)).fetchone()
        return dict(row) if row else None

    def upsert_patient(self, patient_id: str, name: str = "", sex: str = "",
                       birth_date: str = "") -> None:
        patient_id = patient_id.strip()
        if not patient_id:
            raise ValueError("환자 ID가 비어 있습니다.")
        self.conn.execute(
            """INSERT INTO patients (patient_id, name, sex, birth_date)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(patient_id) DO UPDATE SET
                 name = excluded.name, sex = excluded.sex,
                 birth_date = excluded.birth_date,
                 updated_at = datetime('now','localtime')""",
            (patient_id, name.strip(), sex, birth_date))
        self.conn.commit()

    def recent_patients(self, limit: int = 50) -> list[dict]:
        rows = self.conn.execute(
            """SELECT p.*, MAX(e.exam_date) AS last_exam, COUNT(e.id) AS exam_count
               FROM patients p LEFT JOIN exams e ON e.patient_id = p.patient_id
               GROUP BY p.patient_id
               ORDER BY COALESCE(MAX(e.exam_date || ' ' || e.exam_time), p.updated_at) DESC
               LIMIT ?""", (limit,)).fetchall()
        return [dict(r) for r in rows]

    # ---- 검사 -------------------------------------------------------------
    def add_exam(self, **fields) -> int:
        unknown = set(fields) - set(EXAM_FIELDS)
        if unknown:
            raise KeyError(f"알 수 없는 항목: {sorted(unknown)}")
        cols = list(fields)
        cur = self.conn.execute(
            f"INSERT INTO exams ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            [fields[c] for c in cols])
        self.conn.commit()
        return int(cur.lastrowid)

    def update_exam(self, exam_id: int, **fields) -> None:
        unknown = set(fields) - set(EXAM_FIELDS)
        if unknown:
            raise KeyError(f"알 수 없는 항목: {sorted(unknown)}")
        if not fields:
            return
        sets = ", ".join(f"{c} = ?" for c in fields)
        self.conn.execute(f"UPDATE exams SET {sets} WHERE id = ?", [*fields.values(), exam_id])
        self.conn.commit()

    def get_exam(self, exam_id: int) -> dict | None:
        row = self.conn.execute(
            """SELECT e.*, p.name, p.sex, p.birth_date FROM exams e
               JOIN patients p ON p.patient_id = e.patient_id WHERE e.id = ?""",
            (exam_id,)).fetchone()
        return dict(row) if row else None

    def delete_exam(self, exam_id: int) -> str:
        """검사를 지우고, 지워야 할 영상의 상대경로를 돌려준다."""
        row = self.conn.execute("SELECT image_path FROM exams WHERE id = ?", (exam_id,)).fetchone()
        self.conn.execute("DELETE FROM exams WHERE id = ?", (exam_id,))
        self.conn.commit()
        return row["image_path"] if row else ""

    def search_exams(self, patient_id: str = "", name: str = "", date_from: str = "",
                     date_to: str = "", eye: str = "", method: str = "", sex: str = "",
                     limit: int = 2000) -> list[dict]:
        where, args = [], []
        if patient_id:
            where.append("e.patient_id LIKE ?"); args.append(f"%{patient_id}%")
        if name:
            where.append("p.name LIKE ?"); args.append(f"%{name}%")
        if date_from:
            where.append("e.exam_date >= ?"); args.append(date_from)
        if date_to:
            where.append("e.exam_date <= ?"); args.append(date_to)
        if eye:
            where.append("e.eye = ?"); args.append(eye)
        if method:
            where.append("e.method = ?"); args.append(method)
        if sex:
            where.append("p.sex = ?"); args.append(sex)
        sql = ("SELECT e.*, p.name, p.sex, p.birth_date FROM exams e "
               "JOIN patients p ON p.patient_id = e.patient_id")
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY e.exam_date DESC, e.exam_time DESC, e.id DESC LIMIT ?"
        return [dict(r) for r in self.conn.execute(sql, [*args, limit]).fetchall()]

    def patient_history(self, patient_id: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM exams WHERE patient_id = ? ORDER BY exam_date, exam_time, id",
            (patient_id,)).fetchall()
        return [dict(r) for r in rows]

    def legacy_keys(self) -> set[str]:
        """이미 이관된 원본 레코드 키(중복 이관 방지용)."""
        keys = set()
        for (text,) in self.conn.execute("SELECT legacy_json FROM exams WHERE legacy_json != ''"):
            try:
                key = json.loads(text).get("_key")
            except ValueError:
                key = None
            if key:
                keys.add(key)
        return keys
