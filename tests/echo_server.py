import argparse
import socket
import threading


def handle_client(conn, addr):
    print(f"[+] {addr[0]}:{addr[1]} connected")
    try:
        with conn:
            while True:
                data = conn.recv(4096)
                if not data:
                    break
                print(f"[{addr[0]}:{addr[1]}] {data.decode('utf-8', errors='replace').rstrip()}")
                conn.sendall(data)
    except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError) as e:
        print(f"[!] {addr[0]}:{addr[1]} dropped: {e}")
    print(f"[-] {addr[0]}:{addr[1]} disconnected")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=6000)
    a = p.parse_args()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((a.host, a.port))
    srv.listen(8)
    srv.settimeout(1.0)
    print(f"[*] Echo server listening on {a.host}:{a.port} (Ctrl+C to stop)")
    try:
        while True:
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                continue
            conn.settimeout(None)
            threading.Thread(target=handle_client, args=(conn, addr), daemon=True).start()
    except KeyboardInterrupt:
        print("\n[*] Bye")
    finally:
        srv.close()


if __name__ == "__main__":
    main()
