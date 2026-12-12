import threading
import time
from dataclasses import dataclass, replace


@dataclass
class Peer:
    name: str
    ip: str
    port: int
    status: str
    last_seen: float

    @property
    def key(self):
        return (self.ip, self.port)


class PeerTable:
    def __init__(self):
        self._peers = {}
        self._lock = threading.Lock()

    def update(self, name, ip, port, status, now=None):
        now = time.monotonic() if now is None else now
        key = (ip, port)
        with self._lock:
            peer = self._peers.get(key)
            if peer is None:
                peer = Peer(name, ip, port, status, now)
                self._peers[key] = peer
                return "new", replace(peer)
            event = None
            if peer.name != name:
                event = "renamed"
            elif peer.status != status:
                event = "status"
            peer.name, peer.status, peer.last_seen = name, status, now
            return event, replace(peer)

    def remove(self, ip, port):
        with self._lock:
            return self._peers.pop((ip, port), None)

    def expire(self, timeout, now=None):
        now = time.monotonic() if now is None else now
        with self._lock:
            dead = [k for k, p in self._peers.items() if now - p.last_seen > timeout]
            return [self._peers.pop(k) for k in dead]

    def list(self):
        with self._lock:
            peers = [replace(p) for p in self._peers.values()]
        return sorted(peers, key=lambda p: (p.name.lower(), p.ip, p.port))

    def find(self, token):
        token = token.strip()
        peers = self.list()
        if token.isdigit():
            idx = int(token)
            if 1 <= idx <= len(peers):
                return peers[idx - 1]
        for p in peers:
            if p.name == token:
                return p
        for p in peers:
            if p.name.lower() == token.lower():
                return p
        return None

    def __len__(self):
        with self._lock:
            return len(self._peers)
