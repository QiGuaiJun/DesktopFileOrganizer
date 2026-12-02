# -*- coding: utf-8 -*-
"""
桌面文件自动整理工具
====================================
按文件类型（扩展名）归类桌面散落的单个文件；文件夹一律不动。
支持两种模式：
    python organizer.py --manual      手动整理（静默，不发飞书）
    python organizer.py --scheduled   定时整理（整理后发飞书汇总）

配置：同目录下 config.json（分类规则 / 桌面路径 / Webhook 均可自行修改）。
日志：同目录下 organizer.log。
"""
import argparse
import ctypes
import json
import os
import shutil
import urllib.request
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
LOG_PATH = os.path.join(BASE_DIR, "organizer.log")

DEFAULT_CATEGORIES = {
    "图片": [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".ico",
            ".tif", ".tiff", ".raw", ".heic", ".psd", ".ai"],
    "Excel表": [".xls", ".xlsx", ".et", ".csv"],
    "PPT": [".ppt", ".pptx"],
    "Word": [".doc", ".docx", ".rtf", ".odt", ".pages", ".wps"],
    "PDF": [".pdf"],
    "文本": [".txt", ".md"],
    "视频": [".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".webm", ".m4v",
            ".mpg", ".mpeg", ".3gp", ".ts", ".rmvb"],
    "音频": [".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma", ".m4a", ".ape"],
    "压缩包": [".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso", ".zst"],
    "安装包": [".exe", ".msi", ".bat", ".cmd"],
    "代码": [".py", ".js", ".ts", ".html", ".css", ".java", ".c", ".cpp", ".h",
            ".go", ".rs", ".php", ".json", ".xml", ".sql", ".sh", ".yml", ".yaml"],
}

DEFAULT_SKIP_EXTENSIONS = [".crdownload", ".part", ".tmp", ".temp", ".lnk", ".url"]

DEFAULT_CONFIG = {
    "desktop_path": "",                 # 留空则自动使用系统桌面
    "base_folder": "",                  # 1 级文件夹名（如"文件整理"）；留空则分类文件夹直接放桌面
    "webhook_url": "",                  # 飞书群机器人 Webhook
    "send_feishu_on_scheduled": True,   # 定时整理后是否发送飞书汇总
    "skip_extensions": DEFAULT_SKIP_EXTENSIONS,
    "categories": DEFAULT_CATEGORIES,
}


def log(msg):
    """写入本地运行日志。"""
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (ts, msg))
    except Exception:
        pass


def load_config():
    """读取配置文件；缺失或损坏时回退到默认配置。"""
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            if not isinstance(cfg.get("categories"), dict):
                cfg["categories"] = {k: list(v) for k, v in DEFAULT_CATEGORIES.items()}
            if not isinstance(cfg.get("skip_extensions"), list):
                cfg["skip_extensions"] = list(DEFAULT_SKIP_EXTENSIONS)
            return cfg
        except Exception as e:
            log("[警告] 配置文件读取失败，使用默认配置：%s" % e)
    return dict(DEFAULT_CONFIG)


def get_desktop_path(cfg):
    """确定桌面路径：优先配置文件，否则用系统默认桌面。"""
    p = str(cfg.get("desktop_path", "")).strip()
    if p and os.path.isdir(p):
        return p
    try:
        buf = ctypes.create_unicode_buffer(1024)
        # CSIDL_DESKTOPDIRECTORY = 0x0010
        if ctypes.windll.shell32.SHGetFolderPathW(0, 0x0010, 0, 0, buf) == 0:
            return buf.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


def get_base_dir(cfg, desktop):
    """返回分类文件夹所在的 1 级目录：配置了 base_folder 则为 桌面\base_folder，否则就是桌面本身。"""
    base = str(cfg.get("base_folder", "")).strip()
    if base and base not in (".", ".."):
        # 支持绝对路径：桌面被 stash.py 收纳后，分类库可以搬出桌面而不影响每日整理。
        if os.path.isabs(base):
            return base
        return os.path.join(desktop, base)
    return desktop


def classify(ext, categories):
    """根据扩展名返回所属类别；无匹配则归入“其他”。"""
    ext = ext.lower()
    for cat, exts in categories.items():
        if ext in exts:
            return cat
    return "其他"


def is_skip(name, skip_exts):
    """判断是否为应跳过的文件（下载中 / 临时 / 快捷方式 / Office 锁文件）。"""
    ext = os.path.splitext(name)[1].lower()
    if ext in skip_exts:
        return True
    # Office 正在编辑时产生的临时锁文件
    if name.startswith("~$"):
        return True
    return False


def is_locked(path):
    """探测文件是否被其他程序占用（尝试以读写方式打开）。"""
    try:
        with open(path, "r+b"):
            return False
    except PermissionError:
        return True
    except OSError:
        return False
    except Exception:
        return False


def unique_dest(folder, name):
    """同名文件自动重命名：名字 (1).ext、名字 (2).ext ..."""
    stem, ext = os.path.splitext(name)
    dest = os.path.join(folder, name)
    i = 1
    while os.path.exists(dest):
        dest = os.path.join(folder, "%s (%d)%s" % (stem, i, ext))
        i += 1
    return dest


def organize(cfg):
    """执行整理，返回结果字典。"""
    desktop = get_desktop_path(cfg)
    base = get_base_dir(cfg, desktop)
    categories = cfg["categories"]
    skip_exts = [e.lower() for e in cfg.get("skip_extensions", [])]
    log("开始整理：%s%s" % (desktop, (" -> 归类到 " + base) if base != desktop else ""))

    moved = {cat: 0 for cat in categories}
    moved_total = 0
    skipped = 0
    skipped_files = []
    errors = []
    skip_reasons = {"快捷方式": 0, "Office锁文件": 0, "临时文件": 0,
                    "系统/隐藏": 0, "被占用": 0}

    try:
        entries = list(os.scandir(desktop))
    except Exception as e:
        log("[错误] 无法读取桌面目录：%s" % e)
        return {"desktop": desktop, "moved": moved, "moved_total": 0,
                "skipped": 0, "skipped_files": [], "errors": [str(e)]}

    for entry in entries:
        try:
            if entry.is_dir():
                continue  # 文件夹一律不动
            name = entry.name
            path = entry.path

            # Office 正在编辑时产生的临时锁文件
            if name.startswith("~$"):
                skipped += 1
                skip_reasons["Office锁文件"] += 1
                skipped_files.append(name + "（Office锁文件）")
                continue

            ext = os.path.splitext(name)[1].lower()
            if ext in skip_exts:
                skipped += 1
                if ext in (".lnk", ".url"):
                    skip_reasons["快捷方式"] += 1
                else:
                    skip_reasons["临时文件"] += 1
                skipped_files.append(name)
                continue

            # 跳过隐藏/系统文件（如 desktop.ini），避免破坏桌面显示
            try:
                attrs = entry.stat().st_file_attributes
                if attrs & 0x2 or attrs & 0x4:  # FILE_ATTRIBUTE_HIDDEN / SYSTEM
                    skipped += 1
                    skip_reasons["系统/隐藏"] += 1
                    skipped_files.append(name + "（系统/隐藏文件）")
                    continue
            except Exception:
                pass

            if is_locked(path):
                skipped += 1
                skip_reasons["被占用"] += 1
                skipped_files.append(name + "（被占用）")
                continue

            cat = classify(os.path.splitext(name)[1], categories)
            folder = os.path.join(base, cat)
            try:
                os.makedirs(folder, exist_ok=True)
            except Exception as e:
                errors.append("%s：创建分类文件夹失败（%s）" % (name, e))
                continue

            dest = unique_dest(folder, name)
            try:
                shutil.move(path, dest)
                moved[cat] += 1
                moved_total += 1
            except PermissionError:
                # 移动瞬间被占用，按跳过处理
                skipped += 1
                skip_reasons["被占用"] += 1
                skipped_files.append(name + "（被占用）")
            except Exception as e:
                errors.append("%s：%s" % (name, e))
        except Exception as e:
            errors.append("处理 %s 时出错：%s" % (entry.name if hasattr(entry, "name") else "?", e))

    # 整理后：统计文件库现状（base 下各分类文件夹文件数）
    folder_stats = []
    total_files = 0
    try:
        for cat in sorted(categories.keys()):
            p = os.path.join(base, cat)
            n = 0
            if os.path.isdir(p):
                n = sum(1 for f in os.listdir(p)
                        if os.path.isfile(os.path.join(p, f)))
            folder_stats.append({"name": cat, "files": n})
            total_files += n
    except Exception:
        pass

    # 整理后：桌面剩余散落文件（排除目录、隐藏、锁文件、快捷方式等跳过类）
    remaining = 0
    try:
        for entry in os.scandir(desktop):
            if entry.is_dir():
                continue
            name = entry.name
            if name.startswith("~$"):
                continue
            if os.path.splitext(name)[1].lower() in skip_exts:
                continue
            try:
                attrs = entry.stat().st_file_attributes
                if attrs & 0x2 or attrs & 0x4:
                    continue
            except Exception:
                pass
            remaining += 1
    except Exception:
        pass

    log("整理完成：移动 %d 个，跳过 %d 个，错误 %d 个，桌面剩余散落文件 %d 个"
        % (moved_total, skipped, len(errors), remaining))
    return {
        "desktop": desktop,
        "base_folder": base,
        "moved": moved,
        "moved_total": moved_total,
        "skipped": skipped,
        "skip_reasons": skip_reasons,
        "folder_stats": folder_stats,
        "total_files": total_files,
        "remaining": remaining,
        "skipped_files": skipped_files,
        "errors": errors,
    }


def send_feishu(webhook, text):
    """发送文本消息到飞书群机器人。"""
    if not webhook:
        log("未配置 webhook_url，已跳过飞书通知")
        return False
    payload = json.dumps(
        {"msg_type": "text", "content": {"text": text}}, ensure_ascii=False
    ).encode("utf-8")
    req = urllib.request.Request(
        webhook, data=payload, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8")
            log("飞书通知响应：%s" % body)
            return True
    except Exception as e:
        log("飞书通知失败：%s" % e)
        return False


def build_summary(result):
    """生成飞书日报（首行即群机器人自定义关键词“桌面整理”，确保命中校验）。"""
    lines = ["桌面整理", "【每日归类日报】"]
    lines.append("时间：%s" % datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    lines.append("------------------------")
    lines.append("[本次整理] 移动 %d 个 | 跳过 %d 个"
                 % (result["moved_total"], result["skipped"]))
    fs = result.get("folder_stats") or []
    total = result.get("total_files") or 0
    if fs:
        lines.append("[文件库现状] %d 个分类 · 共 %d 个文件" % (len(fs), total))
        parts = ["%s %d" % (f["name"], f["files"]) for f in fs if f["files"] > 0]
        if parts:
            lines.append("  " + " | ".join(parts))
    detail = "，".join("%s %d" % (k, v)
                       for k, v in result["moved"].items() if v > 0)
    lines.append("[本次归位] " + (detail if detail else "今日无新文件归位"))
    reasons = result.get("skip_reasons") or {}
    active = ["%s %d" % (k, v) for k, v in reasons.items() if v > 0]
    lines.append("[跳过原因] " + (" | ".join(active) if active else "无"))
    lines.append("[桌面剩余] %d 个散落文件" % result.get("remaining", 0))
    if result["errors"]:
        lines.append("[错误] %d 个" % len(result["errors"]))
    lines.append("------------------------")
    lines.append("[下次整理] 明日 17:00")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="桌面文件自动整理工具")
    parser.add_argument("--manual", action="store_true", help="手动模式（静默，不发飞书）")
    parser.add_argument("--scheduled", action="store_true", help="定时模式（整理后发飞书汇总）")
    args = parser.parse_args()

    cfg = load_config()
    result = organize(cfg)

    # 仅定时模式且开关打开时发送飞书汇总；手动模式始终静默
    if args.scheduled and cfg.get("send_feishu_on_scheduled", True):
        send_feishu(cfg.get("webhook_url", ""), build_summary(result))

    print("%s run done. moved=%d skipped=%d"
          % ("Scheduled" if args.scheduled else "Manual",
             result["moved_total"], result["skipped"]))


if __name__ == "__main__":
    main()
