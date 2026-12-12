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
            self.ui.show_message(f"[!] Internal error: {e!r}")
            return True

    def _handle(self, line):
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
            self.ui.show_message(f"[!] Unknown command {cmd} — type /help")
            return True
        result = func(arg.strip())
        return result is not False

    def cmd_help(self, _arg):
        for line in HELP_TEXT.splitlines():
            self.ui.show_message(line)

    def cmd_list(self, _arg):
        peers = self.app.peers.list()
        if not peers:
            self.ui.show_message("[*] No peers online yet (waiting for UDP broadcasts ...)")
            return
        self.ui.show_message(f"[*] Online peers ({len(peers)}):")
        width = max(len(p.name) for p in peers)
        for i, p in enumerate(peers, 1):
            notes = []
            if self.app.chat.is_current(p.key, p.name):
                notes.append("chatting")
            unread = self.app.chat.unread_count(p.key, p.name)
            if unread:
                notes.append(f"{unread} unread")
            note = f"  [{', '.join(notes)}]" if notes else ""
            addr = f"({p.ip}:{p.port})"
            self.ui.show_message(f"  {i}. {p.name:<{width}}  {addr:<23} {p.status}{note}")

    def cmd_chat(self, arg):
        if not arg:
            self.ui.show_message("[!] Usage: /chat <name|number>   (see /list)")
            return
        peer = self.app.peers.find(arg)
        if peer is not None:
            self.app.chat.open_chat(peer.key, peer.name)
            return
        found = self.app.chat.find_key_by_name(arg)
        if found is not None:
            key, name = found
            self.app.chat.open_chat(key, name)
            return
        self.ui.show_message(f"[!] No peer named or numbered '{arg}' — type /list")

    def cmd_send(self, arg):
        if not arg:
            self.ui.show_message("[!] Usage: /send <file>")
            return
        cur = self.app.chat.current_peer()
        if cur is None:
            self.ui.show_message("[!] No chat selected — use /chat <name> first")
            return
        key, name = cur
        self.app.files.send_file(arg, key, name)

    def cmd_leave(self, _arg):
        self.app.chat.leave()

    def cmd_status(self, arg):
        arg = arg.lower()
        if arg not in STATUSES:
            self.ui.show_message(f"[!] Usage: /status <{'|'.join(STATUSES)}>   (now: {self.app.status})")
            return
        self.app.status = arg
        self.app.discovery.announce_now()
        self.ui.show_message(f"[*] Status set to {arg}")

    def cmd_quit(self, _arg):
        return False
