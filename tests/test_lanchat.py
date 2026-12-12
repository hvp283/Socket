import hashlib
import os
import socket
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lanchat.chat import ChatManager
from lanchat.file_transfer import FileTransfer, sanitize_filename
from lanchat.peers import PeerTable
from lanchat.protocol import (
    FrameReader,
    ProtocolError,
    build_header,
    build_hello,
    encode_frame,
    parse_udp,
)
from lanchat.tcp_server import TcpServer


class FakeUI:
    def __init__(self):
        self.lines = []

    def show_message(self, line):
        self.lines.append(line)

    def has(self, fragment):
        return any(fragment in line for line in list(self.lines))


def wait_for(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class Node:
    def __init__(self, name, downloads):
        self.ui = FakeUI()
        self.chat = ChatManager(name, 0, self.ui)
        self.files = FileTransfer(name, downloads, self.ui)
        self.server = TcpServer(0, self.chat, self.files, self.ui, host="127.0.0.1")
        port = self.server.start()
        self.chat.my_port = port
        self.key = ("127.0.0.1", port)
        self.downloads = downloads

    def stop(self):
        self.chat.close_all()
        self.files.stop()
        self.server.stop()


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


class ProtocolTests(unittest.TestCase):
    def test_sticky_and_split_frames(self):
        a, b = socket.socketpair()
        with a, b:
            b.settimeout(5)
            reader = FrameReader(b)
            msgs = [f"tin số {i} 👋\n|" for i in range(100)]
            a.sendall(b"".join(encode_frame("MSG", m, "A", 1) for m in msgs))
            self.assertEqual([reader.read_frame().payload.decode() for _ in msgs], msgs)

            data = encode_frame("MSG", "từng byte", "A", 1)
            threading.Thread(
                target=lambda: [a.sendall(data[i:i + 1]) for i in range(len(data))]
            ).start()
            self.assertEqual(reader.read_frame().payload.decode(), "từng byte")

    def test_bad_input_rejected(self):
        for bad in (b"XYZ|1\n", b"MSG|abc\n", b"MSG|" + b"9" * 21 + b"\n", b"MSG|1|" + b"x" * 600):
            a, b = socket.socketpair()
            with a, b:
                a.sendall(bad)
                with self.assertRaises(ProtocolError, msg=bad):
                    FrameReader(b).read_frame()
        self.assertIsNone(parse_udp(b"HELLO|x|5001|busy"))
        self.assertEqual(parse_udp(build_hello("Phong", 5001, "away"))["status"], "away")
        self.assertEqual(sanitize_filename("..\\..\\Windows\\evil.exe"), "evil.exe")

    def test_peer_expires_after_timeout(self):
        t = PeerTable()
        t.update("Phúc", "127.0.0.1", 5002, "online", now=0)
        t.update("Huy", "127.0.0.1", 5003, "online", now=5)
        self.assertEqual([p.name for p in t.expire(10, now=12)], ["Phúc"])
        self.assertEqual(t.find("1").name, "Huy")


class NetworkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.a = Node("Phong", os.path.join(self.tmp, "a"))
        self.b = Node("Phúc", os.path.join(self.tmp, "b"))
        self.addCleanup(self.a.stop)
        self.addCleanup(self.b.stop)

    def test_chat_unread_reply_and_leave(self):
        a, b = self.a, self.b
        self.assertTrue(a.chat.open_chat(b.key, "Phúc"))
        a.chat.send_text("Xin chào 1")
        a.chat.send_text("Xin chào 2")
        self.assertTrue(wait_for(lambda: b.ui.has("New message from Phong (2 unread)")))

        b.chat.open_chat(a.key, "Phong")
        self.assertTrue(b.ui.has("Switched to Phong — 2 unread:"))
        b.chat.send_text("Chào Phong")
        self.assertTrue(wait_for(lambda: a.ui.has("[Phúc] Chào Phong")))

        a.chat.leave()
        self.assertTrue(wait_for(lambda: b.ui.has("Phong left the chat")))

    def test_disconnect_is_reported(self):
        a, b = self.a, self.b
        a.chat.open_chat(b.key, "Phúc")
        a.chat.send_text("hi")
        self.assertTrue(wait_for(lambda: len(b.chat.connections) == 1))
        next(iter(b.chat.connections.values())).sock.close()
        self.assertTrue(wait_for(lambda: a.ui.has("Connection to Phúc lost")))
        self.assertIsNone(a.chat.current_peer())

    def test_file_transfer_and_duplicate_name(self):
        src = os.path.join(self.tmp, "Báo cáo.bin")
        with open(src, "wb") as f:
            f.write(os.urandom(3 * 1024 * 1024 + 123))
        for saved in ("Báo cáo.bin", "Báo cáo(1).bin"):
            self.a.files.send_file(src, self.b.key, "Phúc").join(30)
            self.assertTrue(wait_for(lambda: self.b.ui.has(f"Received {saved}")))
            self.assertEqual(sha256(src), sha256(os.path.join(self.b.downloads, saved)))

    def test_interrupted_file_is_deleted(self):
        s = socket.create_connection(self.b.key)
        s.sendall(build_header("FILE", 1000, "half.bin", "Phong") + b"x" * 500)
        path = os.path.join(self.b.downloads, "half.bin")
        self.assertTrue(wait_for(lambda: os.path.exists(path)))
        s.close()
        self.assertTrue(wait_for(lambda: self.b.ui.has("partial file deleted")))
        self.assertFalse(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
