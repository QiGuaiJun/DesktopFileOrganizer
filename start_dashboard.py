# -*- coding: utf-8 -*-
"""
控制面板启动器：启动本地服务（若未运行）并打开浏览器。
重复打开时自动复用已在运行的服务。
"""
import os
import socket
import subprocess
import sys
import time
import webbrowser

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PORT = 8766
URL = "http://127.0.0.1:%d/" % PORT


def port_in_use(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def main():
    if not port_in_use(PORT):
        try:
            subprocess.Popen(
                [sys.executable, os.path.join(BASE_DIR, "dashboard.py")],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                cwd=BASE_DIR,
            )
        except Exception:
            pass
        for _ in range(20):
            time.sleep(0.5)
            if port_in_use(PORT):
                break
    time.sleep(0.5)
    webbrowser.open(URL)


if __name__ == "__main__":
    main()
