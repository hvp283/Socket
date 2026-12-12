import argparse
import os
import sys

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sample_files")


def make(name, size):
    path = os.path.join(HERE, name)
    if os.path.exists(path) and os.path.getsize(path) == size:
        print(f"    exists  {name}")
        return
    with open(path, "wb") as f:
        left = size
        while left > 0:
            n = min(left, 1 << 20)
            f.write(os.urandom(n))
            left -= n
    print(f"    created {name} ({size} bytes)")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--big", action="store_true", help="also create 100MB.bin")
    p.add_argument("--huge", action="store_true", help="also create 1GB.bin")
    a = p.parse_args()
    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass
    os.makedirs(HERE, exist_ok=True)
    print(f"[*] {HERE}")
    make("1KB.bin", 1024)
    make("10MB.bin", 10 * 1024 * 1024)
    make("empty.txt", 0)
    make("Báo cáo cuối kỳ.txt", 2048)
    if a.big or a.huge:
        make("100MB.bin", 100 * 1024 * 1024)
    if a.huge:
        make("1GB.bin", 1024 * 1024 * 1024)


if __name__ == "__main__":
    main()
