import os
import zlib
from src.common.models import Entry


class WAL:
    def __init__(self, path):
        self.path = path

    def append(self, entry):
        data = entry.model_dump_json().encode()
        with self.path.open("ab") as stream:
            stream.write(b"%08x " % zlib.crc32(data) + data + b"\n")
            stream.flush()
            os.fsync(stream.fileno())

    def recover(self):
        with self.path.open("a+b") as stream:
            stream.seek(0)
            while True:
                offset = stream.tell()
                frame = stream.readline()
                if not frame:
                    return
                try:
                    checksum, data = frame[:-1].split(b" ", 1)
                    if not frame.endswith(b"\n") or int(checksum, 16) != zlib.crc32(data):
                        raise ValueError("invalid checksum")
                    entry = Entry.model_validate_json(data)
                except ValueError:
                    if stream.read(1):
                        raise RuntimeError("interior WAL corruption")
                    stream.truncate(offset)
                    os.fsync(stream.fileno())
                    return
                yield entry

    def reset(self):
        with self.path.open("wb") as stream:
            os.fsync(stream.fileno())
