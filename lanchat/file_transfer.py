import os
import re
import socket
import threading
import time

from .config import (
    CHUNK_SIZE,
    CONNECT_TIMEOUT,
    FILE_IDLE_TIMEOUT,
    PROGRESS_STEP,
)
from .protocol import build_header

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def sanitize_filename(name):
    name = name.replace("\\", "/").split("/")[-1]
    name = _INVALID_CHARS.sub("_", name).strip().rstrip(". ")
    if not name or name in (".", ".."):
        return None
    stem = name.split(".")[0].upper()
    if stem in _RESERVED:
        name = "_" + name
    if len(name) > 200:
        root, ext = os.path.splitext(name)
        name = root[: 200 - len(ext)] + ext
    return name


class _Progress:
    def __init__(self, ui, label, total):
        self.ui = ui
        self.label = label
        self.total = total
        self.last_step = 0

    def update(self, done):
        pct = 100 if self.total == 0 else done * 100 // self.total
        step = pct // PROGRESS_STEP * PROGRESS_STEP
        if step > self.last_step:
            self.last_step = step
            self.ui.show_message(f"{self.label} {step}%")


class FileTransfer:
    def __init__(self, my_name, downloads, ui):
        self.my_name = my_name
        self.downloads = downloads
        self.ui = ui
        self._lock = threading.Lock()
        self._active = set()
        self._stopping = False

    def _track(self, sock):
        with self._lock:
            self._active.add(sock)

    def _untrack(self, sock):
        with self._lock:
            self._active.discard(sock)

    def stop(self):
        with self._lock:
            self._stopping = True
            socks = list(self._active)
        for s in socks:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                s.close()
            except OSError:
                pass
        end = time.monotonic() + 2
        while time.monotonic() < end:
            with self._lock:
                if not self._active:
                    return
            time.sleep(0.02)

    def send_file(self, path, key, peer_name):
        path = path.strip().strip('"').strip("'")
        if not path or not os.path.isfile(path):
            self.ui.show_message(f"[!] File not found: {path}")
            return None
        filename = os.path.basename(path).replace("|", "_")
        try:
            build_header("FILE", 0, filename, self.my_name)
        except ValueError:
            self.ui.show_message(f"[!] File name too long: {filename}")
            return None
        t = threading.Thread(
            target=self._send_worker,
            args=(path, filename, key, peer_name),
            name=f"file-send-{filename}",
            daemon=True,
        )
        t.start()
        return t

    def _send_worker(self, path, filename, key, peer_name):
        sock = None
        try:
            size = os.path.getsize(path)
            self.ui.show_message(
                f"[*] Sending {filename} ({human_size(size)}) to {peer_name} ..."
            )
            sock = socket.create_connection(key, timeout=CONNECT_TIMEOUT)
            self._track(sock)
            sock.settimeout(FILE_IDLE_TIMEOUT)
            sock.sendall(build_header("FILE", size, filename, self.my_name))

            progress = _Progress(self.ui, f"[*] Sending {filename}:", size)
            sent = 0
            with open(path, "rb") as f:
                while sent < size:
                    chunk = f.read(min(CHUNK_SIZE, size - sent))
                    if not chunk:
                        raise OSError("file became shorter while sending")
                    sock.sendall(chunk)
                    sent += len(chunk)
                    progress.update(sent)
            progress.update(sent)
            self.ui.show_message(f"[*] Sent {filename} to {peer_name} — Done")
        except OSError as e:
            if not self._stopping:
                self.ui.show_message(f"[!] Sending {filename} to {peer_name} failed: {e}")
        finally:
            if sock is not None:
                self._untrack(sock)
                try:
                    sock.close()
                except OSError:
                    pass

    def _create(self, filename):
        os.makedirs(self.downloads, exist_ok=True)
        root, ext = os.path.splitext(filename)
        i = 0
        while True:
            candidate = filename if i == 0 else f"{root}({i}){ext}"
            path = os.path.join(self.downloads, candidate)
            try:
                return path, open(path, "xb")
            except FileExistsError:
                i += 1

    def receive(self, sock, reader, sender_name, raw_name, size):
        self._track(sock)
        try:
            filename = sanitize_filename(raw_name)
            if filename is None:
                self.ui.show_message(f"[!] Rejected file from {sender_name}: invalid file name")
                return
            try:
                sock.settimeout(FILE_IDLE_TIMEOUT)
                path, f = self._create(filename)
            except OSError as e:
                self.ui.show_message(f"[!] Cannot save {filename} from {sender_name}: {e}")
                return

            self.ui.show_message(
                f"[*] Receiving {filename} ({human_size(size)}) from {sender_name} ..."
            )
            progress = _Progress(self.ui, f"[*] Receiving {filename}:", size)
            ok = False
            try:
                got = 0
                with f:
                    for chunk in reader.iter_payload(size):
                        f.write(chunk)
                        got += len(chunk)
                        progress.update(got)
                progress.update(got)
                ok = True
                self.ui.show_message(
                    f"[*] Received {os.path.basename(path)} from {sender_name} -> {path}"
                )
            except OSError as e:
                self.ui.show_message(
                    f"[!] Receiving {filename} from {sender_name} failed: {e} "
                    f"— partial file deleted"
                )
            finally:
                if not ok:
                    try:
                        os.remove(path)
                    except OSError:
                        pass
        finally:
            self._untrack(sock)
            try:
                sock.close()
            except OSError:
                pass
