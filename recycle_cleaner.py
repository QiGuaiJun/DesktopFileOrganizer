# -*- coding: utf-8 -*-
"""回收站定期清理：只删除存放超过 N 天的项目，保留最近删除的可恢复；结果推送飞书群。"""
import json
import os
import shutil
import struct
import sys
import urllib.request
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(BASE_DIR, "recycle_clean.log")
DEFAULT_DAYS = 7
RECYCLE_ROOT = r"C:\$Recycle.Bin"


def log(msg):
    line = "[%s] %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def parse_delete_time(i_path):
    """解析 $I 索引文件中的删除时间（FILETIME 转本地时间）。"""
    with open(i_path, "rb") as f:
        head = f.read(24)
    if len(head) < 24:
        return None
    ft = struct.unpack("<Q", head[16:24])[0]
    if ft == 0:
        return None
    unix_ts = (ft - 116444736000000000) / 10000000.0
    try:
        return datetime.fromtimestamp(unix_ts)
    except (ValueError, OSError, OverflowError):
        return None


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return "%.1f%s" % (n, unit)
        n /= 1024.0
    return "%.1fTB" % n


def dir_size(path):
    total = 0
    for root, dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def load_webhook():
    try:
        with open(os.path.join(BASE_DIR, "config.json"), "r", encoding="utf-8") as f:
            cfg = json.load(f)
        return (cfg.get("webhook_url") or "").strip()
    except Exception:
        return ""


def send_feishu(text):
    url = load_webhook()
    if not url:
        log("未配置飞书 webhook，跳过通知")
        return
    payload = {"msg_type": "text", "content": {"text": text}}
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8", errors="replace")
        log("飞书通知已发送：%s" % body[:60])
    except Exception as e:
        log("飞书通知失败：%s" % e)


def clean_recycle(days=DEFAULT_DAYS, dry_run=False):
    cutoff = datetime.now() - timedelta(days=days)
    deleted = kept = failed = 0
    freed = 0
    if not os.path.isdir(RECYCLE_ROOT):
        log("未找到回收站目录：%s" % RECYCLE_ROOT)
        return {"deleted": 0, "kept": 0, "failed": 0, "freed": 0}
    for sid in os.listdir(RECYCLE_ROOT):
        sid_dir = os.path.join(RECYCLE_ROOT, sid)
        if not os.path.isdir(sid_dir):
            continue
        try:
            names = os.listdir(sid_dir)
        except OSError:
            continue
        for name in names:
            if not name.startswith("$I"):
                continue
            i_path = os.path.join(sid_dir, name)
            r_path = os.path.join(sid_dir, "$R" + name[2:])
            try:
                dt = parse_delete_time(i_path)
            except Exception:
                dt = None
            if dt is None:
                failed += 1
                continue
            if dt >= cutoff:
                kept += 1
                continue
            try:
                if dry_run:
                    deleted += 1
                    log("将清理：%s（删除于 %s）" % (name[2:], dt.strftime("%Y-%m-%d %H:%M")))
                    continue
                if os.path.isdir(r_path):
                    freed += dir_size(r_path)
                    shutil.rmtree(r_path)
                elif os.path.isfile(r_path):
                    freed += os.path.getsize(r_path)
                    os.remove(r_path)
                if os.path.exists(i_path):
                    os.remove(i_path)
                deleted += 1
                log("已清理：%s（删除于 %s）" % (name[2:], dt.strftime("%Y-%m-%d %H:%M")))
            except Exception as e:
                failed += 1
                log("清理失败：%s | %s" % (name, e))
    log("本轮完成：清理 %d 项，保留 %d 项（%d 天内），失败 %d 项，释放约 %s"
        % (deleted, kept, days, failed, human_size(freed)))
    return {"deleted": deleted, "kept": kept, "failed": failed, "freed": freed}


if __name__ == "__main__":
    days = DEFAULT_DAYS
    dry_run = False
    for arg in sys.argv[1:]:
        if arg == "--dry-run":
            dry_run = True
        else:
            try:
                days = int(arg)
            except ValueError:
                pass
    log("开始清理回收站（保留最近 %d 天%s）" % (days, "，预演模式" if dry_run else ""))
    stats = clean_recycle(days, dry_run)
    if not dry_run:
        msg = (
            "桌面整理 · 回收站定期清理\n"
            "时间：%s\n"
            "清理：%d 项（存放超过 %d 天）\n"
            "保留：%d 项（最近 %d 天内）\n"
            "失败：%d 项\n"
            "释放空间：约 %s"
            % (
                datetime.now().strftime("%Y-%m-%d %H:%M"),
                stats["deleted"], days,
                stats["kept"], days,
                stats["failed"],
                human_size(stats["freed"]),
            )
        )
        send_feishu(msg)
