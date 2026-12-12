import argparse
import socket


def recv_exact(sock, n):
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("server closed the connection")
        data += chunk
    return data


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=6000)
    a = p.parse_args()

    try:
        sock = socket.create_connection((a.host, a.port), timeout=5)
    except OSError as e:
        print(f"[!] Cannot connect to {a.host}:{a.port}: {e}")
        return
    sock.settimeout(None)
    print(f"[*] Connected to {a.host}:{a.port}. Type lines, empty line to quit.")
    try:
        with sock:
            while True:
                line = input("> ")
                if not line:
                    break
                data = line.encode("utf-8")
                sock.sendall(data)
                echo = recv_exact(sock, len(data))
                print(f"echo: {echo.decode('utf-8', errors='replace')}")
    except (EOFError, KeyboardInterrupt):
        pass
    except OSError as e:
        print(f"[!] Connection error: {e}")
    print("[*] Bye")


if __name__ == "__main__":
    main()
