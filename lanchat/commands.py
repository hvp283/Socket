from .config import STATUSES

HELP_TEXT = """\
Commands:
  /list                    show online peers
  /chat <name|number>      open a chat with a peer (number from /list)
  <any text>               send a message to the current chat (// to start with '/')
  /send <file>             send a file to the current chat (runs in background)
  /leave                   close the current chat
  /status <online|away>    change your status
  /help                    show this help
  /quit                    leave the program"""


class CommandHandler:
    def __init__(self, app):
        self.app = app
        self.ui = app.ui
        self._commands = {
            "/list": self.cmd_list,
            "/chat": self.cmd_chat,
            "/send": self.cmd_send,
            "/leave": self.cmd_leave,
            "/status": self.cmd_status,
            "/help": self.cmd_help,
            "/quit": self.cmd_quit,
            "/exit": self.cmd_quit,
        }

    def handle(self, line):
        try:
            return self._handle(line)
        except Exception as e:
            self.ui.print_line(f"[!] Internal error: {e!r}")
            return True

    def _handle(self, line: str):
        text = line.rstrip("\r\n")
        stripped = text.strip()
        if not stripped:
            return True
        if not stripped.startswith("/"):
            self.app.chat.send_text(text)
            return True
        if stripped.startswith("//"):
            self.app.chat.send_text(stripped[1:])
            return True

        cmd, _, arg = stripped.partition(" ")
        func = self._commands.get(cmd.lower())
        if func is None:
            self.ui.print_line(f"[!] Unknown command {cmd} — type /help")
            return True
        result = func(arg.strip())
        return result is not False

    def cmd_help(self, _arg):
        for line in HELP_TEXT.splitlines():
            self.ui.print_line(line)

    def cmd_list(self, _arg):
        with self.app.state_lock:
            peers = sorted(
                self.app.peers.items(),
                key=lambda item: (item[1]["name"].lower(), item[0][0], item[0][1]),
            )
        if not peers:
            self.ui.print_line("[*] No peers online yet (waiting for UDP broadcasts ...)")
            return
        self.ui.print_line(f"[*] Online peers ({len(peers)}):")

        for i, (peer_addr, peer_info) in enumerate(peers, 1):
            notes = []
            if self.app.chat.is_current(peer_addr, peer_info["name"]):
                notes.append("chatting")

            unread = self.app.chat.unread_count(peer_addr, peer_info["name"])
            if unread:
                notes.append(f"{unread} unread")

            note = f"  [{', '.join(notes)}]" if notes else ""
            addr = f"({peer_info['ip']}:{peer_info['port']})"
            self.ui.print_line(f"  {i}. {peer_info['name']} | {addr} | {peer_info['status']}{note}")

    def cmd_chat(self, arg):
        if not arg:
            self.ui.print_line("[!] Usage: /chat <name|number>   (see /list)")
            return

        if arg.isdigit():
            peer = self.app.chat.find_peer_by_number(arg)
        else:
            peer = self.app.chat.find_peer_by_name(arg)

        if peer is not None:
            self.app.chat.open_chat(peer)
            return
        self.ui.print_line(f"[!] No peer named or numbered '{arg}' — type /list")

    def cmd_send(self, arg):
        if not arg:
            self.ui.print_line("[!] Usage: /send <file>")
            return
        peer_key = self.app.chat.current_peer()
        if peer_key is None:
            self.ui.print_line("[!] No chat selected — use /chat <name> first")
            return
        with self.app.state_lock:
            info = self.app.peers.get(peer_key)
        if info is None:
            self.ui.print_line("[!] Current chat partner is offline.")
            return
        self.app.files.send_file(peer_key, info["name"], arg)

    def cmd_leave(self, _arg):
        self.app.chat.leave()

    def cmd_status(self, arg):
        arg = arg.lower()
        if arg not in STATUSES:
            self.ui.print_line(f"[!] Usage: /status <{'|'.join(STATUSES)}>   (now: {self.app.status})")
            return
        self.app.status = arg
        self.app.discovery.set_status(arg)
        self.ui.print_line(f"[*] Status changed to '{arg}'.")

    def cmd_quit(self, _arg):
        return False