import argparse
import os
import socket
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from lanchat.protocol import make_hello_packet as build_hello, parse_udp_packet as parse_udp


def make_socket(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except OSError:
            pass
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.bind(("", port))
    return s


def listen(sock, name, tcp_port):
    print(f"[{name}] listening on UDP {sock.getsockname()[1]} ...")
    sock.settimeout(1.0)
    while True:
        try:
            data, addr = sock.recvfrom(1024)
        except socket.timeout:
            continue
        except ConnectionResetError:
            continue
        msg = parse_udp(data)
        if msg is None:
            print(f"[{name}] ignored malformed packet {data[:60]!r} from {addr[0]}:{addr[1]}")
            continue
        if msg["name"] == name and msg["port"] == tcp_port:
            continue
        print(f"[{name}] {time.strftime('%H:%M:%S')} got {data.decode()!r} from {addr[0]}:{addr[1]}")


def send(sock, name, tcp_port, status, bcast, port, interval):
    packet = build_hello(name, tcp_port, status)
    print(f"[{name}] broadcasting {packet.decode()!r} to {bcast}:{port} every {interval:g}s")
    n = 0
    while True:
        try:
            sock.sendto(packet, (bcast, port))
            n += 1
            print(f"[{name}] sent #{n}")
        except OSError as e:
            print(f"[{name}] sendto failed: {e}")
        time.sleep(interval)


def main():
    p = argparse.ArgumentParser(description="UDP broadcast send/receive test")
    p.add_argument("role", choices=["listen", "send"])
    p.add_argument("--name", required=True)
    p.add_argument("--port", type=int, default=9999, help="UDP port (default 9999)")
    p.add_argument("--bcast", default="255.255.255.255")
    p.add_argument("--tcp-port", type=int, default=5001, help="TCP port announced in HELLO")
    p.add_argument("--status", default="online", choices=["online", "away"])
    p.add_argument("--interval", type=float, default=3.0)
    p.add_argument("--both", action="store_true", help="send and listen in the same window")
    a = p.parse_args()

    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass

    sock = make_socket(a.port)
    try:
        if a.role == "send" and a.both:
            threading.Thread(target=listen, args=(sock, a.name, a.tcp_port), daemon=True).start()
        if a.role == "listen" and a.both:
            threading.Thread(
                target=send,
                args=(sock, a.name, a.tcp_port, a.status, a.bcast, a.port, a.interval),
                daemon=True,
            ).start()
        if a.role == "listen":
            listen(sock, a.name, a.tcp_port)
        else:
            send(sock, a.name, a.tcp_port, a.status, a.bcast, a.port, a.interval)
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        sock.close()


if __name__ == "__main__":
    main()
