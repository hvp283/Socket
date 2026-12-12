import os
import shutil
import sys
import threading
import unicodedata

PROMPT = "> "

if os.name == "nt":
    import msvcrt

    def _get_key():
        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            msvcrt.getwch()
            return None
        if "\ud800" <= ch <= "\udbff":
            low = msvcrt.getwch()
            try:
                ch = (ch + low).encode("utf-16-le", "surrogatepass").decode("utf-16-le")
            except UnicodeError:
                return None
        return ch

    def _setup_terminal():
        os.system("")
        return None

    def _restore_terminal(_):
        pass

else:
    import select
    import termios
    import tty

    def _get_key():
        ch = sys.stdin.read(1)
        if ch == "":
            return "\x04"
        if ch == "\x1b":
            while select.select([sys.stdin], [], [], 0.01)[0]:
                sys.stdin.read(1)
            return "\x1b"
        return ch

    def _setup_terminal():
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        tty.setcbreak(fd)
        return old

    def _restore_terminal(old):
        termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, old)


def display_width(text):
    width = 0
    for c in text:
        if unicodedata.combining(c):
            continue
        width += 2 if unicodedata.east_asian_width(c) in ("W", "F") else 1
    return width


class ConsoleUI:
    def __init__(self, interactive=None):
        if interactive is None:
            interactive = sys.stdin.isatty() and sys.stdout.isatty()
        self.interactive = interactive
        self.buffer = ""
        self.screen_lock = threading.RLock()
        self._prompt_visible = False
        self.out = sys.stdout

    def _erase_input(self, text=None):
        text = self.buffer if text is None else text
        cols = max(shutil.get_terminal_size((80, 24)).columns, 1)
        total = len(PROMPT) + display_width(text)
        rows_up = (total - 1) // cols if total > 0 else 0
        self.out.write("\r")
        if rows_up:
            self.out.write(f"\033[{rows_up}A")
        self.out.write("\033[J")

    def _write(self, text):
        try:
            self.out.write(text)
        except UnicodeEncodeError:
            enc = getattr(self.out, "encoding", None) or "ascii"
            self.out.write(text.encode(enc, errors="replace").decode(enc))

    def show_message(self, line):
        with self.screen_lock:
            if self.interactive and self._prompt_visible:
                self._erase_input()
                self._write(line + "\n")
                self._write(PROMPT + self.buffer)
            else:
                self._write(line + "\n")
            self.out.flush()

    def run(self, on_line):
        if not self.interactive:
            return self._run_lines(on_line)

        old = _setup_terminal()
        try:
            with self.screen_lock:
                self._write(PROMPT)
                self._prompt_visible = True
                self.out.flush()
            while True:
                ch = _get_key()
                if ch is None:
                    continue

                if ch in ("\r", "\n"):
                    with self.screen_lock:
                        text, self.buffer = self.buffer, ""
                        if not text.strip():
                            self._erase_input(text)
                            self._write(PROMPT)
                            self.out.flush()
                            continue
                        stripped = text.lstrip()
                        if stripped.startswith("/") and not stripped.startswith("//"):
                            self._write("\n")
                        else:
                            self._erase_input(text)
                        self._prompt_visible = False
                        self.out.flush()
                    if not on_line(text):
                        break
                    with self.screen_lock:
                        self._write(PROMPT + self.buffer)
                        self._prompt_visible = True
                        self.out.flush()

                elif ch in ("\x03", "\x04"):
                    with self.screen_lock:
                        self._write("\n")
                        self._prompt_visible = False
                        self.out.flush()
                    break

                elif ch in ("\b", "\x7f", "\x1b", "\x15"):
                    with self.screen_lock:
                        if self.buffer:
                            old_text = self.buffer
                            self.buffer = "" if ch != "\b" and ch != "\x7f" else self.buffer[:-1]
                            self._erase_input(old_text)
                            self._write(PROMPT + self.buffer)
                            self.out.flush()

                elif ch.isprintable():
                    with self.screen_lock:
                        self.buffer += ch
                        self._write(ch)
                        self.out.flush()
        finally:
            with self.screen_lock:
                self._prompt_visible = False
            _restore_terminal(old)

    def _run_lines(self, on_line):
        while True:
            try:
                line = input()
            except (EOFError, KeyboardInterrupt):
                break
            if not on_line(line):
                break
