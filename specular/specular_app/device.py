"""장비(스페큘러 마이크로스코프)와의 시리얼 통신 계층.

원본 프로그램의 통신 설정은 9600 bps, 짝수 패리티, 8 데이터 비트, 1 정지 비트이다.
장비가 주고받는 명령·응답 형식(프로토콜)은 공개되어 있지 않으므로, 이 모듈은
포트 연결과 원시 데이터 송수신·기록까지만 담당한다. 프로토콜이 확인되면
`DeviceProtocol`을 구현해 촬영·측정 명령을 연결하면 된다.
"""
from __future__ import annotations

import re
from datetime import datetime

try:
    import serial
    from serial.tools import list_ports as _list_ports
except ImportError:  # pyserial이 없어도 나머지 기능은 동작해야 한다
    serial = None
    _list_ports = None


class DeviceError(Exception):
    pass


def available_ports() -> list[tuple[str, str]]:
    """(포트 이름, 설명) 목록."""
    if _list_ports is None:
        return []
    return [(p.device, p.description or "") for p in sorted(_list_ports.comports())]


def parse_hex(text: str) -> bytes:
    """'02 41 0D' 또는 '02410D' 같은 16진 문자열을 바이트로 바꾼다."""
    compact = re.sub(r"[\s,:-]+", "", text)
    if not compact:
        return b""
    if len(compact) % 2 or not re.fullmatch(r"[0-9A-Fa-f]+", compact):
        raise ValueError("16진수는 두 자리씩 입력하십시오. 예: 02 41 0D")
    return bytes.fromhex(compact)


def format_line(direction: str, data: bytes, when: datetime | None = None) -> str:
    """기록 한 줄: 시각, 방향(송신/수신), 16진, 사람이 읽을 수 있는 문자."""
    when = when or datetime.now()
    hexa = " ".join(f"{b:02X}" for b in data)
    text = "".join(chr(b) if 32 <= b < 127 else "." for b in data)
    return f"{when:%H:%M:%S}.{when.microsecond // 1000:03d} {direction} | {hexa} | {text}"


class SerialLink:
    def __init__(self):
        self.port = None

    @property
    def is_open(self) -> bool:
        return bool(self.port and self.port.is_open)

    def open(self, name: str, baud: int = 9600, parity: str = "E",
             bytesize: int = 8, stopbits: float = 1) -> None:
        if serial is None:
            raise DeviceError("pyserial 모듈이 설치되어 있지 않습니다.")
        if not name:
            raise DeviceError("통신 포트가 지정되지 않았습니다. 옵션에서 포트를 선택하십시오.")
        self.close()
        try:
            self.port = serial.Serial(name, baudrate=int(baud), parity=parity,
                                      bytesize=int(bytesize), stopbits=stopbits,
                                      timeout=0, write_timeout=1)
        except (serial.SerialException, ValueError, OSError) as exc:
            self.port = None
            raise DeviceError(f"통신 포트 {name}을(를) 열 수 없습니다.\n{exc}") from exc

    def close(self) -> None:
        if self.port is not None:
            try:
                self.port.close()
            except Exception:
                pass
        self.port = None

    def read_available(self) -> bytes:
        if not self.is_open:
            return b""
        try:
            waiting = self.port.in_waiting
            return self.port.read(waiting) if waiting else b""
        except (serial.SerialException, OSError) as exc:
            self.close()
            raise DeviceError(f"수신 중 통신 오류가 발생했습니다.\n{exc}") from exc

    def write(self, data: bytes) -> None:
        if not self.is_open:
            raise DeviceError("통신 포트가 열려 있지 않습니다.")
        try:
            self.port.write(data)
        except (serial.SerialException, OSError) as exc:
            raise DeviceError(f"송신 중 통신 오류가 발생했습니다.\n{exc}") from exc


class DeviceProtocol:
    """장비 명령 집합의 자리. 프로토콜이 확인되면 이 클래스를 상속해 구현한다."""

    name = "미구현"

    def capture_command(self, eye: str, position: str) -> bytes:
        raise NotImplementedError("촬영 명령 형식이 아직 확인되지 않았습니다.")

    def measure_pachy_command(self) -> bytes:
        raise NotImplementedError("각막두께 측정 명령 형식이 아직 확인되지 않았습니다.")

    def parse_pachy(self, received: bytes) -> float | None:
        raise NotImplementedError("각막두께 응답 형식이 아직 확인되지 않았습니다.")
