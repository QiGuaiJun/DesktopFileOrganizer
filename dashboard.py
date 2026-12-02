# -*- coding: utf-8 -*-
"""
桌面整理 - 控制面板本地服务
====================================
提供本地 HTTP API，供 dashboard.html 调用：
  GET  /                     返回控制面板页面
  GET  /api/config           读取 config.json
  POST /api/config           保存 config.json
  POST /api/organize         执行一次手动整理（静默，不发飞书）
  GET  /api/stats            整理统计（日志聚合 + 桌面各分类文件数）
  GET  /api/log?n=100        最近 N 条运行日志
  GET  /api/scheduled        定时任务状态
  POST /api/scheduled        启用/禁用定时任务

仅监听 127.0.0.1，不对外暴露。
"""
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
LOG_PATH = os.path.join(BASE_DIR, "organizer.log")
HTML_PATH = os.path.join(BASE_DIR, "dashboard.html")
TASK_NAME = "DesktopFileOrganizer"

# 将工具目录加入 import 路径，复用 organizer 的整理逻辑
sys.path.insert(0, BASE_DIR)
import organizer  # noqa: E402


def read_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return True


def run_organize():
    """调用 organizer 模块执行一次整理（手动模式，静默）。"""
    try:
        result = organizer.organize(organizer.load_config())
        return {"ok": True, "result": result}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def parse_log_stats():
    """解析 organizer.log，按日期聚合移动/跳过数量。"""
    daily = {}
    pattern_begin = re.compile(r"^\[(\d{4}-\d{2}-\d{2}) .*\] 开始整理")
    pattern_done = re.compile(r"^\[(\d{4}-\d{2}-\d{2}) .*\] 整理完成：移动 (\d+) 个，跳过 (\d+) 个")
    try:
        with open(LOG_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                m = pattern_done.match(line)
                if m:
                    d = m.group(1)
                    daily.setdefault(d, {"moved": 0, "skipped": 0})
                    daily[d]["moved"] += int(m.group(2))
                    daily[d]["skipped"] += int(m.group(3))
    except FileNotFoundError:
        pass
    # 按日期排序
    items = sorted(daily.items())
    return [{"date": d, **v} for d, v in items]


def desktop_folder_stats():
    """统计 1 级文件夹（base_folder）内各分类文件夹的文件数；无 1 级文件夹时退回桌面根。"""
    cfg = organizer.load_config()
    desktop = organizer.get_desktop_path(cfg)
    base = organizer.get_base_dir(cfg, desktop)
    folders = []
    try:
        if base != desktop and os.path.isdir(base):
            for name in sorted(os.listdir(base)):
                p = os.path.join(base, name)
                if os.path.isdir(p):
                    n = sum(1 for f in os.listdir(p) if os.path.isfile(os.path.join(p, f)))
                    folders.append({"name": name, "files": n})
            return folders
        for name in sorted(os.listdir(desktop)):
            p = os.path.join(desktop, name)
            if os.path.isdir(p):
                n = sum(1 for f in os.listdir(p) if os.path.isfile(os.path.join(p, f)))
                folders.append({"name": name, "files": n})
    except Exception:
        pass
    return folders


def recent_log(n=100):
    lines = []
    try:
        with open(LOG_PATH, "r", encoding="utf-8") as f:
            lines = f.read().strip().splitlines()
    except FileNotFoundError:
        return []
    return lines[-n:]


def _run_schtasks(args):
    try:
        r = subprocess.run(
            ["schtasks"] + args,
            capture_output=True, text=True,
            encoding="gbk", errors="replace", timeout=15,
        )
        return r.stdout + r.stderr
    except Exception as e:
        return str(e)


def get_scheduled():
    """查询定时任务状态与下次运行时间。"""
    out = _run_schtasks(["/Query", "/TN", TASK_NAME, "/FO", "LIST", "/V"])
    status = "未知"
    next_run = "未知"
    status_zh = {"Ready": "已启用（就绪）", "Disabled": "已禁用"}
    for line in out.splitlines():
        line = line.strip()
        low = line.lower()
        if low.startswith("status") or low.startswith("状态"):
            v = line.split(":", 1)[-1].strip()
            status = status_zh.get(v, v)
        if "next run" in low or "下次运行时间" in low:
            v = line.split(":", 1)[-1].strip()
            if v and v.lower() != "none":
                next_run = v
    enabled = "已启用" in status or "Ready" in status
    return {"enabled": enabled, "status": status, "next_run": next_run}


def set_scheduled(enable):
    cmd = "/ENABLE" if enable else "/DISABLE"
    out = _run_schtasks(["/Change", "/TN", TASK_NAME, cmd])
    ok = "SUCCESS" in out.upper() or "成功" in out
    return {"ok": ok, "message": out.strip()[:200]}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, content_type="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/" or path == "/index.html":
            try:
                with open(HTML_PATH, "r", encoding="utf-8") as f:
                    html = f.read()
                self._send(200, html, "text/html; charset=utf-8")
            except FileNotFoundError:
                self._send(500, {"error": "dashboard.html 不存在"})
        elif path == "/api/config":
            self._send(200, read_config())
        elif path == "/api/stats":
            self._send(200, {
                "daily": parse_log_stats(),
                "folders": desktop_folder_stats(),
            })
        elif path == "/api/log":
            query = parse_qs(urlsplit(self.path).query)
            n = 100
            if "n" in query:
                try:
                    n = int(query["n"][0])
                except Exception:
                    pass
            self._send(200, {"lines": recent_log(n)})
        elif path == "/api/scheduled":
            self._send(200, get_scheduled())
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/api/config":
            cfg = self._read_body()
            try:
                save_config(cfg)
                self._send(200, {"ok": True})
            except Exception as e:
                self._send(500, {"ok": False, "error": str(e)})
        elif path == "/api/organize":
            self._send(200, run_organize())
        elif path == "/api/scheduled":
            body = self._read_body()
            action = body.get("action")
            if action == "enable":
                self._send(200, set_scheduled(True))
            elif action == "disable":
                self._send(200, set_scheduled(False))
            else:
                self._send(400, {"ok": False, "error": "action 需为 enable/disable"})
        else:
            self._send(404, {"error": "not found"})

    def log_message(self, *args):
        pass  # 静默日志


def main():
    port = 8766
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("Control panel running at http://127.0.0.1:%d/" % port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
