import os
import re
import shutil
import socket
import threading

from .config import (
    CHUNK_SIZE,
    CONNECT_TIMEOUT,
    DEFAULT_DOWNLOADS,
    FILE_IDLE_TIMEOUT,
    MAX_HEADER,
    PROGRESS_STEP,
)
from .protocol import FILE_ACK, encode_file_header, recv_exact
from .ui import ConsoleUI

STOP_WAIT = 3.0  # seconds stop() waits for transfers to clean up (delete partial files)

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def fit_filename(filename: str, file_size: int, sender: str) -> str:
    """Shorten the name (keeping the extension) so the FILE header fits in MAX_HEADER bytes."""
    budget = MAX_HEADER - len(encode_file_header("", file_size, sender))
    root, ext = os.path.splitext(filename)
    while root and len((root + ext).encode("utf-8")) > budget:
        root = root[:-1]
    return root + ext


class FileTransferManager:
    def __init__(self, name: str, tcp_port: int, ui: ConsoleUI, download_dir: str = DEFAULT_DOWNLOADS):
        self.name = name
        self.tcp_port = tcp_port
        self.download_dir = download_dir
        self.running = True

        self.ui = ui
        self.state_lock = threading.Condition()
        self.active_file_sockets = set()

        os.makedirs(self.download_dir, exist_ok=True)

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

    def _create_unique_file(self, filename: str):
        os.makedirs(self.download_dir, exist_ok=True)
        root, ext = os.path.splitext(filename)
        idx = 0
        while True:
            candidate = filename if idx == 0 else f"{root}({idx}){ext}"
            path = os.path.join(self.download_dir, candidate)
            try:
                return path, open(path, "xb")
            except FileExistsError:
                idx += 1

    def _track(self, sock):
        with self.state_lock:
            self.active_file_sockets.add(sock)

    def _untrack(self, sock):
        with self.state_lock:
            self.active_file_sockets.discard(sock)
            self.state_lock.notify_all()

    def send_file(self, peer_key: tuple, peer_name: str, filepath: str):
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
            filename = fit_filename(filename, file_size, self.name)
            header = encode_file_header(filename, file_size, self.name)
            self.ui.print_line(f"[*] Sending {filename} ({file_size} bytes) to {peer_name} ...")

            sock = socket.create_connection(peer_key, timeout=CONNECT_TIMEOUT)
            self._track(sock)
            if not self.running:
                raise OSError("quitting")
            sock.settimeout(FILE_IDLE_TIMEOUT)

            sock.sendall(header)

            sent = 0
            last_step = 0
            with open(filepath, "rb") as f:
                while sent < file_size:
                    chunk = f.read(min(CHUNK_SIZE, file_size - sent))
                    if not chunk:
                        raise OSError("File got shorter while sending")
                    sock.sendall(chunk)
                    sent += len(chunk)

                    pct = 100 if file_size == 0 else (sent * 100 // file_size)
                    step = (pct // PROGRESS_STEP) * PROGRESS_STEP
                    if step > last_step:
                        last_step = step
                        self.ui.print_line(f"[*] Sending {filename}: {step}%")

            try:
                ack_ok = recv_exact(sock, len(FILE_ACK)) == FILE_ACK
            except (ConnectionError, OSError):
                ack_ok = False
            if ack_ok:
                self.ui.print_line(f"[*] Sent {filename} to {peer_name} — Done.")
            elif self.running:
                self.ui.print_line(
                    f"[!] Sent {filename} to {peer_name}, but the receiver did not confirm saving it"
                )
        except (OSError, ValueError) as e:
            if self.running:
                self.ui.print_line(f"[!] Sending {filename} to {peer_name} failed: {e}")
            else:
                self.ui.print_line(f"[!] Sending {filename} to {peer_name} cancelled (quitting)")
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
                self._untrack(sock)

    def receive_file_stream(self, conn: socket.socket, sender: str, raw_filename: str, file_size: int):
        filename = self._sanitize_filename(raw_filename)
        if filename is None:
            self.ui.print_line(f"[!] Rejected file from {sender}: invalid file name")
            return

        # tracked before the file exists, so stop() always waits for its cleanup
        self._track(conn)
        path = None
        completed = False
        try:
            if not self.running:
                return
            try:
                os.makedirs(self.download_dir, exist_ok=True)
                free = shutil.disk_usage(self.download_dir).free
                if file_size > free:
                    self.ui.print_line(
                        f"[!] Rejected {filename} from {sender}: {file_size} bytes, only {free} free on disk"
                    )
                    return
                conn.settimeout(FILE_IDLE_TIMEOUT)
                path, file = self._create_unique_file(filename)
            except OSError as e:
                self.ui.print_line(f"[!] Cannot save {filename} from {sender}: {e}")
                return

            self.ui.print_line(f"[*] Receiving {filename} ({file_size} bytes) from {sender} ...")
            received = 0
            last_step = 0
            try:
                with file:
                    while received < file_size:
                        chunk = conn.recv(min(CHUNK_SIZE, file_size - received))
                        if not chunk:
                            raise ConnectionError("Connection error while receive file")
                        file.write(chunk)
                        received += len(chunk)

                        pct = 100 if file_size == 0 else (received * 100 // file_size)
                        step = (pct // PROGRESS_STEP) * PROGRESS_STEP
                        if step > last_step:
                            last_step = step
                            self.ui.print_line(f"[*] Receiving {filename}: {step}%")

                completed = True
                try:
                    conn.sendall(FILE_ACK)
                except OSError:
                    pass  # file is saved; the sender just won't see the confirmation
                self.ui.print_line(f"[*] Received {os.path.basename(path)} from {sender} -> {path}")
            except (ConnectionError, OSError) as e:
                if self.running:
                    reason = f"failed: {e}"
                else:
                    reason = "cancelled (quitting)"
                self.ui.print_line(f"[!] Receiving {filename} from {sender} {reason} — partial file deleted")
        finally:
            if not completed and path is not None and os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass
            self._untrack(conn)

    def stop(self):
        self.running = False
        with self.state_lock:
            file_socks = list(self.active_file_sockets)

        for s in file_socks:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                s.close()
            except OSError:
                pass

        # wait for the worker threads to delete partial files before the process exits
        with self.state_lock:
            self.state_lock.wait_for(lambda: not self.active_file_sockets, timeout=STOP_WAIT)
