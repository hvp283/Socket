import socket
import threading

from .config import BROADCAST_INTERVAL, MAX_UDP_SIZE, PEER_TIMEOUT, UDP_RECV_TIMEOUT
from .protocol import build_hello, build_leave, parse_udp


def make_udp_socket(udp_port):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except OSError:
            pass
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.bind(("", udp_port))
    return s


def _local_ips():
    ips = set()
    try:
        ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        pass
    return ips


class Discovery:
    def __init__(self, name, tcp_port, udp_port, bcast, peers, ui, get_status):
        self.name = name
        self.tcp_port = tcp_port
        self.udp_port = udp_port
        self.bcast = bcast
        self.peers = peers
        self.ui = ui
        self.get_status = get_status
        self.sock = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._local_ips = _local_ips()
        self._send_error_shown = False

    def start(self):
        self.sock = make_udp_socket(self.udp_port)
        self.sock.settimeout(UDP_RECV_TIMEOUT)
        threading.Thread(target=self._broadcast_loop, name="udp-broadcaster", daemon=True).start()
        threading.Thread(target=self._listen_loop, name="udp-listener", daemon=True).start()

    def announce_now(self):
        self._wake.set()

    def stop(self):
        if self._stop.is_set():
            return
        self._stop.set()
        self._wake.set()
        if self.sock is not None:
            packet = build_leave(self.name, self.tcp_port)
            for _ in range(2):
                try:
                    self.sock.sendto(packet, (self.bcast, self.udp_port))
                except OSError:
                    break
            try:
                self.sock.close()
            except OSError:
                pass

    def _is_self(self, ip, msg):
        if msg["port"] != self.tcp_port:
            return False
        return msg["name"] == self.name or ip.startswith("127.") or ip in self._local_ips

    def _broadcast_loop(self):
        while not self._stop.is_set():
            try:
                packet = build_hello(self.name, self.tcp_port, self.get_status())
                self.sock.sendto(packet, (self.bcast, self.udp_port))
                self._send_error_shown = False
            except OSError as e:
                if self._stop.is_set():
                    break
                if not self._send_error_shown:
                    self._send_error_shown = True
                    self.ui.show_message(f"[!] UDP broadcast to {self.bcast} failed: {e}")
            self._wake.wait(BROADCAST_INTERVAL)
            self._wake.clear()

    def _listen_loop(self):
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(MAX_UDP_SIZE)
            except socket.timeout:
                data = None
            except ConnectionResetError:
                continue
            except OSError:
                if self._stop.is_set():
                    break
                continue

            if data:
                self._handle_packet(data, addr[0])

            for peer in self.peers.expire(PEER_TIMEOUT):
                self.ui.show_message(f"[*] {peer.name} is offline")

    def _handle_packet(self, data, ip):
        msg = parse_udp(data)
        if msg is None or self._is_self(ip, msg):
            return
        if msg["cmd"] == "HELLO":
            event, peer = self.peers.update(msg["name"], ip, msg["port"], msg["status"])
            if event == "new":
                extra = "" if peer.status == "online" else f" ({peer.status})"
                self.ui.show_message(f"[*] {peer.name} is online{extra}")
            elif event == "status":
                self.ui.show_message(f"[*] {peer.name} is now {peer.status}")
            elif event == "renamed":
                self.ui.show_message(f"[*] Peer {ip}:{peer.port} is now called {peer.name}")
        elif msg["cmd"] == "LEAVE":
            peer = self.peers.remove(ip, msg["port"])
            if peer is not None:
                self.ui.show_message(f"[*] {peer.name} is offline")
