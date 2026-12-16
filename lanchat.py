from lanchat.app import App, build_parser, parse_args
from lanchat.ui import ConsoleUI


def main():
    parser = build_parser()
    args = parse_args(parser)
    ui = ConsoleUI()
    app = App(args, ui)

    try:
        app.start()
    except Exception as e:
        print(f"[!] {e}")
    finally:
        app.shutdown()


if __name__ == "__main__":
    main()