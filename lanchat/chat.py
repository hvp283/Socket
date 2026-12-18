import os
import socket
import struct
import threading

from .config import CONNECT_TIMEOUT, ENCODING, MAX_MSG, SEND_TIMEOUT
from .protocol import encode_bye_frame, encode_msg_frame, recv_exact, recv_header
from .ui import ConsoleUI


def parse_sender(args):
    """MSG|<size>|<sender_name>|<sender_port> -> (name, port)."""
    if len(args) != 2 or not args[1].isdigit() or not 1 <= int(args[1]) <= 65535:
        raise ValueError(f"MSG header phải là MSG|<size>|<sender_name>|<sender_port>, nhận được {args!r}")
    return args[0], int(args[1])


def read_msg_payload(sock: socket.socket, length: int) -> str:
    if length > MAX_MSG:
        raise ValueError(f"Tin nhắn vượt quá {MAX_MSG} bytes.")
    return recv_exact(sock, length).decode(ENCODING, errors="replace")


def set_send_timeout(sock: socket.socket, seconds: float):
    """Limit only send(): a stalled peer must not freeze the input line, but recv() may idle forever."""
    if os.name == "nt":
        value = struct.pack("I", int(seconds * 1000))
    else:
        value = struct.pack("ll", int(seconds), 0)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, value)


class ChatManager:
    def __init__(
        self,
        my_name,
        my_port,
        ui: ConsoleUI,
        peers: dict,
        connections: dict,
        state_lock: threading.Lock = None,
    ):
        self.my_name = my_name
        self.my_port = my_port
        self.ui = ui
        self._lock = state_lock or threading.Lock()

        self.peers = {} if peers is None else peers
        self.connections = {} if connections is None else connections

        self.history = {}
        self.pending = {}
        self._send_locks = {}
        self._sent_on = set()  # sockets we already sent a message on
        self.names = {}  # peer_addr -> last known name, also for peers not in the UDP list
        self.current = None

    def _peer_name_locked(self, peer_addr):
        info = self.peers.get(peer_addr)
        if info:
            return info["name"]
        return self.names.get(peer_addr, f"{peer_addr[0]}:{peer_addr[1]}")

    def peer_name(self, peer_addr):
        with self._lock:
            return self._peer_name_locked(peer_addr)

    def _find_addr_locked(self, addr, name=None):
        if addr in self.connections:
            return addr
        if name is not None:
            target_name = name.lower()
            target_ip = addr[0] if isinstance(addr, tuple) else addr
            for peer_addr, peer_info in self.peers.items():
                if peer_info["name"].lower() == target_name and peer_addr[0] == target_ip:
                    return peer_addr
        return None

    def find_peer_by_name(self, name):
        target = name.lower()
        with self._lock:
            for addr, info in self.peers.items():
                if info["name"].lower() == target:
                    return addr, info
            # someone who messaged us but whose HELLO never arrived (e.g. broadcast blocked)
            for addr in list(self.connections) + list(self.pending):
                known = self.names.get(addr)
                if known and known.lower() == target:
                    return addr, {"name": known}
        return None

    def current_peer(self):
        with self._lock:
            return self.current

    def unread_count(self, addr, name=None):
        with self._lock:
            conn_key = self._find_addr_locked(addr, name) or addr
            return len(self.pending.get(conn_key, []))

    def is_current(self, addr, name=None):
        with self._lock:
            conn_key = self._find_addr_locked(addr, name) or addr
            return self.current is not None and self.current == conn_key

    def open_chat(self, peer):
        peer_addr, peer_info = peer
        name = peer_info["name"]

        with self._lock:
            sock = self.connections.get(peer_addr) if peer_addr is not None else None
            already = (sock is not None and peer_addr == self.current)

        if already:
            self.ui.print_line(f"[*] Already chatting with {name}")
            return True

        new = sock is None
        if new:
            ip, port = peer_addr
            try:
                sock = socket.create_connection((ip, port), timeout=CONNECT_TIMEOUT)
                sock.settimeout(None)
            except OSError as e:
                self.ui.print_line(f"[!] Cannot connect to {name} ({ip}:{port}): {e}")
                return False

            self._register(sock, peer_addr)
            threading.Thread(
                target=self.receive_loop,
                args=(sock, peer_addr, name),
                name=f"chat-recv-{name}",
                daemon=True,
            ).start()

        with self._lock:
            self.current = peer_addr
            self.names[peer_addr] = name
            unread = self.pending.pop(peer_addr, [])

        ip, port = peer_addr
        if new:
            self.ui.print_line(f"[*] Connected to {name} ({ip}:{port})")
        if unread or not new:
            self.ui.print_line(f"[*] Switched to {name} — {len(unread)} unread:")
        for text in unread:
            self.ui.print_line(f"[{name}] {text}")
        return True

    def _register(self, sock, peer_addr):
        set_send_timeout(sock, SEND_TIMEOUT)
        old_sock = None
        with self._lock:
            existing = self.connections.get(peer_addr)
            # If we already sent on the old one, both sides opened a chat at once: closing it
            # would kill the peer's link too, so keep it open; its receive loop still runs.
            if existing is not None and existing is not sock and existing not in self._sent_on:
                old_sock = existing
            self.connections[peer_addr] = sock
            self._send_locks[peer_addr] = threading.Lock()
            self.history.setdefault(peer_addr, [])
        if old_sock is not None:
            self._close_socket(old_sock, send_bye=False)

    def handle_incoming(self, sock, addr, length, args):
        peer_name, peer_port = parse_sender(args)
        text = read_msg_payload(sock, length)
        sock.settimeout(None)
        peer_addr = (addr[0], peer_port)
        with self._lock:
            self.names[peer_addr] = peer_name
        self._register(sock, peer_addr)
        self._on_message(peer_addr, peer_name, text)
        self.receive_loop(sock, peer_addr, peer_name)

    def receive_loop(self, sock, peer_addr, peer_name):
        bye = False
        reason = None
        try:
            while True:
                header = recv_header(sock)
                if header is None:
                    break
                cmd, length, args = header
                if cmd == "MSG":
                    if len(args) >= 1 and args[0]:
                        peer_name = args[0]
                        with self._lock:
                            self.names[peer_addr] = peer_name
                    text = read_msg_payload(sock, length)
                    self._on_message(peer_addr, peer_name, text)
                elif cmd == "BYE":
                    bye = True
                    break
                else:
                    raise ValueError(f"unexpected {cmd} frame on a chat connection")
        except ValueError as e:
            reason = f"protocol error: {e}"
        except OSError as e:
            reason = str(e)
        finally:
            self._on_closed(sock, peer_addr, peer_name, bye, reason)

    def _on_message(self, peer_addr, peer_name, text):
        with self._lock:
            self.history.setdefault(peer_addr, []).append((peer_name, text))
            if self.current == peer_addr:
                line = f"[{peer_name}] {text}"
            else:
                queue = self.pending.setdefault(peer_addr, [])
                queue.append(text)
                line = f"[*] New message from {peer_name} ({len(queue)} unread)"
        self.ui.print_line(line)

    def _on_closed(self, sock, peer_addr, peer_name, bye, reason):
        self._close_socket(sock, send_bye=False)
        with self._lock:
            mapped = self.connections.get(peer_addr)
            if mapped is not sock:
                if not (bye and mapped is not None):
                    return
                # BYE on a superseded connection: the peer left, so end the one we use too
                self._close_socket(mapped, send_bye=False)
            del self.connections[peer_addr]
            self._send_locks.pop(peer_addr, None)
            was_current = (self.current == peer_addr)
            if was_current:
                self.current = None

        if bye:
            msg = f"[*] {peer_name} left the chat"
        else:
            msg = f"[!] Connection to {peer_name} lost" + (f" ({reason})" if reason else "")
        if was_current:
            msg += " — back to main prompt (/list, /chat <name>)"
        self.ui.print_line(msg)

    def on_peer_offline(self, peer_addr):
        with self._lock:
            sock = self.connections.pop(peer_addr, None)
            self._send_locks.pop(peer_addr, None)
            if self.current == peer_addr:
                self.current = None
        if sock is not None:
            self._close_socket(sock, send_bye=False)

    def _close_socket(self, sock, send_bye=False, send_lock=None):
        if sock is None:
            return
        self._sent_on.discard(sock)
        if send_bye:
            if send_lock is None:
                send_lock = threading.Lock()
            try:
                with send_lock:
                    sock.sendall(encode_bye_frame())
            except OSError:
                pass

        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

    def send_text(self, text):
        size = len(text.encode(ENCODING))
        if size > MAX_MSG:
            self.ui.print_line(f"[!] Message too long ({size} bytes > {MAX_MSG} bytes) — not sent")
            return False

        with self._lock:
            peer_addr = self.current
            sock = self.connections.get(peer_addr) if peer_addr is not None else None
            send_lock = self._send_locks.get(peer_addr) if peer_addr is not None else None
            if sock is not None and send_lock is None:
                send_lock = threading.Lock()
                self._send_locks[peer_addr] = send_lock
            if peer_addr is not None and sock is None:
                self.current = None
            peer_name = self._peer_name_locked(peer_addr) if peer_addr is not None else ""

        if peer_addr is None:
            self.ui.print_line("[!] No chat selected — use /list then /chat <name|number>")
            return False
        if sock is None:
            self.ui.print_line("[!] Not connected any more — use /chat <name> to reconnect")
            return False

        try:
            with send_lock:
                self._sent_on.add(sock)  # before sending, so a racing _register sees it
                sock.sendall(encode_msg_frame(text, self.my_name, self.my_port))
        except OSError as e:
            self.ui.print_line(f"[!] Failed to send to {peer_name}: {e}")
            with self._lock:
                if self.connections.get(peer_addr) is sock:
                    del self.connections[peer_addr]
                self._send_locks.pop(peer_addr, None)
                if self.current == peer_addr:
                    self.current = None
            self._close_socket(sock, send_bye=False)
            return False

        with self._lock:
            self.history.setdefault(peer_addr, []).append((self.my_name, text))
        self.ui.print_line(f"[{self.my_name}] {text}")
        return True

    def leave(self):
        with self._lock:
            peer_addr = self.current
            self.current = None
            sock = self.connections.pop(peer_addr, None) if peer_addr is not None else None
            send_lock = self._send_locks.pop(peer_addr, None) if peer_addr is not None else None
            peer_name = self._peer_name_locked(peer_addr) if peer_addr is not None else ""

        if peer_addr is None:
            self.ui.print_line("[!] You are not chatting with anyone")
            return
        self._close_socket(sock, send_bye=True, send_lock=send_lock)
        self.ui.print_line(f"[*] Left the chat with {peer_name}")

    def close_all(self):
        with self._lock:
            connections = [
                (peer_addr, peer_sock, self._send_locks.get(peer_addr))
                for peer_addr, peer_sock in self.connections.items()
            ]
            self.connections.clear()
            self._send_locks.clear()
            self.current = None
        for _, sock, send_lock in connections:
            self._close_socket(sock, send_bye=True, send_lock=send_lock)