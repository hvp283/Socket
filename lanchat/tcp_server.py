import os
import socket
import threading

from .config import ENCODING, LISTEN_BACKLOG
from .protocol import FrameReader, ProtocolError, parse_sender


def make_listen_socket(host, port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind((host, port))
        s.listen(LISTEN_BACKLOG)
    except OSError:
        s.close()
        raise
    return s


class TcpServer:
    def __init__(self, port, chat, files, ui, host=""):
        self.host = host
        self.port = port
        self.chat = chat
        self.files = files
        self.ui = ui
        self.sock = None
        self._stop = threading.Event()

    def start(self):
        self.sock = make_listen_socket(self.host, self.port)
        self.sock.settimeout(1.0)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._accept_loop, name="tcp-acceptor", daemon=True).start()
        return self.port

    def stop(self):
        self._stop.set()
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass

    def _accept_loop(self):
        while not self._stop.is_set():
            try:
                conn, addr = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    break
                continue
            conn.settimeout(None)
            threading.Thread(
                target=self._handle, args=(conn, addr),
                name=f"tcp-recv-{addr[0]}:{addr[1]}", daemon=True,
            ).start()

    def _handle(self, sock, addr):
        reader = FrameReader(sock)
        try:
            frame = reader.read_frame()
            if frame is None or frame.cmd == "BYE":
                sock.close()
            elif frame.cmd == "MSG":
                name, port = parse_sender(frame.args)
                text = frame.payload.decode(ENCODING, errors="replace")
                self.chat.handle_incoming(sock, reader, name, (addr[0], port), text)
            else:
                if len(frame.args) != 2:
                    raise ProtocolError("FILE header must be FILE|<size>|<filename>|<name>")
                filename, name = frame.args
                self.files.receive(sock, reader, name, filename, frame.length)
        except ProtocolError as e:
            sock.close()
            if not self._stop.is_set():
                self.ui.show_message(f"[!] Rejected connection from {addr[0]}:{addr[1]}: {e}")
        except OSError:
            sock.close()
        except Exception as e:
            self.ui.show_message(f"[!] Error on connection from {addr[0]}:{addr[1]}: {e}")
            sock.close()
