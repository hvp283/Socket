import socket
import threading

from .config import LISTEN_BACKLOG
from .protocol import recv_header
from .ui import ConsoleUI


class TcpServer:
    def __init__(self, tcp_port, chat, files, ui: ConsoleUI):
        self.tcp_port = tcp_port
        self.chat = chat
        self.files = files
        self.ui = ui
        self.sock = None
        self._stop = threading.Event()

    def _create_tcp_socket(self):
        tcp_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # On Windows SO_REUSEADDR lets a 2nd instance bind the same port silently
        reuse = getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR)
        tcp_socket.setsockopt(socket.SOL_SOCKET, reuse, 1)
        try:
            tcp_socket.bind(("", self.tcp_port))
            tcp_socket.listen(LISTEN_BACKLOG)
        except OSError:
            tcp_socket.close()
            raise
        tcp_socket.settimeout(1.0)
        return tcp_socket

    def tcp_acceptor(self):
        while not self._stop.is_set():
            try:
                conn, addr = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    break
                continue
            threading.Thread(
                target=self.tcp_receiver,
                args=(conn, addr),
                daemon=True,
            ).start()

    def tcp_receiver(self, conn: socket.socket, addr):
        try:
            header = recv_header(conn)
            if header is None:
                conn.close()
                return

            cmd, length, args = header
            if cmd == "BYE":
                conn.close()
            elif cmd == "MSG":
                self.chat.handle_incoming(conn, addr, length, args)
            elif cmd == "FILE":
                if len(args) != 2:
                    raise ValueError("FILE header must be FILE|<size>|<sender_name>|<file_name>")
                sender_name, file_name = args
                try:
                    self.files.receive_file_stream(conn, sender_name, file_name, length)
                finally:
                    try:
                        conn.close()
                    except OSError:
                        pass
            else:
                raise ValueError(f"Unknown command {cmd}")
        except Exception as e:
            try:
                conn.close()
            except OSError:
                pass
            if not self._stop.is_set():
                self.ui.print_line(f"[!] Rejected connection from {addr[0]}:{addr[1]}: {e}")

    def start(self):
        self.sock = self._create_tcp_socket()
        threading.Thread(
            target=self.tcp_acceptor, name="tcp-acceptor", daemon=True
        ).start()

    def stop(self):
        self._stop.set()
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass