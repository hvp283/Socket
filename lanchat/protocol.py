from collections import namedtuple

from .config import (
    CHUNK_SIZE,
    ENCODING,
    MAX_HEADER,
    MAX_LENGTH_DIGITS,
    MAX_MSG,
    STATUSES,
)

TCP_COMMANDS = ("MSG", "FILE", "BYE")

Frame = namedtuple("Frame", "cmd length args payload")


class ProtocolError(Exception):
    pass


def _check_field(value):
    text = str(value)
    if "|" in text or "\n" in text or "\r" in text:
        raise ValueError(f"field must not contain '|' or newline: {text!r}")
    return text


def build_header(cmd, length, *args):
    if cmd not in TCP_COMMANDS:
        raise ValueError(f"unknown command {cmd!r}")
    length = int(length)
    if length < 0:
        raise ValueError("length must be >= 0")
    fields = [cmd, str(length)] + [_check_field(a) for a in args]
    header = ("|".join(fields) + "\n").encode(ENCODING)
    if len(header) > MAX_HEADER:
        raise ValueError(f"header longer than {MAX_HEADER} bytes")
    return header


def encode_frame(cmd, payload=b"", *args):
    if isinstance(payload, str):
        payload = payload.encode(ENCODING)
    return build_header(cmd, len(payload), *args) + payload


class FrameReader:
    def __init__(self, sock):
        self.sock = sock
        self.buf = bytearray()

    def _fill(self):
        data = self.sock.recv(CHUNK_SIZE)
        if not data:
            return False
        self.buf += data
        return True

    def read_header(self):
        while True:
            idx = self.buf.find(b"\n")
            if idx >= 0:
                break
            if len(self.buf) >= MAX_HEADER:
                raise ProtocolError(f"header longer than {MAX_HEADER} bytes")
            if not self._fill():
                if self.buf:
                    raise ConnectionError("connection closed in the middle of a header")
                return None
        if idx + 1 > MAX_HEADER:
            raise ProtocolError(f"header longer than {MAX_HEADER} bytes")

        raw = bytes(self.buf[:idx])
        del self.buf[: idx + 1]
        try:
            line = raw.decode(ENCODING).rstrip("\r")
        except UnicodeDecodeError:
            raise ProtocolError("header is not valid UTF-8") from None

        parts = line.split("|")
        cmd = parts[0]
        if cmd not in TCP_COMMANDS:
            raise ProtocolError(f"unknown command {cmd[:20]!r}")
        if len(parts) < 2:
            raise ProtocolError(f"missing length field in {cmd} header")
        length_str = parts[1]
        if not length_str.isdigit() or len(length_str) > MAX_LENGTH_DIGITS:
            raise ProtocolError(f"invalid length field {length_str[:25]!r}")
        return cmd, int(length_str), parts[2:]

    def recv_exact(self, n):
        while len(self.buf) < n:
            if not self._fill():
                raise ConnectionError(
                    f"connection closed after {len(self.buf)}/{n} payload bytes"
                )
        data = bytes(self.buf[:n])
        del self.buf[:n]
        return data

    def iter_payload(self, n, chunk_size=CHUNK_SIZE):
        remaining = n
        if self.buf and remaining:
            take = min(len(self.buf), remaining)
            data = bytes(self.buf[:take])
            del self.buf[:take]
            remaining -= take
            yield data
        while remaining > 0:
            data = self.sock.recv(min(chunk_size, remaining))
            if not data:
                raise ConnectionError(
                    f"connection closed after {n - remaining}/{n} bytes"
                )
            remaining -= len(data)
            yield data

    def read_frame(self):
        header = self.read_header()
        if header is None:
            return None
        cmd, length, args = header
        if cmd == "FILE":
            return Frame(cmd, length, args, None)
        if cmd == "BYE" and length == 0:
            return Frame(cmd, 0, args, b"")
        if length > MAX_MSG:
            raise ProtocolError(f"{cmd} payload too large ({length} > {MAX_MSG} bytes)")
        return Frame(cmd, length, args, self.recv_exact(length))


def parse_sender(args):
    if len(args) != 2 or not args[0].strip() or not args[1].isdigit():
        raise ProtocolError("MSG header must be MSG|<length>|<name>|<tcp_port>")
    port = int(args[1])
    if not 1 <= port <= 65535:
        raise ProtocolError("sender port out of range")
    return args[0].strip(), port


def build_hello(name, tcp_port, status):
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    return f"HELLO|{_check_field(name)}|{int(tcp_port)}|{status}".encode(ENCODING)


def build_leave(name, tcp_port):
    return f"LEAVE|{_check_field(name)}|{int(tcp_port)}".encode(ENCODING)


def parse_udp(data):
    try:
        text = data.decode(ENCODING)
    except UnicodeDecodeError:
        return None
    parts = text.split("|")
    if not parts:
        return None
    cmd = parts[0]
    if cmd == "HELLO" and len(parts) == 4:
        status = parts[3]
        if status not in STATUSES:
            return None
    elif cmd == "LEAVE" and len(parts) == 3:
        status = None
    else:
        return None
    name, port_str = parts[1].strip(), parts[2]
    if not name or not port_str.isdigit():
        return None
    port = int(port_str)
    if not 1 <= port <= 65535:
        return None
    return {"cmd": cmd, "name": name, "port": port, "status": status}
