import sys

from lanchat.app import App, StartupError, build_parser, parse_args
from lanchat.console import ConsoleUI


def main(argv=None):
    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass
    args = parse_args(build_parser(), argv)
    app = App(args, ConsoleUI())
    try:
        app.start()
    except StartupError as e:
        print(f"[!] {e}")
        return 1
    try:
        app.ui.run(app.commands.handle)
    except KeyboardInterrupt:
        pass
    finally:
        app.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
