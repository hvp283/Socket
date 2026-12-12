import socket
import threading

from .config import CONNECT_TIMEOUT, ENCODING, MAX_MSG
from .protocol import FrameReader, ProtocolError, encode_frame


class Connection:
    def __init__(self, sock, reader, name, key, outgoing):
        self.sock = sock
        self.reader = reader
        self.name = name
        self.key = key
        self.outgoing = outgoing
        self.send_lock = threading.Lock()
        self.closed = False
        self.closed_by_us = False
        self._close_lock = threading.Lock()

    def send(self, data):
        with self.send_lock:
            self.sock.sendall(data)

    def close(self, send_bye=False, by_us=True):
        with self._close_lock:
            if self.closed:
                return
            self.closed = True
            self.closed_by_us = by_us
        if send_bye:
            try:
                self.send(encode_frame("BYE"))
            except OSError:
                pass
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


class ChatManager:
    def __init__(self, my_name, my_port, ui):
        self.my_name = my_name
        self.my_port = my_port
        self.ui = ui
        self._lock = threading.Lock()
        self.connections = {}
        self.history = {}
        self.pending = {}
        self.names = {}
        self.current = None

    def _find_conn_locked(self, key, name=None):
        conn = self.connections.get(key)
        if conn is None and name is not None:
            for c in self.connections.values():
                if c.name == name and c.key[1] == key[1]:
                    return c
        return conn

    def find_key_by_name(self, name):
        with self._lock:
            for c in self.connections.values():
                if c.name.lower() == name.lower():
                    return c.key, c.name
        return None

    def current_peer(self):
        with self._lock:
            if self.current is None:
                return None
            return self.current, self.names.get(self.current, "?")

    def unread_count(self, key, name=None):
        with self._lock:
            conn = self._find_conn_locked(key, name)
            k = conn.key if conn else key
            return len(self.pending.get(k, []))

    def is_current(self, key, name=None):
        with self._lock:
            conn = self._find_conn_locked(key, name)
            k = conn.key if conn else key
            return self.current is not None and self.current == k

    def open_chat(self, key, name):
        with self._lock:
            conn = self._find_conn_locked(key, name)
            if conn is not None and conn.key == self.current:
                already = True
            else:
                already = False
        if already:
            self.ui.show_message(f"[*] Already chatting with {conn.name}")
            return True

        new = conn is None
        if new:
            ip, port = key
            try:
                sock = socket.create_connection((ip, port), timeout=CONNECT_TIMEOUT)
                sock.settimeout(None)
            except OSError as e:
                self.ui.show_message(f"[!] Cannot connect to {name} ({ip}:{port}): {e}")
                return False
            conn = Connection(sock, FrameReader(sock), name, key, outgoing=True)
            self._register(conn)
            threading.Thread(
                target=self.receive_loop, args=(conn,), name=f"chat-recv-{name}", daemon=True
            ).start()

        with self._lock:
            self.current = conn.key
            unread = self.pending.pop(conn.key, [])

        ip, port = conn.key
        if new:
            self.ui.show_message(f"[*] Connected to {conn.name} ({ip}:{port})")
        if unread or not new:
            self.ui.show_message(f"[*] Switched to {conn.name} — {len(unread)} unread:")
        for text in unread:
            self.ui.show_message(f"[{conn.name}] {text}")
        return True

    def _register(self, conn):
        with self._lock:
            self.connections[conn.key] = conn
            self.names[conn.key] = conn.name
            self.history.setdefault(conn.key, [])

    def handle_incoming(self, sock, reader, name, key, first_text):
        conn = Connection(sock, reader, name, key, outgoing=False)
        self._register(conn)
        self._on_message(conn, first_text)
        self.receive_loop(conn)

    def receive_loop(self, conn):
        bye = False
        reason = None
        try:
            while True:
                frame = conn.reader.read_frame()
                if frame is None:
                    break
                if frame.cmd == "MSG":
                    self._on_message(conn, frame.payload.decode(ENCODING, errors="replace"))
                elif frame.cmd == "BYE":
                    bye = True
                    break
                else:
                    raise ProtocolError(f"unexpected {frame.cmd} frame on a chat connection")
        except ProtocolError as e:
            reason = f"protocol error: {e}"
        except OSError as e:
            reason = str(e) or e.__class__.__name__
        finally:
            conn.close(by_us=False)
            self._on_closed(conn, bye, reason)

    def _on_message(self, conn, text):
        with self._lock:
            self.history.setdefault(conn.key, []).append((conn.name, text))
            if self.current == conn.key:
                line = f"[{conn.name}] {text}"
            else:
                queue = self.pending.setdefault(conn.key, [])
                queue.append(text)
                line = f"[*] New message from {conn.name} ({len(queue)} unread)"
        self.ui.show_message(line)

    def _on_closed(self, conn, bye, reason):
        if conn.closed_by_us:
            return
        with self._lock:
            if self.connections.get(conn.key) is not conn:
                return
            del self.connections[conn.key]
            was_current = self.current == conn.key
            if was_current:
                self.current = None
        if bye:
            msg = f"[*] {conn.name} left the chat"
        else:
            msg = f"[!] Connection to {conn.name} lost" + (f" ({reason})" if reason else "")
        if was_current:
            msg += " — back to main prompt (/list, /chat <name>)"
        self.ui.show_message(msg)

    def send_text(self, text):
        data = text.encode(ENCODING)
        if len(data) > MAX_MSG:
            self.ui.show_message(
                f"[!] Message too long ({len(data)} bytes > {MAX_MSG} bytes) — not sent"
            )
            return False
        with self._lock:
            key = self.current
            conn = self.connections.get(key) if key is not None else None
            if key is not None and conn is None:
                self.current = None
        if key is None:
            self.ui.show_message("[!] No chat selected — use /list then /chat <name|number>")
            return False
        if conn is None:
            self.ui.show_message("[!] Not connected any more — use /chat <name> to reconnect")
            return False
        try:
            conn.send(encode_frame("MSG", data, self.my_name, self.my_port))
        except OSError as e:
            self.ui.show_message(f"[!] Failed to send to {conn.name}: {e}")
            conn.close(by_us=False)
            return False
        with self._lock:
            self.history.setdefault(conn.key, []).append((self.my_name, text))
        self.ui.show_message(f"[{self.my_name}] {text}")
        return True

    def leave(self):
        with self._lock:
            key = self.current
            self.current = None
            conn = self.connections.pop(key, None) if key is not None else None
        if key is None:
            self.ui.show_message("[!] You are not chatting with anyone")
            return
        if conn is not None:
            conn.close(send_bye=True)
        self.ui.show_message(f"[*] Left the chat with {self.names.get(key, '?')}")

    def close_all(self):
        with self._lock:
            conns = list(self.connections.values())
            self.connections.clear()
            self.current = None
        for conn in conns:
            conn.close(send_bye=True)
