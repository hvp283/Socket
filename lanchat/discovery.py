import socket
import threading
import time

from .protocol import *
from .ui import ConsoleUI


class Discovery:
    def __init__(
        self,
        name: str,
        tcp_port: int,
        udp_port: int,
        bcast_addr: str,
        status: str,
        peers: dict,
        connections: dict,
        ui: ConsoleUI = None,
        state_lock: threading.Lock = None,
        on_peer_offline=None,
    ):
        self.name = name
        self.tcp_port = tcp_port
        self.udp_port = udp_port
        self.bcast_addr = bcast_addr
        self.status = status
        self.running = True

        self.ui = ui or ConsoleUI()
        self.state_lock = state_lock or threading.Lock()
        self.wake_event = threading.Event()
        self.on_peer_offline = on_peer_offline

        self.peers = peers
        self.connections = connections
        self.udp_socket = None

    def _create_udp_socket(self) -> socket.socket:
        udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        udp_sock.bind(("", self.udp_port))
        udp_sock.settimeout(1.0)
        return udp_sock

    def udp_broadcaster(self, udp_sock: socket.socket):
        while self.running:
            with self.state_lock:
                current_status = self.status
            try:
                packet = make_hello_packet(self.name, self.tcp_port, current_status)
                udp_sock.sendto(packet, (self.bcast_addr, self.udp_port))
            except OSError as e:
                if self.running:
                    self.ui.print_line(f"[!] UDP broadcast error: {e}")

            self.wake_event.wait(DISCOVERY_INTERVAL)
            self.wake_event.clear()

    def _send_udp_leave(self, udp_sock: socket.socket):
        packet = make_leave_packet(self.name, self.tcp_port)
        for _ in range(2):
            try:
                udp_sock.sendto(packet, (self.bcast_addr, self.udp_port))
            except OSError:
                pass

    def udp_listener(self, udp_sock: socket.socket):
        while self.running:
            try:
                data, addr = udp_sock.recvfrom(1024)
            except socket.timeout:
                self._cleanup_offline_peers()
                continue
            except OSError:
                break

            packet = parse_udp_packet(data)
            if not packet:
                continue
            if packet["name"] == self.name and packet["port"] == self.tcp_port:
                continue

            peer_addr = (addr[0], packet["port"])
            now = time.monotonic()

            if packet["cmd"] == "HELLO":
                notify = None
                with self.state_lock:
                    existing = self.peers.get(peer_addr)
                    if existing is None:
                        badge = "" if packet["status"] == "online" else f" ({packet['status']})"
                        notify = f"[*] {packet['name']} ({addr[0]}:{packet['port']}) is online{badge}"
                    elif existing["name"] != packet["name"]:
                        notify = f"[*] {existing['name']} is now called {packet['name']}"
                    elif existing["status"] != packet["status"]:
                        notify = f"[*] {packet['name']} is now {packet['status']}"

                    self.peers[peer_addr] = {
                        "name": packet["name"],
                        "ip": addr[0],
                        "port": packet["port"],
                        "status": packet["status"],
                        "last_seen": now,
                    }
                if notify:
                    self.ui.print_line(notify)

            elif packet["cmd"] == "LEAVE":
                left_name = None
                with self.state_lock:
                    info = self.peers.pop(peer_addr, None)
                    if info:
                        left_name = info["name"]

                if left_name:
                    if self.on_peer_offline:
                        self.on_peer_offline(peer_addr)
                    self.ui.print_line(f"[*] {left_name} is offline")

            self._cleanup_offline_peers()

    def _cleanup_offline_peers(self):
        now = time.monotonic()
        expired = []

        with self.state_lock:
            for peer_addr, info in list(self.peers.items()):
                if now - info["last_seen"] > PEER_TIMEOUT:
                    expired.append((peer_addr, info["name"]))
                    self.peers.pop(peer_addr, None)

        for peer_addr, name in expired:
            if self.on_peer_offline:
                self.on_peer_offline(peer_addr)
            self.ui.print_line(f"[*] {name} is offline (timeout)")

    def set_status(self, new_status: str):
        with self.state_lock:
            self.status = new_status
        self.wake_event.set()

    def start(self):
        self.udp_socket = self._create_udp_socket()
        threading.Thread(target=self.udp_broadcaster, args=(self.udp_socket,), daemon=True).start()
        threading.Thread(target=self.udp_listener, args=(self.udp_socket,), daemon=True).start()

    def stop(self):
        self.running = False
        self.wake_event.set()
        if self.udp_socket is not None:
            self._send_udp_leave(self.udp_socket)
            try:
                self.udp_socket.close()
            except OSError:
                pass