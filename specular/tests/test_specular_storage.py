import json
import zipfile

import numpy as np
import pytest

from specular_app import backup, device, images, legacy_import
from specular_app.db import Database
from specular_app.settings import Settings


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / backup.DB_NAME)
    yield database
    database.close()


def test_patient_upsert_and_exam_roundtrip(db):
    db.upsert_patient("P001", "홍길동", "남", "1960-05-17")
    db.upsert_patient("P001", "홍길동", "남", "1960-05-18")
    assert db.get_patient("P001")["birth_date"] == "1960-05-18"
    exam_id = db.add_exam(patient_id="P001", exam_date="2026-12-12", exam_time="10:00:00", eye="R")
    db.update_exam(exam_id, method="자동", num=120, cd=2650.0, cv=31.5, hex6=58.0)
    exam = db.get_exam(exam_id)
    assert (exam["name"], exam["method"], exam["num"], exam["cd"]) == ("홍길동", "자동", 120, 2650.0)
    with pytest.raises(KeyError):
        db.update_exam(exam_id, nonsense=1)
    with pytest.raises(ValueError):
        db.upsert_patient("  ")


def test_search_filters(db):
    db.upsert_patient("A1", "김하나", "여")
    db.upsert_patient("B2", "이두리", "남")
    db.add_exam(patient_id="A1", exam_date="2026-01-10", eye="R", method="자동")
    db.add_exam(patient_id="A1", exam_date="2026-03-10", eye="L")
    db.add_exam(patient_id="B2", exam_date="2026-03-11", eye="R")
    assert len(db.search_exams()) == 3
    assert len(db.search_exams(patient_id="A")) == 2
    assert len(db.search_exams(name="두리")) == 1
    assert len(db.search_exams(date_from="2026-03-01", date_to="2026-03-10")) == 1
    assert len(db.search_exams(eye="R", method="자동")) == 1
    assert len(db.search_exams(sex="남")) == 1
    assert [e["exam_date"] for e in db.patient_history("A1")] == ["2026-01-10", "2026-03-10"]
    assert db.recent_patients()[0]["patient_id"] == "B2"


def test_delete_exam_returns_image_path(db):
    db.upsert_patient("A1")
    exam_id = db.add_exam(patient_id="A1", exam_date="2026-01-10", image_path="images/A1/x.png")
    assert db.delete_exam(exam_id) == "images/A1/x.png"
    assert db.get_exam(exam_id) is None


def test_settings_persist_and_ignore_unknown_keys(tmp_path):
    path = tmp_path / "settings.json"
    s = Settings(path)
    s["um_per_px"] = 0.83
    s["hospital_name"] = "국제안과"
    s.save()
    data = json.loads(path.read_text(encoding="utf-8"))
    data["junk"] = 1
    path.write_text(json.dumps(data), encoding="utf-8")
    again = Settings(path)
    assert again["um_per_px"] == 0.83 and again["hospital_name"] == "국제안과"
    with pytest.raises(KeyError):
        again["junk"] = 2


def test_images_roundtrip_with_korean_path(tmp_path):
    image = np.random.default_rng(0).integers(0, 255, (40, 60, 3), dtype=np.uint8)
    rel = images.store_array(tmp_path, "환자 1/23", "2026_R_중심", image)
    assert rel.startswith("images/환자_1_23/")
    assert np.array_equal(images.load_image(tmp_path / rel), image)
    rel2 = images.store_array(tmp_path, "환자 1/23", "2026_R_중심", image)
    assert rel2 != rel                                   # 같은 이름이면 덮어쓰지 않는다
    copied = images.store_file(tmp_path, "P2", "stamp", tmp_path / rel)
    assert (tmp_path / copied).read_bytes() == (tmp_path / rel).read_bytes()
    assert images.load_image(tmp_path / "없는파일.png") is None


def test_backup_and_restore(tmp_path):
    data = tmp_path / "data"
    (data / "images" / "P1").mkdir(parents=True)
    db = Database(data / backup.DB_NAME)
    db.upsert_patient("P1", "원본")
    db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    (data / "images" / "P1" / "a.png").write_bytes(b"image-bytes")
    (data / "settings.json").write_text("{}", encoding="utf-8")
    archive = tmp_path / "bk.zip"
    assert backup.create_backup(data, archive) == 3

    db.upsert_patient("P1", "바뀜")
    db.upsert_patient("P2", "새환자")
    db.close()
    (data / "images" / "P1" / "a.png").unlink()

    backup.restore_backup(archive, data)
    restored = Database(data / backup.DB_NAME)
    assert restored.get_patient("P1")["name"] == "원본"
    assert restored.get_patient("P2") is None
    restored.close()
    assert (data / "images" / "P1" / "a.png").read_bytes() == b"image-bytes"
    kept = [p for p in tmp_path.iterdir() if p.name.startswith("복구전_")]
    assert len(kept) == 1 and (kept[0] / backup.DB_NAME).is_file()   # 복구 전 데이터 보존


def test_restore_rejects_foreign_and_unsafe_archives(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / backup.DB_NAME).write_bytes(b"keep")
    other = tmp_path / "other.zip"
    with zipfile.ZipFile(other, "w") as zf:
        zf.writestr("hello.txt", "x")
    with pytest.raises(backup.BackupError):
        backup.restore_backup(other, data)
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr(backup.DB_NAME, "x")
        zf.writestr("../outside.txt", "x")
    with pytest.raises(backup.BackupError):
        backup.restore_backup(evil, data)
    assert (data / backup.DB_NAME).read_bytes() == b"keep"
    assert not (tmp_path / "outside.txt").exists()
    with pytest.raises(backup.BackupError):
        backup.restore_backup(tmp_path / "missing.zip", data)


def test_device_helpers():
    assert device.parse_hex("02 41 0d") == b"\x02A\r"
    assert device.parse_hex("02410D") == b"\x02A\r"
    assert device.parse_hex("") == b""
    for bad in ("0", "zz", "02 4"):
        with pytest.raises(ValueError):
            device.parse_hex(bad)
    line = device.format_line("수신", b"\x02AB\r")
    assert "수신 | 02 41 42 0D | .AB." in line
    link = device.SerialLink()
    assert link.read_available() == b""
    with pytest.raises(device.DeviceError):
        link.write(b"x")
    with pytest.raises(device.DeviceError):
        link.open("")
    with pytest.raises(NotImplementedError):
        device.DeviceProtocol().capture_command("R", "중심")


def test_legacy_rows_import(tmp_path, db):
    from datetime import datetime
    kss = tmp_path / "KSS-400"
    (kss / "Pic_Files").mkdir(parents=True)
    image = np.full((30, 30), 90, np.uint8)
    images.save_image(kss / "Pic_Files" / "N0001.JPG", image)
    rows = [
        {"NO": 1, "Patient_ID": "K-100", "Name": "박영수", "Examiner": "Kim", "Comments": "follow up",
         "Date": datetime(2008, 11, 7), "Time": "14:05:09", "Eye(R/L)": "R",
         "Analysis_Method": "AUTO", "Pachy": "545", "Cell_Image": "n0001.jpg", "Position": "CENTER",
         "Center(AVE)": 548.2, "Blob": b"\x00\x01"},
        {"NO": 2, "Patient_ID": "K-100", "Date": "2008/11/08", "Time": "", "Eye(R/L)": "L",
         "Analysis_Method": "UNANALYZED", "Pachy": "", "Cell_Image": "missing.jpg"},
        {"NO": 3, "Patient_ID": "", "Date": "2008/11/08"},
    ]
    people = [{"Patient_ID": "K-100", "Name": "박영수", "Sex": "Male", "Age": 67}]
    index = legacy_import.index_images(kss)
    data = tmp_path / "data"
    summary = legacy_import.import_rows(db, rows, data, index, people, source_name="db1.mdb")
    assert summary == {"imported": 2, "skipped": 0, "no_id": 1, "no_image": 1}
    assert db.get_patient("K-100")["sex"] == "남"

    exams = db.patient_history("K-100")
    first = exams[0]
    assert (first["exam_date"], first["exam_time"], first["eye"]) == ("2008-11-07", "14:05:09", "R")
    assert first["pachy"] == 545 and first["age"] == 67 and first["source"] == "이관"
    assert first["method"] == "미분석" and first["num"] is None      # 수치는 추측해 옮기지 않는다
    assert (data / first["image_path"]).is_file()
    legacy = json.loads(first["legacy_json"])
    assert legacy["Center(AVE)"] == 548.2 and legacy["_original_method"] == "AUTO"
    assert "Blob" not in legacy
    assert exams[1]["image_path"] == "" and exams[1]["pachy"] is None

    again = legacy_import.import_rows(db, rows, data, index, people, source_name="db1.mdb")
    assert again["imported"] == 0 and again["skipped"] == 2          # 다시 돌려도 중복되지 않는다
    assert len(db.patient_history("K-100")) == 2


def test_legacy_folder_without_mdb_is_reported(tmp_path, db):
    with pytest.raises(legacy_import.LegacyError):
        legacy_import.import_kss_folder(db, tmp_path, tmp_path / "data")


@pytest.mark.skipif(not hasattr(__import__("os"), "openpty"), reason="pty가 없는 운영체제")
def test_serial_link_exchanges_bytes_over_a_pseudo_terminal():
    import os
    import time
    master, slave = os.openpty()
    link = device.SerialLink()
    try:
        link.open(os.ttyname(slave), 9600, "E", 8, 1)
        assert link.is_open
        os.write(master, b"\x02P545\r")
        received = b""
        for _ in range(50):
            received += link.read_available()
            if received.endswith(b"\r"):
                break
            time.sleep(0.01)
        assert received == b"\x02P545\r"
        link.write(b"OK\r")
        time.sleep(0.05)
        assert os.read(master, 16) == b"OK\r"
    finally:
        link.close()
        os.close(master)
        os.close(slave)
    assert not link.is_open
