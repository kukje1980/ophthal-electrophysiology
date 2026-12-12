"""영상 파일 읽기·쓰기 (한글 경로에서도 동작하도록 imdecode/imencode 사용)."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import cv2
import numpy as np

IMAGE_FILTER = "영상 파일 (*.jpg *.jpeg *.bmp *.png *.tif *.tiff);;모든 파일 (*)"


def load_image(path: Path | str) -> np.ndarray | None:
    """BGR 8비트 영상으로 읽는다. 읽을 수 없으면 None."""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    if img is None:
        return None
    if img.dtype != np.uint8:
        img = cv2.normalize(img, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    elif img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    return img


def save_image(path: Path | str, image: np.ndarray) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, buf = cv2.imencode(path.suffix or ".png", image)
    if not ok:
        raise OSError(f"영상을 저장할 수 없습니다: {path}")
    buf.tofile(str(path))


def safe_name(text: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", text.strip()).strip("._")
    return cleaned or "unknown"


def _unique(path: Path) -> Path:
    candidate, n = path, 1
    while candidate.exists():
        candidate = path.with_name(f"{path.stem}_{n}{path.suffix}")
        n += 1
    return candidate


def store_array(data_dir: Path, patient_id: str, stamp: str, image: np.ndarray) -> str:
    """취득한 영상을 무손실 PNG로 저장하고 데이터 폴더 기준 상대경로를 돌려준다."""
    target = _unique(data_dir / "images" / safe_name(patient_id) / f"{safe_name(stamp)}.png")
    save_image(target, image)
    return target.relative_to(data_dir).as_posix()


def store_file(data_dir: Path, patient_id: str, stamp: str, source: Path | str) -> str:
    """원본 파일을 그대로 복사해 보관한다(재압축하지 않음)."""
    source = Path(source)
    folder = data_dir / "images" / safe_name(patient_id)
    folder.mkdir(parents=True, exist_ok=True)
    target = _unique(folder / f"{safe_name(stamp)}{source.suffix.lower() or '.png'}")
    shutil.copyfile(source, target)
    return target.relative_to(data_dir).as_posix()
