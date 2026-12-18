import argparse
import threading

from .chat import ChatManager
from .commands import CommandHandler
from .config import *
from .discovery import Discovery
from .file_transfer import FileTransferManager
from .tcp_server import TcpServer
from .ui import ConsoleUI


def validate_name(name):
    if not name or any(c in name for c in "|\r\n"):
        return "name must be non-empty and must not contain '|' or newlines"
    if len(name.encode("utf-8")) > 64:
        return "name is too long (max 64 bytes)"
    return None


def build_parser():
    parser = argparse.ArgumentParser(
        description="LAN chat & file sharing over raw sockets"
    )
    parser.add_argument(
        "--name", required=True, help="display name (must not contain '|')"
    )
    parser.add_argument(
        "--tcp_port",
        "--port",
        dest="tcp_port",
        type=int,
        default=DEFAULT_TCP_PORT,
        help=f"TCP port to listen on (default {DEFAULT_TCP_PORT})",
    )
    parser.add_argument(
        "--udp_port",
        "--udp-port",
        dest="udp_port",
        type=int,
        default=DEFAULT_UDP_PORT,
        help=f"UDP discovery port, same for every peer (default {DEFAULT_UDP_PORT})",
    )
    parser.add_argument(
        "--bcast",
        default=DEFAULT_BCAST,
        help="broadcast address (127.255.255.255 to test on one machine)",
    )
    parser.add_argument(
        "--downloads",
        default=DEFAULT_DOWNLOADS,
        help=f"folder for received files (default '{DEFAULT_DOWNLOADS}')",
    )
    return parser


def parse_args(parser):
    args = parser.parse_args()
    args.name = args.name.strip()
    err = validate_name(args.name)
    if err:
        parser.error(f"[!] {err}")

    if not 1 <= args.tcp_port <= 65535:
        parser.error("[!] tcp_port must be between 1 and 65535")
    if not 1 <= args.udp_port <= 65535:
        parser.error("[!] udp_port must be between 1 and 65535")

    return args


class App:
    def __init__(self, args, ui: ConsoleUI):
        self.args = args
        self.status = "online"
        self.ui = ui

        self.state_lock = threading.Lock()
        self.peers = {}
        self.connections = {}

        self.chat = ChatManager(
            args.name,
            args.tcp_port,
            ui,
            self.peers,
            self.connections,
            state_lock=self.state_lock,
        )
        self.discovery = Discovery(
            args.name,
            args.tcp_port,
            args.udp_port,
            args.bcast,
            self.status,
            self.peers,
            self.connections,
            ui=self.ui,
            state_lock=self.state_lock,
            on_peer_offline=self.chat.on_peer_offline,
        )
        self.files = FileTransferManager(
            args.name,
            args.tcp_port,
            ui,
            download_dir=args.downloads,
        )
        self.server = TcpServer(args.tcp_port, self.chat, self.files, ui)
        self.commands = CommandHandler(self)

        self._shut_down = False
        self._cleaned_up = False
        self._ui_started = False

    def start(self):
        try:
            self.server.start()
        except OSError as e:
            raise RuntimeError(
                f"Cannot listen on TCP port {self.args.tcp_port}: {e}\n"
                f"    The port is probably used by another instance - choose another with --port"
            ) from e

        try:
            self.discovery.start()
        except OSError as e:
            self.server.stop()
            raise RuntimeError(f"Cannot open UDP port {self.args.udp_port}: {e}") from e

        print(f"[*] LAN Chat — you are {self.args.name}")
        print(f"[*] Listening on TCP port {self.args.tcp_port}")
        print(f"[*] Broadcasting presence on UDP port {self.args.udp_port} (to {self.args.bcast})")
        print("[*] Type /help for commands")
        self.ui.setup()
        self._ui_started = True

        while not self._shut_down:
            line = self.ui.read_line()
            if not line.strip():
                continue
            if not self.commands.handle(line):
                self._shut_down = True

    def shutdown(self):
        if self._cleaned_up:
            return
        self._cleaned_up = True
        self._shut_down = True

        if self._ui_started:
            self.ui.print_line("[*] Shutting down...")
        self.chat.close_all()
        self.files.stop()
        self.discovery.stop()
        self.server.stop()
        if self._ui_started:
            self.ui.restore()
            self._ui_started = False
        print("[*] Bye!")