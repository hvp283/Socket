import socket
from .config import *

TCP_COMMANDS = ("MSG", "FILE", "BYE")

def _check_field(value) -> str:
    text = str(value)
    if "|" in text or "\n" in text or "\r" in text:
        raise ValueError(f"Field value must not contain '|' or newlines: {text!r}")
    return text

# ----------------------------------------------------------
# Gói tin giao thức UDP (HELLO | LEAVE)
# ----------------------------------------------------------

def make_hello_packet(name: str, tcp_port: int, status: str) -> bytes:
    if status not in STATUSES:
        raise ValueError(f"Invalid status: {status}")
    return f"HELLO|{_check_field(name)}|{int(tcp_port)}|{status}".encode(ENCODING)


def make_leave_packet(name: str, tcp_port: int) -> bytes:
    return f"LEAVE|{_check_field(name)}|{int(tcp_port)}".encode(ENCODING)


def parse_udp_packet(data: bytes):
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
    if not (1 <= port <= 65535):
        return None

    return {"cmd": cmd, "name": name, "port": port, "status": status}

# ----------------------------------------------------------
# Gói tin giao thức TCP (<CMD>|<LENGTH>|<ARGS...>\n<PAYLOAD>)
# ----------------------------------------------------------

def build_header(cmd: str, length: int, *args) -> bytes:
    if cmd not in TCP_COMMANDS:
        raise ValueError(f"Invalid TCP command: {cmd!r}")
    fields = [cmd, str(int(length))] + [_check_field(a) for a in args]
    header = ("|".join(fields) + "\n").encode(ENCODING)
    if len(header) > MAX_HEADER:
        raise ValueError(f"Header exceeds {MAX_HEADER} bytes.")
    return header


def encode_msg_frame(text: str, sender_name: str, sender_port: int) -> bytes:
    payload = text.encode(ENCODING)
    payload_size = len(payload)
    if payload_size > MAX_MSG:
        raise ValueError(f"Message exceeds {MAX_MSG} bytes.")
    return build_header("MSG", payload_size, sender_name, sender_port) + payload


def encode_file_header(file_name: str, file_size: int, sender_name: str) -> bytes:
    return build_header("FILE", file_size, sender_name, file_name)


def encode_bye_frame() -> bytes:
    return build_header("BYE", 0)

# ----------------------------
# Cơ chế đọc header và payload
# ----------------------------

def recv_header(sock: socket.socket):
    """Đọc từng byte 1 đến \n để lấy header"""
    buf = bytearray()
    while True:
        ch = sock.recv(1)
        if not ch:
            if not buf:
                return None 
            raise ConnectionError("Connection closed unexpectedly while reading header.")
        if ch == b"\n":
            break
        buf.extend(ch)
        if len(buf) > MAX_HEADER:
            raise ValueError("Header exceeds maximum allowed size.")

    line = buf.decode(ENCODING, errors="replace").rstrip("\r")
    parts = line.split("|")
    cmd = parts[0]
    if cmd not in TCP_COMMANDS or len(parts) < 2 or not parts[1].isdigit():
        raise ValueError(f"Malformed header: {line!r}")

    return cmd, int(parts[1]), parts[2:]


def recv_exact(sock: socket.socket, num_bytes: int) -> bytes:
    """Đọc payload ứng với số lượng byte nhận được"""
    chunks = []
    received = 0
    while received < num_bytes:
        chunk = sock.recv(min(CHUNK_SIZE, num_bytes - received))
        if not chunk:
            raise ConnectionError("Connection closed before receiving complete payload.")
        chunks.append(chunk)
        received += len(chunk)
    return b"".join(chunks)