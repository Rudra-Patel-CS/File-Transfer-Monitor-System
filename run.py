"""Start the Secure File Transfer Monitoring System and open its dashboard."""
import argparse
import logging
import logging.handlers
import os
import socket
import sys
import threading
import webbrowser

if sys.version_info < (3, 10):
    sys.exit("Python 3.10 or newer is needed.")
try:
    from waitress import create_server as serve
    from ftms.server import App, create_server
except ImportError as e:
    sys.exit(f"A package is missing ({e.name}). Run: python -m pip install -r requirements.txt")


def start(data, port):
    """Start monitoring and return the app and its web server, which still has to be run."""
    os.makedirs(data, exist_ok=True)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(name)s %(levelname)s %(message)s", handlers=[
        logging.handlers.RotatingFileHandler(os.path.join(data, "monitor.log"), maxBytes=1_000_000, backupCount=3, encoding="utf-8")])
    app = App(data)
    server = serve(create_server(app), host="127.0.0.1", port=port, threads=8)
    app.start()
    return app, server


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--data", default=os.path.join(here, "data"), help="folder for the database, logs and reports")
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args()

    url = f"http://127.0.0.1:{a.port}"
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", a.port)) == 0:
            sys.exit(f"Port {a.port} is in use. The monitor may already be running at {url}. Otherwise use --port 8766.")
    app, server = start(a.data, a.port)
    print(f"Secure File Transfer Monitor is running at {url}\nPress Ctrl+C to stop.", flush=True)
    if not a.no_browser:
        threading.Timer(0.8, webbrowser.open, (url,)).start()
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        print("Stopping...", flush=True)
        app.stop()


if __name__ == "__main__":
    main()
