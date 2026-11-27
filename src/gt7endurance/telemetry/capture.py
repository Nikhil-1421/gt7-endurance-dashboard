"""record and replay raw telemetry datagrams.

a capture stores exactly what arrived on the socket, still encrypted, with
the monotonic receive time of each datagram. replaying one feeds the same
pipeline used for live reception, which makes real sessions reusable as test
fixtures.

file layout: an 8-byte header, then records of
    uint64 receive time in ns, uint16 length, <length> bytes   (little-endian)
"""

import struct
from pathlib import Path
from typing import Iterator

from .pipeline import TelemetryPipeline

HEADER = b"GT7CAP1\n"
_RECORD = struct.Struct("<QH")


class CaptureError(ValueError):
    pass


class CaptureWriter:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.records = 0
        self._file = open(self.path, "xb")
        self._file.write(HEADER)

    def write(self, datagram: bytes, received_ns: int) -> None:
        self._file.write(_RECORD.pack(received_ns, len(datagram)))
        self._file.write(datagram)
        self.records += 1

    def flush(self) -> None:
        self._file.flush()

    def close(self) -> None:
        self._file.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class CaptureReader:
    """iterate (received_ns, datagram). a cut-off final record sets .truncated."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.truncated = False

    def __iter__(self) -> Iterator[tuple[int, bytes]]:
        self.truncated = False
        with open(self.path, "rb") as file:
            if file.read(len(HEADER)) != HEADER:
                raise CaptureError(f"not a gt7 capture: {self.path}")
            while True:
                head = file.read(_RECORD.size)
                if not head:
                    return
                if len(head) < _RECORD.size:
                    self.truncated = True
                    return
                received_ns, length = _RECORD.unpack(head)
                datagram = file.read(length)
                if len(datagram) < length:
                    self.truncated = True
                    return
                yield received_ns, datagram


def replay(path: str | Path, pipeline: TelemetryPipeline) -> CaptureReader:
    reader = CaptureReader(path)
    for received_ns, datagram in reader:
        pipeline.feed(datagram, received_ns)
    return reader
