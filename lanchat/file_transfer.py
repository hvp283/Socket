import os
import re
import socket
import threading

from protocol import *
from ui import ConsoleUI

DOWNLOAD_DIR = "downloads"
PROGRESS_STEP = 10
CONNECT_TIMEOUT = 5.0
FILE_IDLE_TIMEOUT = 60.0

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


class FileTransferManager:
    def __init__(self, name: str, tcp_port: int, ui: ConsoleUI, chat=None):
        self.name = name
        self.chat = chat  # ChatManager nhận các kết nối MSG
        self.tcp_port = tcp_port
        self.running = True

        self.ui = ui
        self.state_lock = threading.Lock()
        self.active_file_sockets = set()
        self.server_socket = None

        os.makedirs(DOWNLOAD_DIR, exist_ok=True)

    # ------------------------------------------------------------------
    # Tiện ích làm sạch tên file & tạo file không trùng lặp
    # ------------------------------------------------------------------
    @staticmethod
    def _sanitize_filename(raw_name: str):
        name = raw_name.replace("\\", "/").split("/")[-1]
        name = _INVALID_CHARS.sub("_", name).strip().rstrip(". ")
        if not name or name in (".", ".."):
            return None
        if name.split(".")[0].upper() in _RESERVED_NAMES:
            name = "_" + name
        if len(name) > 200:
            root, ext = os.path.splitext(name)
            name = root[: 200 - len(ext)] + ext
        return name

    @staticmethod
    def _create_unique_file(filename: str):
        os.makedirs(DOWNLOAD_DIR, exist_ok=True)
        root, ext = os.path.splitext(filename)
        idx = 0
        while True:
            candidate = filename if idx == 0 else f"{root}({idx}){ext}"
            path = os.path.join(DOWNLOAD_DIR, candidate)
            try:
                return path, open(path, "xb")
            except FileExistsError:
                idx += 1

    # ------------------------------------------------------------------
    # Chiều gửi File (Chạy trên luồng nền riêng, không chặn chat)
    # ------------------------------------------------------------------
    def send_file_async(self, peer_key: tuple, peer_name: str, filepath: str):
        clean_path = filepath.strip().strip('"').strip("'")
        if not clean_path or not os.path.isfile(clean_path):
            self.ui.print_line(f"[!] File not found: {filepath}")
            return

        threading.Thread(
            target=self.file_sender_worker,
            args=(peer_key, peer_name, clean_path),
            daemon=True,
        ).start()

    def file_sender_worker(self, peer_key: tuple, peer_name: str, filepath: str):
        filename = os.path.basename(filepath).replace("|", "_")
        sock = None
        try:
            file_size = os.path.getsize(filepath)
            self.ui.print_line(f"[*] Sending {filename} ({file_size} bytes) to {peer_name} ...")

            sock = socket.create_connection(peer_key, timeout=CONNECT_TIMEOUT)
            with self.state_lock:
                self.active_file_sockets.add(sock)
            sock.settimeout(FILE_IDLE_TIMEOUT)

            sock.sendall(encode_file_header(filename, file_size, self.name))

            sent = 0
            last_step = 0
            with open(filepath, "rb") as f:
                while sent < file_size:
                    chunk = f.read(min(CHUNK_SIZE, file_size - sent))
                    if not chunk:
                        raise OSError("File bị thay đổi kích thước trong lúc gửi.")
                    sock.sendall(chunk)
                    sent += len(chunk)

                    pct = 100 if file_size == 0 else (sent * 100 // file_size)
                    step = (pct // PROGRESS_STEP) * PROGRESS_STEP
                    if step > last_step:
                        last_step = step
                        self.ui.print_line(f"[*] Sending {filename}: {step}%")

            self.ui.print_line(f"[*] Sent {filename} to {peer_name} — Done.")
        except OSError as e:
            if self.running:
                self.ui.print_line(f"[!] Sending {filename} to {peer_name} failed: {e}")
        finally:
            if sock is not None:
                with self.state_lock:
                    self.active_file_sockets.discard(sock)
                try:
                    sock.close()
                except OSError:
                    pass

    # ------------------------------------------------------------------
    # Chiều nhận File (Tách riêng phần phục vụ FILE từ TCP Server)
    # ------------------------------------------------------------------


    def _create_tcp_socket(self) -> socket.socket:
        tcp_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        tcp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        tcp_sock.bind(("", self.tcp_port))
        tcp_sock.listen(16)
        tcp_sock.settimeout(1.0)
        return tcp_sock

    def tcp_acceptor(self, server_sock: socket.socket):
        while self.running:
            try:
                conn, addr = server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(
                target=self.tcp_receiver, args=(conn, addr), daemon=True
            ).start()

    def tcp_receiver(self, conn: socket.socket, addr):
        # Frame đầu tiên quyết định loại kết nối: FILE (1 file rồi đóng) hoặc MSG (phiên chat)
        try:
            header = recv_header(conn)
            if header is None:
                return
            cmd, length, args = header
            if cmd == "FILE":
                if len(args) == 2:
                    raw_filename, sender_name = args
                    self._receive_file_stream(conn, sender_name, raw_filename, length)
            elif cmd == "MSG" and self.chat is not None:
                self.chat.handle_incoming(conn, addr, length, args)  # chạy vòng nhận chat đến khi đóng
            # BYE ngay frame đầu: không có phiên nào, chỉ cần đóng
        except (ConnectionError, ValueError, OSError) as e:
            if self.running:
                self.ui.print_line(f"[!] Rejected connection from {addr[0]}:{addr[1]}: {e}")
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _receive_file_stream(self, conn: socket.socket, sender: str, raw_filename: str, file_size: int):
        filename = self._sanitize_filename(raw_filename)
        if filename is None:
            self.ui.print_line(f"[!] Rejected file from {sender}: invalid file name")
            return

        try:
            conn.settimeout(FILE_IDLE_TIMEOUT)
            path, file = self._create_unique_file(filename)
        except OSError as e:
            self.ui.print_line(f"[!] Cannot save {filename} from {sender}: {e}")
            return

        with self.state_lock:
            self.active_file_sockets.add(conn)

        self.ui.print_line(f"[*] Receiving {filename} ({file_size} bytes) from {sender} ...")
        received = 0
        last_step = 0
        completed = False

        try:
            with file:
                while received < file_size:
                    chunk = conn.recv(min(CHUNK_SIZE, file_size - received))
                    if not chunk:
                        raise ConnectionError("Mất kết nối giữa chừng khi đang nhận file.")
                    file.write(chunk)
                    received += len(chunk)

                    pct = 100 if file_size == 0 else (received * 100 // file_size)
                    step = (pct // PROGRESS_STEP) * PROGRESS_STEP
                    if step > last_step:
                        last_step = step
                        self.ui.print_line(f"[*] Receiving {filename}: {step}%")

            completed = True
            self.ui.print_line(f"[*] Received {os.path.basename(path)} from {sender} -> {path}")
        except (ConnectionError, OSError) as e:
            if self.running:
                self.ui.print_line(
                    f"[!] Receiving {filename} from {sender} failed: {e} — partial file deleted"
                )
        finally:
            with self.state_lock:
                self.active_file_sockets.discard(conn)
            if not completed and os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass

    def start(self):
        self.server_socket = self._create_tcp_socket()
        threading.Thread(target=self.tcp_acceptor, args=(self.server_socket,), daemon=True).start()

    def stop(self):
        self.running = False
        with self.state_lock:
            file_socks = list(self.active_file_sockets)
            self.active_file_sockets.clear()

        for s in file_socks:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                s.close()
            except OSError:
                pass

        if self.server_socket is not None:
            try:
                self.server_socket.close()
            except OSError:
                pass