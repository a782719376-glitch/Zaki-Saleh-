#!/usr/bin/env python3
import os
import json
import time
import glob
import requests
import websocket
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    from deep_translator import GoogleTranslator
    HAS_TRANSLATOR = True
except Exception:
    HAS_TRANSLATOR = False

START_TIME = time.time()
MAX_PART_BYTES = 85 * 1024 * 1024
DOWNLOAD_DIR = "download"
SEARCH_DIR = "download/search"
CACHE_FILE = ".cache_translations.json"

CORE_SOURCES = [
    ("F-Droid Main", "https://f-droid.org/repo", 10),
    ("IzzyOnDroid", "https://apt.izzysoft.de/fdroid/repo", 9),
    ("Guardian Project", "https://guardianproject.info/fdroid/repo", 8),
    ("Kali NetHunter", "https://store.nethunter.com/repo", 8),
    ("DivestOS Official", "https://divestos.org/fdroid/official", 8),
    ("CalyxOS Repo", "https://calyxos.gitlab.io/calyx-fdroid-repo/fdroid/repo", 8),
    ("microG Repo", "https://microg.org/fdroid/repo", 8),
    ("KDE Android", "https://cdn.kde.org/android/stable-releases/fdroid/repo", 8),
    ("LibRetro RetroArch", "https://fdroid.libretro.com/repo", 8),
    ("F-Droid Archive", "https://f-droid.org/archive", 2),
]

OBTAINIUM_PACKS = [
    ("Obtainium Crowdsourced", "https://apps.obtainium.imranr.dev/data.json"),
    ("ObtainX Mega Pack", "https://raw.githubusercontent.com/stephenhj-dev/ObtainX-Complete-App-Repository/main/obtainium-mega-pack.json"),
    ("Obtainium Emulation Pack", "https://raw.githubusercontent.com/RJNY/Obtainium-Emulation-Pack/main/obtainium-emulation-pack-latest.json"),
]

session = requests.Session()
session.headers.update({"User-Agent": "SivanStore-CatalogBuilder/2.0"})


def pick_loc(loc_dict, keys):
    if isinstance(loc_dict, str):
        return loc_dict.strip()
    if not isinstance(loc_dict, dict):
        return ""
    for k in keys:
        if loc_dict.get(k):
            return str(loc_dict[k]).strip()
    for v in loc_dict.values():
        if v:
            return str(v).strip()
    return ""


def fetch_fdroid_repo(name, base_url, priority):
    apps = {}
    base = base_url.rstrip("/")
    for idx_file in ("index-v2.json", "index-v1.json"):
        try:
            r = session.get(f"{base}/{idx_file}", timeout=45)
            if r.status_code != 200:
                continue
            data = r.json()
            if idx_file == "index-v2.json" and "packages" in data:
                for pkg, pdata in data["packages"].items():
                    meta = pdata.get("metadata", {})
                    vers = pdata.get("versions") or {}
                    if not vers:
                        continue
                    en_name = pick_loc(meta.get("name"), ["en-US", "en"]) or pkg
                    en_sum = pick_loc(meta.get("summary"), ["en-US", "en"])
                    en_desc = pick_loc(meta.get("description"), ["en-US", "en"])
                    ar_sum = pick_loc(meta.get("summary"), ["ar", "ar-SA", "ar-EG"])
                    es_sum = pick_loc(meta.get("summary"), ["es", "es-ES", "es-419"])
                    zh_sum = pick_loc(meta.get("summary"), ["zh-CN", "zh-Hans", "zh", "zh-TW"])
                    cats = meta.get("categories") or ["Other"]
                    icon_obj = meta.get("icon") or {}
                    icon_path = ""
                    if isinstance(icon_obj, dict):
                        for v in icon_obj.values():
                            if isinstance(v, dict) and v.get("name"):
                                icon_path = f"{base}/{v['name'].lstrip('/')}"
                                break
                    apps[pkg] = {
                        "packageName": pkg,
                        "source": name,
                        "priority": priority,
                        "metadata": meta,
                        "versions": vers,
                        "categories": cats,
                        "iconUrl": icon_path,
                        "i18n": {
                            "en": {"name": en_name, "summary": en_sum or en_desc[:180]},
                            "ar": {"name": pick_loc(meta.get("name"), ["ar"]) or en_name, "summary": ar_sum},
                            "es": {"name": pick_loc(meta.get("name"), ["es", "es-ES"]) or en_name, "summary": es_sum},
                            "zh": {"name": pick_loc(meta.get("name"), ["zh-CN", "zh"]) or en_name, "summary": zh_sum},
                        },
                    }
                return name, apps
            elif "apps" in data:
                pkgs = data.get("packages", {})
                for a in data["apps"]:
                    pkg = a.get("packageName")
                    pvers = pkgs.get(pkg, [])
                    if not pkg or not pvers:
                        continue
                    en_name = a.get("name") or pkg
                    en_sum = a.get("summary") or ""
                    v0 = pvers[0]
                    apk_name = v0.get("apkName", "")
                    if not apk_name:
                        continue
                    vers_v2 = {
                        str(v0.get("versionCode", 1)): {
                            "added": v0.get("added", 0),
                            "file": {"name": f"/{apk_name.lstrip('/')}", "sha256": v0.get("hash", ""), "size": v0.get("size", 0)},
                            "manifest": {"versionName": v0.get("versionName", "1.0"), "versionCode": v0.get("versionCode", 1)},
                        }
                    }
                    meta_v2 = {
                        "name": {"en-US": en_name},
                        "summary": {"en-US": en_sum},
                        "categories": a.get("categories") or ["Other"],
                        "license": a.get("license", ""),
                    }
                    apps[pkg] = {
                        "packageName": pkg,
                        "source": name,
                        "priority": priority,
                        "metadata": meta_v2,
                        "versions": vers_v2,
                        "categories": meta_v2["categories"],
                        "iconUrl": f"{base}/icons/{a.get('icon','')}" if a.get("icon") else "",
                        "i18n": {
                            "en": {"name": en_name, "summary": en_sum},
                            "ar": {"name": en_name, "summary": ""},
                            "es": {"name": en_name, "summary": ""},
                            "zh": {"name": en_name, "summary": ""},
                        },
                    }
                return name, apps
        except Exception:
            continue
    return name, apps


def fetch_extra_droidify_repos():
    extra = []
    try:
        r = session.get(
            "https://raw.githubusercontent.com/userkilled/FDroid-List-Repository/main/droidify_repos.json",
            timeout=25
        )
        if r.status_code == 200:
            known = {u.rstrip("/") for _, u, _ in CORE_SOURCES}
            data = r.json()
            items = data.get("repositories", data) if isinstance(data, dict) else data
            for item in items:
                u = (item.get("address") or item.get("url") or "").strip().rstrip("/")
                n = (item.get("name") or u).strip()
                if u.startswith("https://") and u not in known:
                    known.add(u)
                    extra.append((n, u, 5))
                if len(extra) >= 90:
                    break
    except Exception:
        pass
    return extra


def fetch_obtainium_packs():
    packs_apps = {}
    for pname, url in OBTAINIUM_PACKS:
        try:
            r = session.get(url, timeout=20)
            if r.status_code != 200:
                continue
            data = r.json()
            items = data.get("apps", data) if isinstance(data, dict) else data
            if not isinstance(items, list):
                continue
            for item in items:
                pkg = item.get("id") or item.get("packageName")
                if not pkg:
                    continue
                name = item.get("name") or pkg
                cats = item.get("categories") or ["Obtainium"]
                packs_apps[pkg] = {
                    "packageName": pkg,
                    "source": pname,
                    "priority": 4,
                    "metadata": {
                        "name": {"en-US": name},
                        "summary": {"en-US": item.get("description") or f"Direct release from {item.get('url','')}"},
                        "categories": cats,
                        "webSite": item.get("url", ""),
                    },
                    "versions": {},
                    "categories": cats,
                    "iconUrl": "",
                    "i18n": {
                        "en": {"name": name, "summary": (item.get("description") or "")[:180]},
                        "ar": {"name": name, "summary": ""},
                        "es": {"name": name, "summary": ""},
                        "zh": {"name": name, "summary": ""},
                    },
                }
        except Exception:
            continue
    return packs_apps


def fetch_zapstore_nostr(relay_url="wss://relay.zapstore.dev"):
    apps, releases, assets = {}, {}, {}

    def query_kind(kind, limit=500, max_pages=15):
        events = []
        until = int(time.time()) + 60
        try:
            ws = websocket.create_connection(relay_url, timeout=20)
        except Exception:
            return events
        try:
            for p in range(max_pages):
                sub_id = f"sivan_{kind}_{p}"
                ws.send(json.dumps(["REQ", sub_id, {"kinds": [kind], "limit": limit, "until": until}]))
                batch = []
                while True:
                    msg = json.loads(ws.recv())
                    if msg[0] == "EVENT" and len(msg) >= 3:
                        batch.append(msg[2])
                    elif msg[0] == "EOSE":
                        break
                ws.send(json.dumps(["CLOSE", sub_id]))
                if not batch:
                    break
                events.extend(batch)
                oldest = min(ev.get("created_at", until) for ev in batch)
                if len(batch) < limit or oldest >= until:
                    break
                until = oldest - 1
        except Exception:
            pass
        finally:
            ws.close()
        return events

    for ev in query_kind(3063):
        tags = {t[0]: t[1] for t in ev.get("tags", []) if len(t) >= 2}
        assets[ev["id"]] = {
            "url": tags.get("url", ""),
            "sha256": tags.get("x", ""),
            "size": int(tags.get("size", 0) or 0),
        }

    for ev in query_kind(30063):
        tags = ev.get("tags", [])
        d_tag = next((t[1] for t in tags if len(t) >= 2 and t[0] == "d"), "")
        pkg = d_tag.split("@")[0] if "@" in d_tag else d_tag
        ver = d_tag.split("@")[1] if "@" in d_tag else "1.0"
        e_id = next((t[1] for t in tags if len(t) >= 2 and t[0] == "e"), "")
        if pkg and e_id in assets and pkg not in releases:
            releases[pkg] = (ver, assets[e_id], ev.get("created_at", 0))

    for ev in query_kind(32267):
        tmap, cats = {}, []
        for t in ev.get("tags", []):
            if len(t) >= 2:
                if t[0] == "t":
                    cats.append(t[1])
                else:
                    tmap[t[0]] = t[1]
        pkg = tmap.get("d", "")
        if not pkg:
            continue
        name = tmap.get("name") or pkg
        summary = tmap.get("summary") or (ev.get("content") or "")[:180]
        vers_v2 = {}
        if pkg in releases:
            ver_name, asset, ts = releases[pkg]
            vers_v2[str(ts)] = {
                "added": ts * 1000,
                "file": {"name": asset["url"], "sha256": asset["sha256"], "size": asset["size"]},
                "manifest": {"versionName": ver_name, "versionCode": ts},
            }
        apps[pkg] = {
            "packageName": pkg,
            "source": "Zapstore (Nostr)",
            "priority": 7,
            "metadata": {"name": {"en-US": name}, "summary": {"en-US": summary}, "categories": cats or ["Zapstore"]},
            "versions": vers_v2,
            "categories": cats or ["Zapstore"],
            "iconUrl": tmap.get("icon") or "",
            "i18n": {
                "en": {"name": name, "summary": summary},
                "ar": {"name": name, "summary": ""},
                "es": {"name": name, "summary": ""},
                "zh": {"name": name, "summary": ""},
            },
        }
    return apps


def batch_translate(texts, target_lang, cache):
    if not HAS_TRANSLATOR or not texts:
        return {}
    results = {}
    missing = [t for t in texts if t and f"{target_lang}:{t}" not in cache]
    translator = GoogleTranslator(source="auto", target=target_lang)
    batch_size = 20
    for i in range(0, len(missing), batch_size):
        if time.time() - START_TIME > 900:
            break
        chunk = missing[i:i + batch_size]
        joined = "\n|||\n".join(t.replace("\n", " ")[:160] for t in chunk)
        try:
            translated = translator.translate(joined)
            parts = [p.strip() for p in translated.split("|||")]
            if len(parts) == len(chunk):
                for orig, tr in zip(chunk, parts):
                    cache[f"{target_lang}:{orig}"] = tr
            else:
                for orig in chunk:
                    cache[f"{target_lang}:{orig}"] = orig
        except Exception:
            for orig in chunk:
                cache[f"{target_lang}:{orig}"] = orig
    for t in texts:
        results[t] = cache.get(f"{target_lang}:{t}", t)
    return results


def translate_catalog(merged):
    cache = {}
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                cache = json.load(f)
        except Exception:
            cache = {}

    need_ar, need_es, need_zh = [], [], []
    for a in merged.values():
        en_s = a["i18n"]["en"]["summary"]
        if not en_s:
            continue
        if not a["i18n"]["ar"]["summary"]:
            need_ar.append(en_s)
        if not a["i18n"]["es"]["summary"]:
            need_es.append(en_s)
        if not a["i18n"]["zh"]["summary"]:
            need_zh.append(en_s)

    need_ar = list(dict.fromkeys(need_ar))[:3500]
    need_es = list(dict.fromkeys(need_es))[:3500]
    need_zh = list(dict.fromkeys(need_zh))[:3500]

    ar_map = batch_translate(need_ar, "ar", cache)
    es_map = batch_translate(need_es, "es", cache)
    zh_map = batch_translate(need_zh, "zh-CN", cache)

    for a in merged.values():
        en_s = a["i18n"]["en"]["summary"]
        if not en_s:
            continue
        if not a["i18n"]["ar"]["summary"]:
            a["i18n"]["ar"]["summary"] = ar_map.get(en_s, "")
        if not a["i18n"]["es"]["summary"]:
            a["i18n"]["es"]["summary"] = es_map.get(en_s, "")
        if not a["i18n"]["zh"]["summary"]:
            a["i18n"]["zh"]["summary"] = zh_map.get(en_s, "")

        meta = a["metadata"]
        if not isinstance(meta.get("summary"), dict):
            meta["summary"] = {"en-US": en_s}
        if a["i18n"]["ar"]["summary"]:
            meta["summary"]["ar"] = a["i18n"]["ar"]["summary"]
        if a["i18n"]["es"]["summary"]:
            meta["summary"]["es"] = a["i18n"]["es"]["summary"]
        if a["i18n"]["zh"]["summary"]:
            meta["summary"]["zh-CN"] = a["i18n"]["zh"]["summary"]

    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False)
    except Exception:
        pass


def export_split_fdroid_v2(merged):
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    os.makedirs(SEARCH_DIR, exist_ok=True)
    for old in glob.glob(f"{DOWNLOAD_DIR}/*.json") + glob.glob(f"{SEARCH_DIR}/*.json"):
        os.remove(old)

    header = {
        "repo": {
            "name": {"en-US": "Sivan Unified Clean Store", "ar": "متجر سيفان الموحد النظيف"},
            "description": {"en-US": "Deduplicated multi-source Android index"},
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
        search_items.append({
            "id": pkg,
            "n": a["i18n"]["en"]["name"],
            "ar": a["i18n"]["ar"]["summary"],
            "en": a["i18n"]["en"]["summary"],
            "es": a["i18n"]["es"]["summary"],
            "zh": a["i18n"]["zh"]["summary"],
            "c": a["categories"],
            "s": a["source"],
            "i": a["iconUrl"],
        })
    for i in range(0, len(search_items), 2500):
        sidx = (i // 2500) + 1
        with open(f"{SEARCH_DIR}/search_part{sidx}.json", "w", encoding="utf-8") as f:
            json.dump(search_items[i:i + 2500], f, ensure_ascii=False)

    return exported_files


def write_report(merged, raw_total, dupes_removed, source_counts, exported_files):
    cat_counts = {}
    ar_cov = es_cov = zh_cov = 0
    for a in merged.values():
        for c in (a.get("categories") or ["Other"]):
            cat_counts[c] = cat_counts.get(c, 0) + 1
        if a["i18n"]["ar"]["summary"]:
            ar_cov += 1
        if a["i18n"]["es"]["summary"]:
            es_cov += 1
        if a["i18n"]["zh"]["summary"]:
            zh_cov += 1

    top_cats = sorted(cat_counts.items(), key=lambda x: x[1], reverse=True)[:20]
    top_sources = sorted(source_counts.items(), key=lambda x: x[1], reverse=True)[:25]

    lines = [
        "# Sivan Unified Android Catalog — تقرير الفهرس الموحد",
        "",
        f"- **آخر تحديث:** `{time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())}`",
        f"- **إجمالي التطبيقات قبل حذف التكرار:** **{raw_total:,}**",
        f"- **التطبيقات المكررة المحذوفة:** **{dupes_removed:,}**",
        f"- **إجمالي التطبيقات الفريدة الصافية:** **{len(merged):,}**",
        f"- **تغطية الترجمة:** العربية (`{ar_cov:,}`) | الإنجليزية (`{len(merged):,}`) | الإسبانية (`{es_cov:,}`) | الصينية (`{zh_cov:,}`)",
        "",
        "## ملفات التحميل المباشر (`download/` - صيغة F-Droid v2 غير مضغوطة <= 85 MB)",
        "| الملف | عدد التطبيقات | الحجم (MB) |",
        "| :--- | ---: | ---: |",
    ]
    for fname, cnt, sz in exported_files:
        lines.append(f"| [{os.path.basename(fname)}](./{fname}) | {cnt:,} | {sz / (1024*1024):.2f} MB |")

    lines += [
        "",
        "## إحصائيات التصنيفات (أعلى 20 تصنيفاً)",
        "| التصنيف | عدد التطبيقات |",
        "| :--- | ---: |",
    ]
    for c, cnt in top_cats:
        lines.append(f"| {c} | {cnt:,} |")

    lines += [
        "",
        "## إحصائيات المصادر والمستودعات (أعلى 25 مصدراً)",
        "| المصدر | عدد التطبيقات المسحوبة |",
        "| :--- | ---: |",
    ]
    for s, cnt in top_sources:
        lines.append(f"| {s} | {cnt:,} |")

    with open("README.md", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    all_repos = list(CORE_SOURCES) + fetch_extra_droidify_repos()
    merged = {}
    source_counts = {}
    raw_total = 0
    dupes_removed = 0

    with ThreadPoolExecutor(max_workers=16) as ex:
        futures = [ex.submit(fetch_fdroid_repo, n, u, p) for n, u, p in all_repos]
        for fut in as_completed(futures):
            name, apps = fut.result()
            if not apps:
                continue
            source_counts[name] = len(apps)
            raw_total += len(apps)
            for pkg, app in apps.items():
                if pkg not in merged:
                    merged[pkg] = app
                else:
                    dupes_removed += 1
                    if app["priority"] > merged[pkg]["priority"]:
                        merged[pkg] = app

    obt_apps = fetch_obtainium_packs()
    if obt_apps:
        source_counts["Obtainium Packs"] = len(obt_apps)
        raw_total += len(obt_apps)
        for pkg, app in obt_apps.items():
            if pkg not in merged:
                merged[pkg] = app
            else:
                dupes_removed += 1

    zap_apps = fetch_zapstore_nostr()
    if zap_apps:
        source_counts["Zapstore (Nostr)"] = len(zap_apps)
        raw_total += len(zap_apps)
        for pkg, app in zap_apps.items():
            if pkg not in merged:
                merged[pkg] = app
            else:
                dupes_removed += 1

    translate_catalog(merged)
    exported_files = export_split_fdroid_v2(merged)
    write_report(merged, raw_total, dupes_removed, source_counts, exported_files)
    print(f"Finished in {time.time()-START_TIME:.1f}s | Unique: {len(merged)} | Dupes removed: {dupes_removed}")


if __name__ == "__main__":
    main()
