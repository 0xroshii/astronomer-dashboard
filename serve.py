"""Minimal static server for the public Astronomer Study dashboard (stdlib only).

Usage:
  python3 serve.py [--host 127.0.0.1] [--port 8799]
"""
import argparse
import errno
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PUBLIC = Path(__file__).resolve().parent / "docs"


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


class SafeStaticHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def main():
    ap = argparse.ArgumentParser(description="Serve the public Astronomer Study dashboard")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=None, help="Port to bind (defaults to 8799, auto-increments if busy)")
    args = ap.parse_args()
    handler = functools.partial(SafeStaticHandler, directory=str(PUBLIC))

    start_port = args.port if args.port is not None else 8799
    ports = [args.port] if args.port is not None else range(start_port, start_port + 25)
    srv = None
    bound_port = None
    for port in ports:
        try:
            srv = ReusableThreadingHTTPServer((args.host, port), handler)
            bound_port = port
            break
        except OSError as e:
            if e.errno != errno.EADDRINUSE or args.port is not None:
                raise
    if srv is None:
        raise SystemExit(f"No free port found starting at {start_port}")

    print(f"Serving {PUBLIC} at http://{args.host}:{bound_port}/", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
