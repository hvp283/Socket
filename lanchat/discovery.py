import socket
import threading
import time

from .config import BROADCAST_INTERVAL, DEFAULT_BCAST, MAX_UDP_SIZE, PEER_TIMEOUT, UDP_RECV_TIMEOUT
from .protocol import make_hello_packet, make_leave_packet, parse_udp_packet
from .ui import ConsoleUI


def is_local_ip(ip: str) -> bool:
    """True if ip belongs to this machine: only a local address can be bound."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind((ip, 0))
        return True
    except OSError:
        return False


def local_ipv4s():
    """IPv4 address of every network card, read again each time so Wi-Fi changes are picked up."""
    try:
        ips = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        return []
    return [ip for ip in ips if not ip.startswith("127.")]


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
        self._local_ips = {}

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
        udp_sock.settimeout(UDP_RECV_TIMEOUT)
        return udp_sock

    def _is_local(self, ip):
        if ip not in self._local_ips:
            self._local_ips[ip] = is_local_ip(ip)
        return self._local_ips[ip]

    def _is_self(self, packet, ip):
        # same name+port on another machine is a different peer
        return packet["name"] == self.name and packet["port"] == self.tcp_port and self._is_local(ip)

    def _broadcast(self, udp_sock: socket.socket, packet: bytes):
        """Send packet to every network card.

        Windows sends 255.255.255.255 out of only one card (the highest priority one, which
        may be a VMware/VPN/loopback adapter), so a socket bound to each card's IP is used
        to make it leave through that card. An explicit --bcast is sent as given.
        Copies from this machine arrive once per card; the listener folds them into 127.0.0.1.
        shortcut: a remote machine with two cards on the same LAN shows up twice in /list;
        de-duplicate by name+port if that ever matters.
        """
        target = (self.bcast_addr, self.udp_port)
        sources = local_ipv4s() if self.bcast_addr == DEFAULT_BCAST else []
        sent = 0
        for ip in sources:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                    s.bind((ip, 0))
                    s.sendto(packet, target)
                sent += 1
            except OSError:
                pass  # this card is down or just changed address; the others still get it
        if not sent:
            udp_sock.sendto(packet, target)  # raises if this fails too, so the caller reports it

    def udp_broadcaster(self, udp_sock: socket.socket):
        failing = False
        while self.running:
            with self.state_lock:
                current_status = self.status
            try:
                packet = make_hello_packet(self.name, self.tcp_port, current_status)
                self._broadcast(udp_sock, packet)
                if failing:
                    failing = False
                    self.ui.print_line("[*] UDP broadcast works again")
            except OSError as e:
                if self.running and not failing:
                    failing = True  # report once, not every few seconds
                    self.ui.print_line(f"[!] UDP broadcast error: {e}")

            self.wake_event.wait(BROADCAST_INTERVAL)
            self.wake_event.clear()

    def _send_udp_leave(self, udp_sock: socket.socket):
        packet = make_leave_packet(self.name, self.tcp_port)
        for _ in range(2):
            try:
                self._broadcast(udp_sock, packet)
            except OSError:
                pass

    def udp_listener(self, udp_sock: socket.socket):
        while self.running:
            try:
                data, addr = udp_sock.recvfrom(MAX_UDP_SIZE)
            except socket.timeout:
                self._cleanup_offline_peers()
                continue
            except OSError:
                # Windows raises for oversized datagrams (WSAEMSGSIZE): skip it, keep listening
                if not self.running:
                    break
                continue

            packet = parse_udp_packet(data)
            if not packet:
                continue
            if self._is_self(packet, addr[0]):
                continue

            # another instance on this machine: its HELLO comes in once per card, keep one entry
            ip = "127.0.0.1" if self._is_local(addr[0]) else addr[0]
            peer_addr = (ip, packet["port"])
            now = time.monotonic()

            if packet["cmd"] == "HELLO":
                notify = None
                with self.state_lock:
                    existing = self.peers.get(peer_addr)
                    if existing is None:
                        badge = "" if packet["status"] == "online" else f" ({packet['status']})"
                        notify = f"[*] {packet['name']} ({ip}:{packet['port']}) is online{badge}"
                    elif existing["name"] != packet["name"]:
                        notify = f"[*] {existing['name']} is now called {packet['name']}"
                    elif existing["status"] != packet["status"]:
                        notify = f"[*] {packet['name']} is now {packet['status']}"

                    self.peers[peer_addr] = {
                        "name": packet["name"],
                        "ip": ip,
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

        # an open chat connection is kept: lost HELLOs do not mean the TCP link is dead
        for peer_addr, name in expired:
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