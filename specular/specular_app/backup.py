"""데이터 폴더(검사 DB, 설정, 영상)의 백업과 복구."""
from __future__ import annotations

import shutil
import tempfile
import zipfile
from pathlib import Path

DB_NAME = "specular.db"
MEMBERS = (DB_NAME, "settings.json")


class BackupError(Exception):
    pass


def create_backup(data_dir: Path, dest_zip: Path) -> int:
    """백업 zip을 만들고 담긴 파일 수를 돌려준다. 호출 전에 DB를 체크포인트해야 한다."""
    data_dir, dest_zip = Path(data_dir), Path(dest_zip)
    tmp = dest_zip.with_name(dest_zip.name + ".part")
    count = 0
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in MEMBERS:
            if (data_dir / name).is_file():
                zf.write(data_dir / name, name)
                count += 1
        images = data_dir / "images"
        if images.is_dir():
            for path in sorted(images.rglob("*")):
                if path.is_file():
                    zf.write(path, path.relative_to(data_dir).as_posix())
                    count += 1
    with zipfile.ZipFile(tmp) as zf:   # 쓰자마자 검증
        bad = zf.testzip()
    if bad:
        tmp.unlink(missing_ok=True)
        raise BackupError(f"백업 파일 검증에 실패했습니다: {bad}")
    tmp.replace(dest_zip)
    return count


def restore_backup(src_zip: Path, data_dir: Path) -> int:
    """백업 zip으로 데이터 폴더를 되돌린다. 호출 전에 DB 연결을 닫아야 한다.

    현재 데이터는 지우지 않고 같은 위치의 '복구전_...' 폴더로 옮겨 둔다.
    """
    src_zip, data_dir = Path(src_zip), Path(data_dir)
    try:
        zf = zipfile.ZipFile(src_zip)
    except (OSError, zipfile.BadZipFile) as exc:
        raise BackupError(f"백업 파일을 열 수 없습니다.\n{exc}") from exc
    with zf:
        names = zf.namelist()
        if DB_NAME not in names:
            raise BackupError("이 프로그램의 백업 파일이 아닙니다 (검사 DB가 들어 있지 않음).")
        for name in names:
            parts = Path(name).parts
            allowed = name in MEMBERS or (parts and parts[0] == "images")
            if not allowed or Path(name).is_absolute() or ".." in parts or ":" in name:
                raise BackupError(f"백업 파일에 허용되지 않는 경로가 있습니다: {name}")
        staging = Path(tempfile.mkdtemp(prefix="restore_", dir=data_dir.parent))
        try:
            zf.extractall(staging)
            aside = _aside_dir(data_dir)
            aside.mkdir()
            for item in [*MEMBERS, DB_NAME + "-wal", DB_NAME + "-shm", "images"]:
                if (data_dir / item).exists():
                    shutil.move(str(data_dir / item), str(aside / item))
            for item in [*MEMBERS, "images"]:
                if (staging / item).exists():
                    shutil.move(str(staging / item), str(data_dir / item))
            (data_dir / "images").mkdir(exist_ok=True)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
    return len(names)


def _aside_dir(data_dir: Path) -> Path:
    from datetime import datetime
    base = data_dir.parent / f"복구전_{data_dir.name}_{datetime.now():%Y%m%d_%H%M%S}"
    candidate, n = base, 1
    while candidate.exists():
        candidate = base.with_name(f"{base.name}_{n}")
        n += 1
    return candidate
