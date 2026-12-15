"""Test TCP message: 2 peer thật trên localhost (MSG 2 chiều, unread, BYE)."""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lanchat"))

from chat import ChatManager, parse_sender  # noqa: E402
from file_transfer import FileTransferManager  # noqa: E402


class FakeUI:
    def __init__(self):
        self.lines = []

    def print_line(self, text):
        self.lines.append(text)


def wait_for(cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def make_peer(name, port):
    ui = FakeUI()
    chat = ChatManager(name, port, ui)
    files = FileTransferManager(name, port, ui, chat=chat)
    files.start()
    return ui, chat, files


class ChatTcpTest(unittest.TestCase):
    def setUp(self):
        self._cwd = os.getcwd()
        os.chdir(tempfile.mkdtemp())  # FileTransferManager tạo thư mục downloads/
        self.ua, self.a, self.fa = make_peer("An", 50601)
        self.ub, self.b, self.fb = make_peer("Bình", 50602)

    def tearDown(self):
        for chat, files in ((self.a, self.fa), (self.b, self.fb)):
            chat.close_all()
            files.stop()
        os.chdir(self._cwd)

    def test_chat_both_ways_unread_and_bye(self):
        self.assertTrue(self.a.open_chat(("127.0.0.1", 50602), "Bình"))
        self.assertTrue(self.a.send_text("xin chào | có dấu\nhai dòng"))
        # B chưa mở chat với A -> tin vào hàng chờ unread
        self.assertTrue(wait_for(lambda: self.b.unread_count(("127.0.0.1", 50601)) == 1))
        self.assertTrue(self.b.open_chat(("127.0.0.1", 50601), "An"))
        self.assertIn("[An] xin chào | có dấu\nhai dòng", self.ub.lines)

        self.assertTrue(self.b.send_text("chào An"))
        self.assertTrue(wait_for(lambda: "[Bình] chào An" in self.ua.lines))

        self.b.leave()
        self.assertTrue(wait_for(lambda: any("Bình left the chat" in l for l in self.ua.lines)))
        self.assertIsNone(self.a.current_peer())

    def test_too_long_not_sent(self):
        self.a.open_chat(("127.0.0.1", 50602), "Bình")
        self.assertFalse(self.a.send_text("x" * (64 * 1024 + 1)))

    def test_parse_sender_rejects_bad(self):
        self.assertEqual(parse_sender(["An", "5000"]), ("An", 5000))
        for bad in (["An"], ["An", "abc"], ["An", "0"], ["An", "70000"]):
            with self.assertRaises(ValueError):
                parse_sender(bad)


if __name__ == "__main__":
    unittest.main()
