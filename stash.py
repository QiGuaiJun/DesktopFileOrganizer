# -*- coding: utf-8 -*-
"""
桌面收纳（stash）
====================================
把桌面上散落的「文件夹 / 快捷方式 / 文件」统一收进一个目录，桌面只留这一个入口。
与 organizer.py 的区别：
    organizer.py  只按扩展名归类桌面上的散落**文件**，文件夹和快捷方式一律不动。
    stash.py      连文件夹、快捷方式一起收，全部集中到一个根目录下分组存放。

用法：
    python stash.py                预览（默认，只读，不动任何文件）
    python stash.py --apply        执行收纳
    python stash.py --undo         撤销最近一次收纳（按清单原路搬回）

配置：同目录 config.json 里的 stash_* 字段；根目录默认放在桌面，名为「桌面收纳」。
清单：<收纳根目录>\\.stash-manifest-<时间戳>.json，撤销依赖它。
日志：同目录 organizer.log。
"""
import argparse
import json
import os
import shutil
import sys
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
LOG_PATH = os.path.join(BASE_DIR, "organizer.log")

DEFAULT_STASH = {
    "stash_root": "",                 # 收纳根目录；留空 = 桌面\桌面收纳
    "stash_folder_group": "文件夹",   # 文件夹分组名
    "stash_shortcut_group": "快捷方式",  # .lnk/.url 分组名
    "stash_file_group": "文件",       # 散落文件分组名（下面再按扩展名分类）
    "stash_exclude": [],              # 不收纳的名字（文件或文件夹名，不含路径）
}

JUNK_EXT = (".crdownload", ".part", ".tmp", ".temp", ".download")
SHORTCUT_EXT = (".lnk", ".url")


def log(msg):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write("[%s] [stash] %s\n" % (ts, msg))
    except Exception:
        pass


def load_config():
    cfg = {}
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception as e:
            log("[警告] 配置读取失败：%s" % e)
    merged = dict(DEFAULT_STASH)
    for key in DEFAULT_STASH:
        if key in cfg:
            merged[key] = cfg[key]
    merged["categories"] = cfg.get("categories") or {}
    merged["desktop_path"] = cfg.get("desktop_path") or ""
    merged["base_folder"] = cfg.get("base_folder") or ""
    return merged


def get_desktop_path(cfg):
    import ctypes
    p = str(cfg.get("desktop_path", "")).strip()
    if p and os.path.isdir(p):
        return p
    buf = ctypes.create_unicode_buffer(1024)
    if ctypes.windll.shell32.SHGetFolderPathW(0, 0x0010, 0, 0, buf) == 0:
        return buf.value
    return os.path.join(os.path.expanduser("~"), "Desktop")


def classify_file(ext, categories):
    ext = ext.lower()
    for cat, exts in categories.items():
        if ext in exts:
            return cat
    return "其他"


def unique_dest(folder, name):
    stem, ext = os.path.splitext(name)
    dest = os.path.join(folder, name)
    i = 1
    while os.path.exists(dest):
        dest = os.path.join(folder, "%s (%d)%s" % (stem, i, ext))
        i += 1
    return dest


def dir_size(path):
    total = 0
    try:
        for root, _dirs, files in os.walk(path):
            for f in files:
                try:
                    total += os.path.getsize(os.path.join(root, f))
                except OSError:
                    pass
    except OSError:
        pass
    return total


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%.0f%s" % (n, unit) if unit in ("B", "KB") else "%.1f%s" % (n, unit)
        n /= 1024.0
    return "%.1fGB" % n


def build_plan(cfg, desktop, root):
    """只读扫描，返回 (计划列表, 跳过列表)。每条计划 = {src, name, kind, target_dir, size}。"""
    plan, skipped = [], []
    exclude = set(str(n) for n in cfg.get("stash_exclude", []))
    root_name = os.path.basename(root)
    categories = cfg["categories"]

    for entry in sorted(os.scandir(desktop), key=lambda e: e.name.lower()):
        name = entry.name
        try:
            if name == root_name:
                skipped.append((name, "收纳根目录本身"))
                continue
            if name in exclude:
                skipped.append((name, "配置排除"))
                continue
            if name.startswith("~$"):
                skipped.append((name, "Office 锁文件"))
                continue
            attrs = entry.stat(follow_symlinks=False).st_file_attributes
            if attrs & 0x2 or attrs & 0x4:
                skipped.append((name, "隐藏/系统"))
                continue

            if entry.is_dir(follow_symlinks=False):
                target = os.path.join(root, cfg["stash_folder_group"])
                plan.append({"src": entry.path, "name": name, "kind": "文件夹",
                             "target_dir": target, "size": dir_size(entry.path)})
                continue

            ext = os.path.splitext(name)[1].lower()
            if ext in JUNK_EXT:
                skipped.append((name, "下载临时文件"))
                continue
            if ext in SHORTCUT_EXT:
                target = os.path.join(root, cfg["stash_shortcut_group"])
                plan.append({"src": entry.path, "name": name, "kind": "快捷方式",
                             "target_dir": target, "size": entry.stat().st_size})
                continue
            target = os.path.join(root, cfg["stash_file_group"], classify_file(ext, categories))
            plan.append({"src": entry.path, "name": name, "kind": "文件",
                         "target_dir": target, "size": entry.stat().st_size})
        except OSError as e:
            skipped.append((name, "读取失败：%s" % e))
    return plan, skipped


def print_plan(cfg, desktop, root, plan, skipped):
    print("桌面：%s" % desktop)
    print("收纳根目录：%s" % root)
    print("-" * 62)
    if not plan:
        print("没有需要收纳的条目。")
    groups = {}
    for item in plan:
        groups.setdefault(item["target_dir"], []).append(item)
    for target in sorted(groups):
        items = groups[target]
        rel = os.path.relpath(target, root)
        total = sum(i["size"] for i in items)
        print("→ %s\\   （%d 项，合计 %s）" % (rel, len(items), human(total)))
        for i in items:
            print("    [%s] %s  %s" % (i["kind"], i["name"], human(i["size"])))
    if skipped:
        print("-" * 62)
        print("跳过 %d 项：" % len(skipped))
        for name, reason in skipped:
            print("    %s  （%s）" % (name, reason))
    same_volume = os.path.splitdrive(desktop)[0].lower() == os.path.splitdrive(root)[0].lower()
    print("-" * 62)
    print("移动方式：%s" % ("同盘改名，瞬时完成、不复制" if same_volume
                            else "跨盘复制后删除，%s 数据需要较长时间" % human(sum(i["size"] for i in plan))))


def apply_plan(cfg, desktop, root, plan):
    os.makedirs(root, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    manifest_path = os.path.join(root, ".stash-manifest-%s.json" % stamp)
    records, errors = [], []

    for item in plan:
        try:
            os.makedirs(item["target_dir"], exist_ok=True)
            dest = unique_dest(item["target_dir"], item["name"])
            shutil.move(item["src"], dest)
            records.append({"src": item["src"], "dst": dest, "kind": item["kind"]})
        except Exception as e:
            errors.append("%s：%s" % (item["name"], e))

    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump({"created": stamp, "desktop": desktop, "root": root,
                   "records": records, "errors": errors}, f, ensure_ascii=False, indent=2)
    log("收纳完成：移动 %d 项，失败 %d 项，清单 %s" % (len(records), len(errors), manifest_path))
    return records, errors, manifest_path


def undo(root):
    candidates = sorted([n for n in os.listdir(root) if n.startswith(".stash-manifest-")], reverse=True) \
        if os.path.isdir(root) else []
    if not candidates:
        print("没有找到可撤销的清单：%s" % root)
        return 1
    manifest_path = os.path.join(root, candidates[0])
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    restored, failed = 0, []
    for record in reversed(manifest.get("records", [])):
        src, dst = record["src"], record["dst"]
        try:
            if not os.path.exists(dst):
                failed.append("%s：原位置已找不到" % os.path.basename(dst))
                continue
            if os.path.exists(src):
                failed.append("%s：桌面已有同名项" % os.path.basename(src))
                continue
            os.makedirs(os.path.dirname(src), exist_ok=True)
            shutil.move(dst, src)
            restored += 1
        except Exception as e:
            failed.append("%s：%s" % (os.path.basename(dst), e))
    log("撤销：还原 %d 项，失败 %d 项，清单 %s" % (restored, len(failed), manifest_path))
    print("撤销清单：%s" % manifest_path)
    print("还原 %d 项，失败 %d 项" % (restored, len(failed)))
    for f in failed:
        print("    " + f)
    return 0


def main():
    parser = argparse.ArgumentParser(description="桌面收纳：把桌面文件夹/快捷方式/文件统一收进一个目录")
    parser.add_argument("--apply", action="store_true", help="执行收纳（默认只预览）")
    parser.add_argument("--undo", action="store_true", help="撤销最近一次收纳")
    args = parser.parse_args()

    cfg = load_config()
    desktop = get_desktop_path(cfg)
    root = str(cfg.get("stash_root", "")).strip() or os.path.join(desktop, "桌面收纳")

    if args.undo:
        return undo(root)

    if not os.path.isdir(desktop):
        print("桌面目录不存在：%s" % desktop)
        return 1

    plan, skipped = build_plan(cfg, desktop, root)
    if not args.apply:
        print_plan(cfg, desktop, root, plan, skipped)
        print("\n这是预览，没有移动任何文件。确认无误后加 --apply 执行。")
        return 0

    records, errors, manifest_path = apply_plan(cfg, desktop, root, plan)
    print("已收纳 %d 项到 %s" % (len(records), root))
    print("清单：%s" % manifest_path)
    if errors:
        print("失败 %d 项：" % len(errors))
        for e in errors:
            print("    " + e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
