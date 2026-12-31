"""The packaged Windows program (FileTransferMonitor.exe): the same monitor as run.py, with a small window instead of a
console. The window shows that it is running, opens the dashboard and stops it."""
import argparse
import logging
import os
import socket
import sys
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox

NAME = "File Transfer Monitor"
WINDOWS = os.name == "nt"
PORTS = range(8765, 8785)
DARK, YELLOW, WHITE, SOFT = "#14181c", "#ffc629", "#ffffff", "#aab4bc"


def data_folder():
    """Outside the program file, so history and settings survive restarts and new versions."""
    base = os.environ.get("LOCALAPPDATA") if WINDOWS else os.environ.get("XDG_DATA_HOME")
    return os.path.join(base or os.path.join(os.path.expanduser("~"), ".local", "share"), "FileTransferMonitor")


def take_lock(folder):
    """An open file that only one running copy can hold, or None. Windows drops the lock when the program ends."""
    f = open(os.path.join(folder, "running.lock"), "a+b")
    try:
        if WINDOWS:
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def free_port():
    for port in PORTS:
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", port)):
                return port
    raise RuntimeError(f"Ports {PORTS[0]} to {PORTS[-1]} are all in use.")


class Window:
    def __init__(self, root, app, url, data):
        self.root, self.app, self.url = root, app, url
        root.title(NAME)
        root.configure(bg=DARK, padx=28, pady=22)
        root.resizable(False, False)

        def text(value, size, color, **pack):
            label = tk.Label(root, text=value, font=("Segoe UI", size), bg=DARK, fg=color, justify="left", wraplength=width)
            label.pack(anchor="w", **pack)
            return label
        width = root.winfo_fpixels("1i") * 4.2
        self.state = text("", 15, WHITE)
        self.found = text("", 11, YELLOW, pady=(2, 0))
        text("Keep this window open or minimized. Closing it stops the monitor.", 10, SOFT, pady=(10, 16))
        row = tk.Frame(root, bg=DARK)
        row.pack(anchor="w")
        look = {"font": ("Segoe UI", 11), "relief": "flat", "bd": 0, "highlightthickness": 0, "padx": 16, "pady": 7, "cursor": "hand2"}
        tk.Button(row, text="Open dashboard", command=self.open, bg=YELLOW, fg=DARK, activebackground="#ffd55f", **look).pack(side="left")
        tk.Button(row, text="Stop", command=self.stop, bg="#2c343b", fg=WHITE, activebackground="#3b454e", activeforeground=WHITE,
                  **look).pack(side="left", padx=(10, 0))
        text(f"History and settings are kept in {data}", 8, SOFT, pady=(18, 0))
        root.protocol("WM_DELETE_WINDOW", self.stop)
        self.refresh()

    def refresh(self):
        n = self.app.db.scalar("SELECT COUNT(*) FROM alerts WHERE status='open'") or 0
        self.state["text"] = "The monitor is running" if self.app.monitor.running else "Monitoring is turned off"
        self.found["text"] = f"{n} {'thing' if n == 1 else 'things'} to check" if n else "Nothing to check"
        self.root.after(2000, self.refresh)

    def open(self):
        webbrowser.open(self.url)

    def stop(self):
        if messagebox.askyesno("Stop the monitor?", "File transfers will not be recorded until you open the program again.\n\nStop it now?",
                               parent=self.root):
            self.root.destroy()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", default=data_folder(), help="folder for the database, logs and reports")
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args()
    data = os.path.abspath(a.data)
    os.makedirs(data, exist_ok=True)
    port_file = os.path.join(data, "port.txt")

    lock = take_lock(data)
    if not lock:   # already running: show it instead of starting a second monitor on the same records
        try:
            with open(port_file, encoding="ascii") as f:
                url = f"http://127.0.0.1:{int(f.read())}"
        except (OSError, ValueError):
            raise RuntimeError("The monitor is already starting. Wait a moment, then try again.") from None
        if not a.no_browser:
            webbrowser.open(url)
        return

    if os.path.exists(port_file):
        os.remove(port_file)
    from run import start
    port = free_port()
    app, server = start(data, port)
    threading.Thread(target=server.run, daemon=True, name="web").start()
    with open(port_file, "w", encoding="ascii") as f:
        f.write(str(port))
    try:
        root = tk.Tk()
        window = Window(root, app, f"http://127.0.0.1:{port}", data)
        if not a.no_browser:
            root.after(500, window.open)
        root.mainloop()
    finally:
        app.stop()
        os.remove(port_file)
        lock.close()


if __name__ == "__main__":
    if WINDOWS:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)   # sharp text on scaled screens
    try:
        main()
    except Exception as e:
        logging.getLogger("ftms.desktop").exception("could not run")
        hidden = tk.Tk()
        hidden.withdraw()
        messagebox.showerror(NAME, f"The monitor could not run.\n\n{e}")
        sys.exit(1)
