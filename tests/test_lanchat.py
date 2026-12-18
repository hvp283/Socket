"""Unit + localhost network tests. Run: python -m unittest discover -s tests -v"""
import argparse
import hashlib
import itertools
import os
import socket
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lanchat import chat as chat_module  # noqa: E402
from lanchat.app import App  # noqa: E402
from lanchat.chat import parse_sender, read_msg_payload  # noqa: E402
from lanchat.config import MAX_HEADER  # noqa: E402
from lanchat.discovery import is_local_ip  # noqa: E402
from lanchat.file_transfer import FileTransferManager, fit_filename  # noqa: E402
from lanchat.protocol import (  # noqa: E402
    build_header,
    encode_file_header,
    encode_msg_frame,
    make_hello_packet,
    parse_udp_packet,
    recv_header,
)
from lanchat.tcp_server import TcpServer  # noqa: E402

BCAST = "127.255.255.255"
_ports = itertools.count(46100 + (os.getpid() % 50) * 20)


class FakeUI:
    def __init__(self):
        self.lines = []

    def print_line(self, text):
        self.lines.append(text)

    def has(self, fragment):
        return any(fragment in line for line in list(self.lines))

    def setup(self):
        pass

    def restore(self):
        pass


def wait_for(cond, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class ProtocolTests(unittest.TestCase):
    def test_sticky_and_split_frames(self):
        a, b = socket.socketpair()
        with a, b:
            b.settimeout(5)
            msgs = [f"tin số {i} 👋\n|" for i in range(100)]
            a.sendall(b"".join(encode_msg_frame(m, "A", 1) for m in msgs))
            got = []
            for _ in msgs:
                _, length, _ = recv_header(b)
                got.append(read_msg_payload(b, length))
            self.assertEqual(got, msgs)

            data = encode_msg_frame("từng byte", "A", 1)
            threading.Thread(target=lambda: [a.sendall(data[i:i + 1]) for i in range(len(data))]).start()
            _, length, _ = recv_header(b)
            self.assertEqual(read_msg_payload(b, length), "từng byte")

    def test_bad_input_rejected(self):
        for bad in (b"XYZ|1\n", b"MSG|abc\n", "MSG|²\n".encode(), b"MSG|1|" + b"x" * 600):
            a, b = socket.socketpair()
            with a, b:
                a.sendall(bad)
                with self.assertRaises(ValueError, msg=bad):
                    recv_header(b)
        self.assertIsNone(parse_udp_packet(b"HELLO|x|5001|busy"))
        self.assertIsNone(parse_udp_packet("HELLO|x|²|online".encode()))
        self.assertEqual(parse_udp_packet(make_hello_packet("Phong", 5001, "away"))["status"], "away")
        self.assertEqual(parse_sender(["An", "5000"]), ("An", 5000))
        for bad in (["An"], ["An", "abc"], ["An", "0"], ["An", "70000"]):
            with self.assertRaises(ValueError):
                parse_sender(bad)

    def test_filenames(self):
        self.assertEqual(FileTransferManager._sanitize_filename("..\\..\\Windows\\evil.exe"), "evil.exe")
        name = fit_filename("ệ" * 300 + ".txt", 10 ** 9, "Phúc")
        self.assertTrue(name.endswith(".txt"))
        self.assertLessEqual(len(encode_file_header(name, 10 ** 9, "Phúc")), MAX_HEADER)

    def test_local_ip(self):
        self.assertTrue(is_local_ip("127.0.0.1"))
        self.assertFalse(is_local_ip("192.0.2.1"))  # TEST-NET, never assigned to a host


class Node:
    def __init__(self, name, tmp, udp_port, bcast=BCAST):
        self.ui = FakeUI()
        self.port = next(_ports)
        args = argparse.Namespace(
            name=name, tcp_port=self.port, udp_port=udp_port, bcast=bcast,
            downloads=os.path.join(tmp, name),
        )
        self.app = App(args, self.ui)
        self.app.server.start()
        self.app.discovery.start()
        self.key = ("127.0.0.1", self.port)
        self.downloads = args.downloads

    def cmd(self, line):
        return self.app.commands.handle(line)


class DefaultBroadcastTest(unittest.TestCase):
    def test_every_card_and_one_entry_per_local_peer(self):
        """No --bcast: HELLO goes out of every card; another instance here is listed once."""
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        udp = next(_ports)
        a = Node("Phong", tmp.name, udp, bcast="255.255.255.255")
        b = Node("Phúc", tmp.name, udp, bcast="255.255.255.255")
        self.addCleanup(a.app.shutdown)
        self.addCleanup(b.app.shutdown)
        self.assertTrue(wait_for(lambda: b.key in a.app.peers and a.key in b.app.peers))
        time.sleep(3.5)  # one more round, so every card's copy has arrived
        self.assertEqual(list(a.app.peers), [b.key])
        a.cmd("/chat Phúc")
        a.cmd("qua mọi card")
        self.assertTrue(wait_for(lambda: b.ui.has("New message from Phong")))
        b.cmd("/chat Phong")
        self.assertTrue(b.ui.has("[Phong] qua mọi card"))


class NetworkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.udp = next(_ports)
        self.a = Node("Phong", self.tmp, self.udp)
        self.b = Node("Phúc", self.tmp, self.udp)
        self.addCleanup(self.a.app.shutdown)
        self.addCleanup(self.b.app.shutdown)

    def discovered(self):
        return wait_for(lambda: self.b.key in self.a.app.peers and self.a.key in self.b.app.peers)

    def test_chat_unread_reply_and_leave(self):
        a, b = self.a, self.b
        self.assertTrue(self.discovered())
        a.cmd("/chat Phúc")
        a.cmd("Xin chào 1")
        a.cmd("Xin chào 2")
        self.assertTrue(wait_for(lambda: b.ui.has("New message from Phong (2 unread)")))
        b.cmd("/chat Phong")
        self.assertTrue(b.ui.has("Switched to Phong — 2 unread:"))
        b.cmd("Chào Phong")
        self.assertTrue(wait_for(lambda: a.ui.has("[Phúc] Chào Phong")))
        a.cmd("/leave")
        self.assertTrue(wait_for(lambda: b.ui.has("Phong left the chat")))

    def test_simultaneous_first_message_keeps_chat(self):
        a, b = self.a, self.b
        self.assertTrue(self.discovered())
        for i in range(10):
            for n in (a, b):
                if n.app.chat.current_peer():
                    n.cmd("/leave")
            time.sleep(0.1)
            a.cmd("/chat Phúc")
            b.cmd("/chat Phong")
            barrier = threading.Barrier(2)
            ts = [threading.Thread(target=lambda n=n: (barrier.wait(), n.app.chat.send_text(f"hi {i}")))
                  for n in (a, b)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            self.assertTrue(a.app.chat.send_text(f"after {i}"))
            self.assertTrue(wait_for(lambda: b.ui.has(f"[Phong] after {i}")), f"round {i}")
            self.assertTrue(b.app.chat.send_text(f"back {i}"))
            self.assertTrue(wait_for(lambda: a.ui.has(f"[Phúc] back {i}")), f"round {i}")
        a.cmd("/leave")
        self.assertTrue(wait_for(lambda: b.ui.has("Phong left the chat")))
        self.assertTrue(wait_for(lambda: not a.app.chat.connections and not b.app.chat.connections))

    def test_chat_with_peer_missing_from_udp_list(self):
        a, b = self.a, self.b
        self.assertTrue(self.discovered())
        b.app.discovery.running = False  # B stops hearing HELLOs, like a blocked broadcast
        time.sleep(1.2)
        b.app.peers.clear()
        a.cmd("/chat Phúc")
        a.cmd("alo")
        self.assertTrue(wait_for(lambda: b.ui.has("New message from Phong")))
        b.cmd("/chat Phong")
        self.assertTrue(b.ui.has("[Phong] alo"))
        b.cmd("nghe rõ")
        self.assertTrue(wait_for(lambda: a.ui.has("[Phúc] nghe rõ")))

    def test_udp_timeout_keeps_open_chat(self):
        a, b = self.a, self.b
        self.assertTrue(self.discovered())
        a.cmd("/chat Phúc")
        a.cmd("hi")
        self.assertTrue(wait_for(lambda: b.app.chat.connections))
        with a.app.state_lock:
            a.app.peers[b.key]["last_seen"] -= 100
        a.app.discovery._cleanup_offline_peers()
        self.assertTrue(a.ui.has("Phúc is offline (timeout)"))
        self.assertTrue(a.app.chat.send_text("still here"))
        self.assertTrue(wait_for(lambda: b.ui.has("New message from Phong (2 unread)")))

    def test_bad_udp_packets_do_not_kill_discovery(self):
        self.assertTrue(self.discovered())
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        u.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        with u:
            u.sendto(b"x" * 1500, (BCAST, self.udp))
            u.sendto("HELLO|x|²|online".encode(), (BCAST, self.udp))
        time.sleep(0.5)
        with self.a.app.state_lock:
            self.a.app.peers.clear()
        self.assertTrue(wait_for(lambda: self.b.key in self.a.app.peers))

    def test_second_instance_cannot_take_port(self):
        with self.assertRaises(OSError):
            TcpServer(self.a.port, None, None, FakeUI()).start()

    def test_file_transfer_ack_and_duplicate_name(self):
        src = os.path.join(self.tmp, "Báo cáo.bin")
        with open(src, "wb") as f:
            f.write(os.urandom(3 * 1024 * 1024 + 123))
        for saved in ("Báo cáo.bin", "Báo cáo(1).bin"):
            self.a.app.files.send_file(self.b.key, "Phúc", src)
            self.assertTrue(wait_for(lambda: self.b.ui.has(f"Received {saved}"), 30))
            self.assertTrue(wait_for(lambda: self.a.ui.lines.count("[*] Sent Báo cáo.bin to Phúc — Done.")
                                     == (1 if saved == "Báo cáo.bin" else 2)))
            self.assertEqual(sha256(src), sha256(os.path.join(self.b.downloads, saved)))

    def test_long_unicode_filename_is_shortened(self):
        src = os.path.join(self.tmp, "ệ" * 180 + ".txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write("x")
        self.a.app.files.send_file(self.b.key, "Phúc", src)
        self.assertTrue(wait_for(lambda: self.a.ui.has("— Done.")))
        self.assertTrue(any(n.endswith(".txt") for n in os.listdir(self.b.downloads)))

    def test_interrupted_and_cancelled_files_are_deleted(self):
        s = socket.create_connection(self.b.key)
        s.sendall(build_header("FILE", 1000, "Phong", "half.bin") + b"x" * 500)
        path = os.path.join(self.b.downloads, "half.bin")
        self.assertTrue(wait_for(lambda: os.path.exists(path)))
        s.close()
        self.assertTrue(wait_for(lambda: self.b.ui.has("partial file deleted")))
        self.assertFalse(os.path.exists(path))

        s = socket.create_connection(self.b.key)
        s.sendall(build_header("FILE", 10 ** 7, "Phong", "quit.bin") + b"x" * 500)
        path = os.path.join(self.b.downloads, "quit.bin")
        self.assertTrue(wait_for(lambda: os.path.exists(path)))
        self.b.app.files.stop()  # what /quit does
        self.assertFalse(os.path.exists(path))
        s.close()

    def test_stalled_peer_does_not_freeze_sending(self):
        old = chat_module.SEND_TIMEOUT
        chat_module.SEND_TIMEOUT = 1.0
        self.addCleanup(setattr, chat_module, "SEND_TIMEOUT", old)
        lst = socket.socket()
        lst.bind(("127.0.0.1", 0))
        lst.listen()
        self.addCleanup(lst.close)
        chat = self.a.app.chat
        self.assertTrue(chat.open_chat((("127.0.0.1", lst.getsockname()[1]), {"name": "Treo"})))
        conn, _ = lst.accept()  # never reads
        self.addCleanup(conn.close)
        start = time.monotonic()
        while chat.send_text("x" * 60000):
            self.assertLess(time.monotonic() - start, 60)
        self.assertTrue(self.a.ui.has("Failed to send to Treo"))

    def test_chat_command_by_number_and_numeric_name(self):
        self.assertTrue(self.discovered())
        self.a.cmd("/list")
        self.a.cmd("/chat 1")
        self.assertEqual(self.a.app.chat.current_peer(), self.b.key)
        self.a.cmd("/leave")
        self.a.cmd("/chat 99")
        self.assertEqual(sum("No peer named or numbered" in x for x in self.a.ui.lines), 1)
        self.a.cmd("/chat ²")
        self.assertFalse(self.a.ui.has("Internal error"))


if __name__ == "__main__":
    unittest.main()
