from lanchat.app import App, build_parser, parse_args
from lanchat.ui import ConsoleUI


def main():
    parser = build_parser()
    args = parse_args(parser)
    ui = ConsoleUI()
    try:
        app = App(args, ui)
    except OSError as e:
        print(f"[!] Cannot start: {e}")  # e.g. downloads folder cannot be created
        return

    try:
        app.start()
    except Exception as e:
        print(f"[!] {e}")
    finally:
        app.shutdown()


if __name__ == "__main__":
    main()