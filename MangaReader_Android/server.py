import os
import socket
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


if __name__ == "__main__":
    root_dir = os.path.dirname(os.path.abspath(__file__))
    os.chdir(root_dir)
    host = "0.0.0.0"
    port = 8000
    server = ThreadingHTTPServer((host, port), QuietHandler)
    ip = get_local_ip()
    print(f"MangaReader Android đang chạy tại: http://{ip}:{port}")
    print(f"Truy cập trên chính máy: http://localhost:{port}")
    print("Mở trên điện thoại/tablet cùng mạng Wi‑Fi để dùng được")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDừng server...")
        server.server_close()
