#!/usr/bin/env python3
import os
import json
import time
import glob
import requests

START_TIME = time.time()
MAX_SEC = 1080
MAX_PART_BYTES = 85 * 1024 * 1024
DOWNLOAD_DIR = "download"
SEARCH_DIR = "download/search"
STATE_FILE = ".aptoide_state.json"
APTOIDE_CACHE = ".aptoide_cache.json"

TASKS = [
    ("search", "terminal"), ("search", "linux"), ("search", "ssh"), ("search", "adb"),
    ("search", "root"), ("search", "emulator"), ("search", "apk"), ("search", "dns"),
    ("search", "proxy"), ("search", "torrent"), ("search", "server"), ("search", "ftp"),
    ("search", "serial"), ("search", "obd2"), ("search", "automation"), ("search", "offline"),
    ("search", "compiler"), ("search", "python"), ("search", "git"), ("search", "packet"),
    ("search", "sdr"), ("search", "decompiler"), ("search", "launcher"), ("search", "tv"),
    ("group", "tools"), ("group", "libraries-and-demo"), ("group", "productivity"),
    ("group", "communication"), ("group", "social"), ("group", "video-players"),
    ("group", "music-and-audio"), ("group", "photography"), ("group", "maps-and-navigation"),
    ("group", "books-and-reference"), ("group", "education"), ("group", "personalization"),
    ("group", "business"), ("group", "finance"), ("group", "health-and-fitness"),
    ("group", "lifestyle"), ("group", "news-and-magazines"), ("group", "travel-and-local"),
    ("group", "weather"), ("group", "auto-and-vehicles"), ("group", "medical"),
    ("group", "games"), ("group", "action"), ("group", "adventure"), ("group", "arcade"),
    ("group", "board"), ("group", "card"), ("group", "casual"), ("group", "educational"),
    ("group", "puzzle"), ("group", "racing"), ("group", "role-playing"),
    ("group", "simulation"), ("group", "sports"), ("group", "strategy"),
    ("group", "trivia"), ("group", "word"), ("group", "applications"),
]

session = requests.Session()
session.headers.update({"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36"})


def load_existing_catalog():
    merged = {}
    for path in sorted(glob.glob(f"{DOWNLOAD_DIR}/sivan-index-v2-part*.json")):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                for pkg, pdata in (data.get("packages") or {}).items():
                    merged[pkg] = {
                        "packageName": pkg,
                        "source": pdata.get("source") or "F-Droid/Core",
                        "metadata": pdata.get("metadata") or {},
                        "versions": pdata.get("versions") or {},
                    }
        except Exception:
            pass
    return merged


def fetch_batch(kind, value, offset, limit=100):
    if kind == "search":
        url = "https://ws75.aptoide.com/api/7/apps/search"
        params = {"query": value, "limit": limit, "offset": offset, "aab": 0}
    else:
        url = "https://ws75.aptoide.com/api/7/listApps"
        params = {"store_name": "apps", "group_name": value, "limit": limit, "offset": offset, "sort": "downloads", "aab": 0}
    r = session.get(url, params=params, timeout=25)
    if r.status_code in (403, 429):
        return None, f"rate_limited_{r.status_code}"
    if r.status_code != 200:
        return None, f"http_{r.status_code}"
    data = r.json()
    items = ((data.get("datalist") or {}).get("list")) or []
    return items, None


def convert_aptoide_app(item, tag):
    pkg = item.get("package")
    if not pkg:
        return None, "no_pkg"

    finfo = item.get("file") or {}
    rank = (
        (finfo.get("malware") or {}).get("rank")
        or finfo.get("malware_rank")
        or (item.get("malware") or {}).get("rank")
        or ""
    )
    if str(rank).upper() != "TRUSTED":
        return None, "not_trusted"

    apk_url = finfo.get("path") or finfo.get("path_alt") or finfo.get("download_url") or ""
    if not apk_url:
        return None, "no_apk"

    ver_obj = finfo.get("vercode") or 1
    ver_name = finfo.get("vername") or "1.0"
    sdk = finfo.get("hardware", {}).get("sdk") if isinstance(finfo.get("hardware"), dict) else None
    if sdk is not None:
        try:
            if int(sdk) > 28:
                return None, "sdk_too_high"
        except Exception:
            pass

    name = item.get("name") or pkg
    stats = item.get("stats") or {}
    downloads = stats.get("downloads") or 0
    rating = ((stats.get("rating") or {}).get("avg")) or 0
    dev = ((item.get("developer") or {}).get("name")) or ""
    icon = item.get("icon") or ""
    sha1 = ((finfo.get("signature") or {}).get("sha1")) or ""
    size = finfo.get("filesize") or item.get("size") or 0

    meta_v2 = {
        "name": {"en-US": name},
        "summary": {"en-US": f"Downloads: {downloads:,} | Rating: {rating} | Tag: {tag}" + (f" | Dev: {dev}" if dev else "")},
        "categories": [tag, "Aptoide-Trusted"],
        "icon": {"en-US": {"name": icon}} if icon else {},
        "authorName": dev,
    }
    vers_v2 = {
        str(ver_obj): {
            "added": int(time.time() * 1000),
            "file": {"name": apk_url, "sha256": sha1, "size": size},
            "manifest": {"versionName": str(ver_name), "versionCode": int(ver_obj)},
        }
    }
    return {
        "packageName": pkg,
        "source": "Aptoide (TRUSTED)",
        "metadata": meta_v2,
        "versions": vers_v2,
    }, None


def export_catalog(merged, state):
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    os.makedirs(SEARCH_DIR, exist_ok=True)
    for old in glob.glob(f"{DOWNLOAD_DIR}/sivan-index-v2-part*.json") + glob.glob(f"{SEARCH_DIR}/*.json"):
        os.remove(old)

    header = {
        "repo": {
            "name": {"en-US": "Sivan Unified Clean Store", "ar": "متجر سيفان الموحد النظيف"},
            "description": {"en-US": "F-Droid + IzzyOnDroid + Zapstore + Aptoide TRUSTED"},
            "timestamp": int(time.time() * 1000),
        }
    }

    part_idx = 1
    current_pkgs = {}
    current_bytes = len(json.dumps(header, ensure_ascii=False).encode("utf-8")) + 64
    exported_files = []

    for pkg in sorted(merged.keys()):
        a = merged[pkg]
        entry = {"metadata": a["metadata"], "versions": a["versions"]}
        entry_bytes = len(json.dumps({pkg: entry}, ensure_ascii=False).encode("utf-8")) + 8
        if current_pkgs and (current_bytes + entry_bytes > MAX_PART_BYTES):
            fname = f"{DOWNLOAD_DIR}/sivan-index-v2-part{part_idx}.json"
            with open(fname, "w", encoding="utf-8") as f:
                json.dump({**header, "packages": current_pkgs}, f, ensure_ascii=False)
            exported_files.append((fname, len(current_pkgs), os.path.getsize(fname)))
            part_idx += 1
            current_pkgs = {}
            current_bytes = len(json.dumps(header, ensure_ascii=False).encode("utf-8")) + 64
        current_pkgs[pkg] = entry
        current_bytes += entry_bytes

    if current_pkgs:
        fname = f"{DOWNLOAD_DIR}/sivan-index-v2-part{part_idx}.json"
        with open(fname, "w", encoding="utf-8") as f:
            json.dump({**header, "packages": current_pkgs}, f, ensure_ascii=False)
        exported_files.append((fname, len(current_pkgs), os.path.getsize(fname)))

    search_items = []
    for pkg in sorted(merged.keys()):
        a = merged[pkg]
        meta = a.get("metadata") or {}
        name_obj = meta.get("name") or {}
        sum_obj = meta.get("summary") or {}
        en_name = name_obj.get("en-US") if isinstance(name_obj, dict) else str(name_obj or pkg)
        search_items.append({
            "id": pkg,
            "n": en_name or pkg,
            "ar": sum_obj.get("ar", "") if isinstance(sum_obj, dict) else "",
            "en": sum_obj.get("en-US", "") if isinstance(sum_obj, dict) else str(sum_obj or ""),
            "c": meta.get("categories") or ["Other"],
            "s": a.get("source", "Core"),
        })
    for i in range(0, len(search_items), 2500):
        sidx = (i // 2500) + 1
        with open(f"{SEARCH_DIR}/search_part{sidx}.json", "w", encoding="utf-8") as f:
            json.dump(search_items[i:i + 2500], f, ensure_ascii=False)

    cur_task = TASKS[state["task_idx"]] if state["task_idx"] < len(TASKS) else ("done", "all")
    lines = [
        "# Sivan Unified Store + Aptoide TRUSTED — تقرير الدمج والتحديث",
        "",
        f"- **آخر تحديث:** `{time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}`",
        f"- **إجمالي التطبيقات الفريدة الصافية في المتجر:** **{len(merged):,}**",
        f"- **تطبيقات Aptoide TRUSTED المحفوظة:** **{state.get('aptoide_unique', 0):,}**",
        f"- **المكررات المتجاهلة (موجودة مسبقاً):** **{state.get('dupes_skipped', 0):,}**",
        f"- **تطبيقات مرفوضة (غير TRUSTED أو قديمة):** **{state.get('rejected_untrusted', 0):,}**",
        f"- **آخر نقطة توقف:** `{cur_task[0]}:{cur_task[1]}` عند الإزاحة `{state['offset']}` (`{state.get('last_stop_reason', 'ok')}`)",
        "",
        "## ملفات التحميل المباشر (`download/` - صيغة F-Droid v2 <= 85 MB)",
        "| الملف | عدد التطبيقات | الحجم (MB) |",
        "| :--- | ---: | ---: |",
    ]
    for fname, cnt, sz in exported_files:
        lines.append(f"| [{os.path.basename(fname)}](./{fname}) | {cnt:,} | {sz / (1024*1024):.2f} MB |")

    with open("README.md", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    merged = load_existing_catalog()
    aptoide_apps = {}
    if os.path.exists(APTOIDE_CACHE):
        try:
            with open(APTOIDE_CACHE, "r", encoding="utf-8") as f:
                aptoide_apps = json.load(f)
        except Exception:
            aptoide_apps = {}

    state = {
        "task_idx": 0,
        "offset": 0,
        "aptoide_unique": len(aptoide_apps),
        "dupes_skipped": 0,
        "rejected_untrusted": 0,
        "last_stop_reason": "init",
    }
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                state.update(json.load(f))
        except Exception:
            pass
    if state.get("aptoide_unique", 0) == 0 and state.get("task_idx", 0) > 0:
        state["task_idx"] = 0
        state["offset"] = 0
        state["rejected_untrusted"] = 0

    fetched_now = 0
    while state["task_idx"] < len(TASKS):
        if time.time() - START_TIME > MAX_SEC:
            state["last_stop_reason"] = "time_budget_18m"
            break

        kind, value = TASKS[state["task_idx"]]
        max_off = 2000 if kind == "search" else 10000
        items, err = fetch_batch(kind, value, state["offset"], limit=100)
        if err:
            state["last_stop_reason"] = err
            if "rate_limited" in err:
                break
            state["task_idx"] += 1
            state["offset"] = 0
            continue

        if not items:
            state["task_idx"] += 1
            state["offset"] = 0
            state["last_stop_reason"] = f"finished_{kind}_{value}"
            continue

        for item in items:
            app_obj, reason = convert_aptoide_app(item, value)
            if reason:
                state["rejected_untrusted"] += 1
                continue
            pkg = app_obj["packageName"]
            if pkg in merged:
                state["dupes_skipped"] += 1
                continue
            if pkg not in aptoide_apps:
                aptoide_apps[pkg] = app_obj
                fetched_now += 1

        state["offset"] += len(items)
        if state["offset"] >= max_off or len(items) < 100:
            state["task_idx"] += 1
            state["offset"] = 0

        time.sleep(0.6)

    if state["task_idx"] >= len(TASKS):
        state["last_stop_reason"] = "all_tasks_completed"

    state["aptoide_unique"] = len(aptoide_apps)
    for pkg, a in aptoide_apps.items():
        if pkg not in merged:
            merged[pkg] = a

    with open(APTOIDE_CACHE, "w", encoding="utf-8") as f:
        json.dump(aptoide_apps, f, ensure_ascii=False)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

    export_catalog(merged, state)
    print(f"Aptoide new now: {fetched_now} | Total unique: {len(merged)}")


if __name__ == "__main__":
    main()
