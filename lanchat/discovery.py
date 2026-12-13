import argparse
import socket
import threading
import time

from protocol import *
from ui import ConsoleUI

UDP_PORT = 9999

class Discovery:
    def __init__(self, name: str, tcp_port: int, bcast_addr: str, peers : dict, connections :dict, ui = ConsoleUI):
        self.name = name
        self.tcp_port = tcp_port
        self.udp_port = UDP_PORT
        self.bcast_addr = bcast_addr
        self.status = "online"
        self.running = True

        self.ui = ui
        self.state_lock = threading.Lock()
        self.wake_event = threading.Event()

        # peers[(ip, tcp_port)] = {"name": str, "ip": str, "port": int, "status": str, "last_seen": float}
        self.peers = peers
        self.connections = connections  # (ip, port) -> socket.socket (kết nối TCP 2 chiều dùng chung)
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
                notice = None
                with self.state_lock:
                    existing = self.peers.get(peer_addr,None)
                    if existing is None:
                        format = "" if packet["status"] == "online" else f" ({packet['status']})"
                        notice = f"[*] {packet['name']} ({addr[0]}:{packet['port']}) is online{format}"

                    elif existing["name"] != packet["name"]:
                        notice = f"[*] {existing['name']} is now called {packet['name']}"

                    elif existing["status"] != packet["status"]:
                        notice = f"[*] {packet['name']} is now {packet['status']}"

                    self.peers[peer_addr] = {
                        "name": packet["name"],
                        "ip": addr[0],
                        "port": packet["port"],
                        "status": packet["status"],
                        "last_seen": now,
                    }
                if notice:
                    self.ui.print_line(notice)

            elif packet["cmd"] == "LEAVE":
                left_name = None
                with self.state_lock:
                    info = self.peers.pop(peer_addr, None)
                    if info:
                        left_name = info["name"]

                    # đóng kết nối socket cũ
                    self.connections.pop(peer_addr, None)

                if left_name:
                    self.ui.print_line(f"[*] {left_name} is offline")

            self._cleanup_offline_peers()

    def _cleanup_offline_peers(self):
        now = time.monotonic()
        offline_names = []

        with self.state_lock:
            for peer_addr, info in list(self.peers.items()):
                if now - info["last_seen"] > PEER_TIMEOUT:
                    offline_names.append(info["name"])
                    self.peers.pop(peer_addr,None)

                    # đóng kết nối socket cũ
                    self.connections.pop(peer_addr, None)

        for name in offline_names:
            self.ui.print_line(f"[*] {name} is offline (timeout)")

    def set_status(self, new_status: str):
        if new_status not in ("online", "away"):
            self.ui.print_line("[!] Usage: /status <online|away>")
            return
        with self.state_lock:
            self.status = new_status
        self.wake_event.set()
        self.ui.print_line(f"[*] Status changed to '{new_status}'.")

    def get_online_peers(self):
        with self.state_lock:
            return sorted(
                self.peers.items(),
                key=lambda item: (item[1]["name"].lower(), item[0][0], item[0][1]),
            )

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
