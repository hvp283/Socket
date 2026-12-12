import argparse

from .chat import ChatManager
from .commands import CommandHandler
from .config import DEFAULT_BCAST, DEFAULT_DOWNLOADS, DEFAULT_TCP_PORT, DEFAULT_UDP_PORT
from .discovery import Discovery
from .file_transfer import FileTransfer
from .peers import PeerTable
from .tcp_server import TcpServer


class StartupError(Exception):
    pass


def validate_name(name):
    if not name or any(c in name for c in "|\r\n"):
        return "name must be non-empty and must not contain '|' or newlines"
    if len(name.encode("utf-8")) > 64:
        return "name is too long (max 64 bytes)"
    return None


def build_parser():
    p = argparse.ArgumentParser(description="LAN chat & file sharing over raw sockets")
    p.add_argument("--name", required=True, help="display name (must not contain '|')")
    p.add_argument("--port", type=int, default=DEFAULT_TCP_PORT,
                   help=f"TCP port to listen on (default {DEFAULT_TCP_PORT})")
    p.add_argument("--udp-port", type=int, default=DEFAULT_UDP_PORT,
                   help=f"UDP discovery port, same for every peer (default {DEFAULT_UDP_PORT})")
    p.add_argument("--bcast", default=DEFAULT_BCAST,
                   help="broadcast address (127.255.255.255 to test on one machine)")
    p.add_argument("--downloads", default=DEFAULT_DOWNLOADS,
                   help=f"folder for received files (default '{DEFAULT_DOWNLOADS}')")
    return p


def parse_args(parser, argv=None):
    args = parser.parse_args(argv)
    args.name = args.name.strip()
    err = validate_name(args.name)
    if err:
        parser.error(f"--{err}")
    for opt in ("port", "udp_port"):
        if not 1 <= getattr(args, opt) <= 65535:
            parser.error(f"--{opt.replace('_', '-')} must be between 1 and 65535")
    return args


class App:
    def __init__(self, args, ui):
        self.args = args
        self.status = "online"
        self.ui = ui
        self.peers = PeerTable()
        self.chat = ChatManager(args.name, args.port, ui)
        self.files = FileTransfer(args.name, args.downloads, ui)
        self.server = TcpServer(args.port, self.chat, self.files, ui)
        self.discovery = Discovery(
            args.name, args.port, args.udp_port, args.bcast,
            self.peers, ui, lambda: self.status,
        )
        self.commands = CommandHandler(self)
        self._shut_down = False

    def start(self):
        a = self.args
        try:
            self.server.start()
        except OSError as e:
            raise StartupError(
                f"Cannot listen on TCP port {a.port}: {e}\n"
                f"    The port is probably used by another instance — choose another with --port"
            ) from e
        self.ui.show_message(f"[*] LAN Chat — you are {a.name}")
        self.ui.show_message(f"[*] Listening on TCP port {a.port}")
        try:
            self.discovery.start()
        except OSError as e:
            self.server.stop()
            raise StartupError(f"Cannot open UDP port {a.udp_port}: {e}") from e
        self.ui.show_message(f"[*] Broadcasting presence on UDP port {a.udp_port} (to {a.bcast})")
        self.ui.show_message("[*] Type /help for commands")

    def shutdown(self):
        if self._shut_down:
            return
        self._shut_down = True
        self.ui.show_message("[*] Shutting down ...")
        self.chat.close_all()
        self.files.stop()
        self.discovery.stop()
        self.server.stop()
        self.ui.show_message("[*] Bye!")
