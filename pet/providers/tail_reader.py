from pathlib import Path
import hashlib


class IncrementalTail:
    def __init__(self, path: str | Path, initial_tail_bytes: int = 256 * 1024, max_chunk_bytes: int = 512 * 1024):
        self.path = Path(path)
        self.initial_tail_bytes = initial_tail_bytes
        self.max_chunk_bytes = max_chunk_bytes
        self.offset = 0
        self.pending = b""
        self.fingerprint = ""
        self.initialized = False
        self.last_read_bytes = 0

    def _file_fingerprint(self, f, size: int) -> str:
        f.seek(0)
        head = f.read(min(4096, size))
        return hashlib.blake2b(head, digest_size=8).hexdigest() if head else ""

    def reset(self) -> None:
        self.offset = 0
        self.pending = b""
        self.fingerprint = ""
        self.initialized = False

    def read_new_lines(self) -> list[str]:
        self.last_read_bytes = 0
        with open(self.path, "rb") as f:
            size = f.seek(0, 2)
            fp = self._file_fingerprint(f, size)

            start_pos = None
            if not self.initialized:
                start_pos = max(0, size - self.initial_tail_bytes)
            elif size < self.offset or (fp and self.fingerprint and fp != self.fingerprint):
                start_pos = 0

            if start_pos is not None:
                self.pending = b""
                self.offset = start_pos
                self.initialized = True
                self.fingerprint = fp

            unread = size - self.offset
            drop_first_partial = (start_pos is not None and start_pos > 0)
            if unread > self.max_chunk_bytes:
                f.seek(size - self.max_chunk_bytes)
                chunk = f.read(self.max_chunk_bytes)
                self.offset = size
                drop_first_partial = True
                self.pending = b""
            else:
                f.seek(self.offset)
                chunk = f.read(unread)
                self.offset += len(chunk)
            self.last_read_bytes = len(chunk)

            if drop_first_partial:
                idx = chunk.find(b"\n")
                chunk = chunk[idx + 1:] if idx >= 0 else b""

            data = self.pending + chunk

        self.pending = b""
        if data and not data.endswith(b"\n"):
            idx = data.rfind(b"\n")
            if idx >= 0:
                complete, rest = data[: idx + 1], data[idx + 1:]
            else:
                complete, rest = b"", data
            self.pending = rest[-1024 * 1024:]
            data = complete

        if not data:
            return []
        return [line.rstrip("\r") for line in data.decode("utf-8", errors="replace").splitlines()]
