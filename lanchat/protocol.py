import socket

UDP_PORT = 9999
DISCOVERY_INTERVAL = 3.0   # Phát gói tin hiện diện mỗi 3 giây
PEER_TIMEOUT = 10.0        # Xóa peer nếu mất tín hiệu quá 10 giây
CHUNK_SIZE = 65536         # 64KB mỗi lần đọc/ghi file


def make_hello_packet(name: str, tcp_port: int, status: str) -> bytes:
    return f"HELLO|{name}|{tcp_port}|{status}".encode("utf-8")


def parse_hello_packet(data: bytes):
    try:
        parts = data.decode("utf-8").split("|")
        if len(parts) == 4 and parts[0] == "HELLO":
            name, port_str, status = parts[1], parts[2], parts[3]
            if status in ("online", "away"):
                return name, int(port_str), status
    except (UnicodeDecodeError, ValueError):
        pass
    return None


def recv_exact(sock: socket.socket, num_bytes: int) -> bytes:
    """Lặp recv() cho đến khi nhận đủ chính xác num_bytes hoặc kết nối bị đóng."""
    chunks = []
    received = 0
    while received < num_bytes:
        chunk = sock.recv(min(CHUNK_SIZE, num_bytes - received))
        if not chunk:
            raise ConnectionError("Kết nối bị ngắt trước khi nhận đủ dữ liệu.")
        chunks.append(chunk)
        received += len(chunk)
    return b"".join(chunks)


def recv_until_delimiter(sock: socket.socket, delimiter: bytes = b"|", max_len: int = 512) -> str:
    """Đọc từng byte đến dấu phân cách '|' để tránh đọc lẹm sang phần payload phía sau."""
    buf = bytearray()
    while True:
        ch = sock.recv(1)
        if not ch:
            if not buf:
                return ""  # Đối phương đóng kết nối sạch sẽ (EOF)
            raise ConnectionError("Kết nối bị ngắt đột ngột khi đang đọc header.")
        if ch == delimiter:
            return buf.decode("utf-8", errors="replace")
        buf.extend(ch)
        if len(buf) > max_len:
            raise ValueError("Header vượt quá độ dài cho phép.")


def send_ident(sock: socket.socket, name: str, tcp_port: int):
    sock.sendall(f"IDENT|{name}|{tcp_port}|".encode("utf-8"))


def send_text_message(sock: socket.socket, text: str):
    payload = text.encode("utf-8")
    header = f"MSG|{len(payload)}|".encode("utf-8")
    sock.sendall(header + payload)
    
def send_file(sock: socket.socket, filename, file_size):
    sock.sendall(f"FILE|{filename}|{file_size}|".encode("utf-8"))

def send_bye(sock: socket.socket):
    try:
        sock.sendall(b"BYE|")
    except OSError:
        pass
