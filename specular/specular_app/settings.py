"""데이터 폴더 위치와 사용자 설정(JSON) 관리."""
from __future__ import annotations

import json
import os
from pathlib import Path

DEFAULTS = {
    "hospital_name": "",
    "default_examiner": "",
    "video_device": 0,
    "serial_port": "",
    "serial_baud": 9600,
    "serial_parity": "E",      # 원본 장비 설정: 9600, 짝수 패리티, 8비트, 정지 1
    "serial_bytesize": 8,
    "serial_stopbits": 1,
    "um_per_px": 0.0,          # 0 = 미보정 (면적·밀도를 계산하지 않음)
    "export_dir": "",
    "print_overlay": True,
}


def data_dir() -> Path:
    """검사 DB와 영상이 저장되는 폴더. SPECULAR_DATA_DIR 환경변수로 바꿀 수 있다."""
    env = os.environ.get("SPECULAR_DATA_DIR")
    base = Path(env) if env else Path.home() / "Documents" / "SpecularData"
    base.mkdir(parents=True, exist_ok=True)
    (base / "images").mkdir(exist_ok=True)
    return base


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = path or (data_dir() / "settings.json")
        self.values = dict(DEFAULTS)
        self.load()

    def load(self) -> None:
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(stored, dict):
            for key in DEFAULTS:
                if key in stored:
                    self.values[key] = stored[key]

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.values, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def __getitem__(self, key: str):
        return self.values[key]

    def __setitem__(self, key: str, value) -> None:
        if key not in DEFAULTS:
            raise KeyError(key)
        self.values[key] = value
