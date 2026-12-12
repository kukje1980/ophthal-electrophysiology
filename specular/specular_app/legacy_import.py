"""기존 KSS 프로그램의 데이터(Access MDB + 영상 폴더)를 이 프로그램으로 이관한다.

MDB 읽기는 Windows의 Access ODBC 드라이버(pyodbc)를 쓴다. 행을 사전(dict) 목록으로
읽어 온 뒤의 변환·저장 단계(`import_rows`)는 드라이버와 무관하다.

원본 DB의 열 이름은 설치 파일에서 확인된 것만 사용하고, 원본 행 전체를
legacy_json에 그대로 보존한다(확인되지 않은 열의 의미를 추측해 옮기지 않는다).
"""
from __future__ import annotations

import json
from datetime import date, datetime, time
from pathlib import Path

from . import images
from .db import Database

RESULT_TABLE = "Result_DB"
PATIENT_TABLES = ("tblPD", "tbl_P")
IMAGE_EXTS = {".jpg", ".jpeg", ".bmp", ".png", ".tif", ".tiff"}
METHODS = {"UNANALYZED": "미분석", "AUTO": "자동", "MANUAL": "수동"}
POSITIONS = {"CENTER": "중심", "F-CENTER": "중심(고정)", "12H": "12시", "2H": "2시",
             "10H": "10시", "6H": "6시"}
SEXES = {"MALE": "남", "FEMALE": "여", "M": "남", "F": "여"}


class LegacyError(Exception):
    pass


# ---- MDB 읽기 (Windows 전용) ---------------------------------------------
def _connect(mdb_path: Path, password: str = ""):
    try:
        import pyodbc
    except ImportError as exc:
        raise LegacyError(
            "MDB를 읽으려면 pyodbc 모듈이 필요합니다.\n  pip install pyodbc") from exc
    drivers = [d for d in pyodbc.drivers() if "Access" in d and "mdb" in d.lower()]
    if not drivers:
        raise LegacyError(
            "Access ODBC 드라이버를 찾을 수 없습니다.\n"
            "Microsoft Access Database Engine 재배포 패키지를 설치하십시오\n"
            "(파이썬과 같은 비트수: 64비트 파이썬이면 64비트 드라이버).")
    conn_str = f"DRIVER={{{drivers[-1]}}};DBQ={mdb_path};"
    if password:
        conn_str += f"PWD={password};"
    try:
        return pyodbc.connect(conn_str, readonly=True)
    except pyodbc.Error as exc:
        raise LegacyError(f"MDB를 열 수 없습니다 (암호를 확인하십시오).\n{exc}") from exc


def list_tables(mdb_path: Path, password: str = "") -> list[str]:
    conn = _connect(mdb_path, password)
    try:
        return [row.table_name for row in conn.cursor().tables(tableType="TABLE")]
    finally:
        conn.close()


def read_table(mdb_path: Path, table: str, password: str = "") -> list[dict]:
    conn = _connect(mdb_path, password)
    try:
        cur = conn.cursor()
        cur.execute(f"SELECT * FROM [{table.replace(']', '')}]")
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    finally:
        conn.close()


def find_mdb_files(kss_root: Path) -> list[Path]:
    """KSS 설치 폴더에서 검사 DB로 보이는 MDB 파일들을 찾는다."""
    found = [p for p in Path(kss_root).rglob("*") if p.is_file() and p.suffix.lower() == ".mdb"]
    skip = ("new", "bk", "search")  # 빈 원형·백업·검색용 임시 DB
    return sorted(p for p in found if not p.stem.lower().startswith(skip))


# ---- 변환 ------------------------------------------------------------------
def _get(row: dict, *names: str):
    lowered = {str(k).strip().lower(): v for k, v in row.items()}
    for name in names:
        value = lowered.get(name.lower())
        if value is not None and str(value).strip() != "":
            return value
    return None


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _date_text(value) -> str:
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m-%d")
    text = _text(value)
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%m/%d/%Y", "%y/%m/%d", "%Y%m%d", "%y%m%d"):
        try:
            return datetime.strptime(text.split(" ")[0], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return ""


def _time_text(value) -> str:
    if isinstance(value, (datetime, time)):
        return value.strftime("%H:%M:%S")
    text = _text(value)
    for fmt in ("%H:%M:%S", "%H:%M", "%I:%M:%S %p", "%H%M%S"):
        try:
            return datetime.strptime(text, fmt).strftime("%H:%M:%S")
        except ValueError:
            continue
    return ""


def _number(value) -> float | None:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _jsonable(row: dict) -> dict:
    out = {}
    for key, value in row.items():
        if isinstance(value, (bytes, bytearray, memoryview)):
            continue
        if isinstance(value, (datetime, date, time)):
            value = value.isoformat()
        elif not isinstance(value, (str, int, float, bool, type(None))):
            value = str(value)
        out[str(key)] = value
    return out


def index_images(kss_root: Path) -> dict[str, Path]:
    """폴더 안의 모든 영상 파일을 소문자 파일명으로 찾을 수 있게 색인한다."""
    index: dict[str, Path] = {}
    for path in Path(kss_root).rglob("*"):
        if path.is_file() and path.suffix.lower() in IMAGE_EXTS:
            index.setdefault(path.name.lower(), path)
            index.setdefault(path.stem.lower(), path)
    return index


def _find_image(index: dict[str, Path], name: str) -> Path | None:
    if not name:
        return None
    base = Path(name.replace("\\", "/")).name.lower()
    return index.get(base) or index.get(Path(base).stem)


def import_rows(db: Database, rows: list[dict], data_dir: Path,
                image_index: dict[str, Path] | None = None,
                patient_rows: list[dict] | None = None, source_name: str = "") -> dict:
    """원본 검사 행들을 저장한다. 이미 옮긴 행은 건너뛴다."""
    image_index = image_index or {}
    people: dict[str, dict] = {}
    for prow in patient_rows or []:
        pid = _text(_get(prow, "Patient_ID", "ID"))
        if pid:
            people[pid] = prow
    done = db.legacy_keys()
    summary = {"imported": 0, "skipped": 0, "no_id": 0, "no_image": 0}
    for n, row in enumerate(rows):
        pid = _text(_get(row, "Patient_ID", "ID"))
        if not pid:
            summary["no_id"] += 1
            continue
        exam_date = _date_text(_get(row, "Date"))
        exam_time = _time_text(_get(row, "Time"))
        eye = _text(_get(row, "Eye(R/L)", "Eye", "RL")).upper()[:1]
        image_name = _text(_get(row, "Cell_Image", "Input_FN"))
        record_no = _text(_get(row, "NO", "Number")) or str(n)
        key = "|".join([source_name, record_no, pid, exam_date, exam_time, eye, image_name])
        if key in done:
            summary["skipped"] += 1
            continue

        person = people.get(pid, {})
        name = _text(_get(row, "Name") or _get(person, "Name"))
        sex_raw = _text(_get(row, "Sex") or _get(person, "Sex")).upper()
        existing = db.get_patient(pid)
        db.upsert_patient(
            pid,
            name or (existing or {}).get("name", ""),
            SEXES.get(sex_raw, (existing or {}).get("sex", "")),
            (existing or {}).get("birth_date", ""))

        source = _find_image(image_index, image_name)
        image_path = ""
        if source is not None:
            stamp = f"{exam_date or 'nodate'}_{exam_time.replace(':', '')}_{eye or 'X'}_legacy"
            image_path = images.store_file(data_dir, pid, stamp, source)
        else:
            summary["no_image"] += 1

        age = _number(_get(row, "Age") or _get(person, "Age"))
        legacy = _jsonable(row)
        legacy["_key"] = key
        legacy["_original_method"] = _text(_get(row, "Analysis_Method"))
        db.add_exam(
            patient_id=pid,
            exam_date=exam_date or "1900-01-01",
            exam_time=exam_time,
            age=int(age) if age else None,
            examiner=_text(_get(row, "Examiner")),
            comments=_text(_get(row, "Comments")),
            eye=eye if eye in ("R", "L") else "",
            position=POSITIONS.get(_text(_get(row, "Position")).upper(), "중심"),
            source="이관",
            # 원본의 분석 좌표는 옮길 수 없으므로 이 프로그램에서는 다시 분석해야 한다.
            method="미분석",
            pachy=_number(_get(row, "Pachy")),
            image_path=image_path,
            legacy_json=json.dumps(legacy, ensure_ascii=False),
        )
        done.add(key)
        summary["imported"] += 1
    return summary


def import_kss_folder(db: Database, kss_root: Path, data_dir: Path, password: str = "",
                      progress=None) -> dict:
    """KSS 폴더 전체를 이관한다. progress(메시지)로 진행 상황을 알린다."""
    kss_root = Path(kss_root)
    mdbs = find_mdb_files(kss_root)
    if not mdbs:
        raise LegacyError(f"이 폴더에서 MDB 파일을 찾지 못했습니다:\n{kss_root}")
    if progress:
        progress("영상 파일을 색인하는 중...")
    index = index_images(kss_root)
    total = {"imported": 0, "skipped": 0, "no_id": 0, "no_image": 0, "files": 0, "errors": []}
    patient_rows: list[dict] = []
    exam_sets: list[tuple[Path, list[dict]]] = []
    for mdb in mdbs:
        if progress:
            progress(f"{mdb.name} 읽는 중...")
        try:
            tables = list_tables(mdb, password)
            for table in tables:
                if table in PATIENT_TABLES:
                    patient_rows.extend(read_table(mdb, table, password))
            if RESULT_TABLE in tables:
                exam_sets.append((mdb, read_table(mdb, RESULT_TABLE, password)))
        except LegacyError as exc:
            total["errors"].append(f"{mdb.name}: {exc}")
    for mdb, rows in exam_sets:
        if progress:
            progress(f"{mdb.name}: 검사 {len(rows)}건 저장 중...")
        part = import_rows(db, rows, data_dir, index, patient_rows,
                           source_name=mdb.relative_to(kss_root).as_posix())
        total["files"] += 1
        for key in ("imported", "skipped", "no_id", "no_image"):
            total[key] += part[key]
    return total
