#!/usr/bin/env python3
"""
Aggregates, deduplicates, live-tests, and converts VOD & Live sources
into native formats for:
  1. EdNovas/e-show  (db.json / REMOTE_DB_URL: {"sites": [{"key","name","api",...}]})
  2. OuonnkiTV       (Auto-refresh Subscription: [{"id","name","url","isEnabled":true}])

Zero third-party dependencies (Python 3.9+ stdlib only).
"""

import hashlib
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DIST_DIR = os.path.join(BASE_DIR, "dist")

UPSTREAMS = {
    "smallmain_full": "https://raw.githubusercontent.com/smallmain/moontv-aggr-config/main/full.json",
    "smallmain_full18": "https://raw.githubusercontent.com/smallmain/moontv-aggr-config/main/full-plus18.json",
    "rss1126": "https://raw.githubusercontent.com/rss1126/libretv-sources/main/libretv-sources.json",
    "ziyuanzhan": "https://raw.githubusercontent.com/mylazily/ziyuanzhan/main/docs/data/online.json",
}

EXTRA_CURATED_CMS = [
    ("电影天堂CMS", "https://api.dyttcj.com/api.php/provide/vod", False, False, True),
]

PROVIDER_FAMILIES = [
    ("jyzyapi", "provider:jinying"),
    ("jinyingzy", "provider:jinying"),
    ("wujinapi", "provider:wujin"),
    ("hongniuzy", "provider:hongniu"),
    ("ffzyapi", "provider:feifan"),
    ("ffzy5", "provider:feifan"),
    ("ffzy.tv", "provider:feifan"),
    ("huyaapi", "provider:huya"),
    ("huyazy", "provider:huya"),
    ("mujiziyuan", "provider:muji"),
    ("mdzyapi", "provider:modu"),
    ("moduapi", "provider:modu"),
    ("haohuazy", "provider:haohua"),
    ("hhzyapi", "provider:haohua"),
    ("suoniapi", "provider:suoni"),
    ("suonizy", "provider:suoni"),
    ("zuidapi", "provider:zuida"),
    ("zuidazy", "provider:zuida"),
    ("guangsuapi", "provider:guangsu"),
    ("ikunzyapi", "provider:ikun"),
    ("tyyszy", "provider:tianya"),
    ("sdzyapi", "provider:shandian"),
    ("yhzy", "provider:yinghua"),
    ("apiyhzy", "provider:yinghua"),
    ("360zy", "provider:360"),
    ("subocaiji", "provider:subo"),
    ("subocj", "provider:subo"),
    ("lziapi", "provider:liangzi"),
    ("lzcaiji", "provider:liangzi"),
    ("lzzyapi", "provider:liangzi"),
    ("iqiyizyapi", "provider:iqiyi"),
    ("maotaizy", "provider:maotai"),
    ("mtzy5", "provider:maotai"),
    ("1080zyku", "provider:1080zyku"),
    ("ukuapi", "provider:uku"),
    ("bfzyapi", "provider:baofeng"),
    ("apibfzy", "provider:baofeng"),
    ("dyttzyapi", "provider:dytt"),
    ("dyttcj", "provider:dytt"),
]

MIRROR_SUBDOMAIN_RE = re.compile(r"^(?:www|api|cj|m3u8|cdn|xsd|yonghu|json02|json)\.")

LITE_COUNT = 35
MAX_WORKERS = 24
VOD_TIMEOUT = 10
LIVE_TIMEOUT = 10

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
}

ADULT_KEYWORDS = [
    "🔞", "18+", "18禁", "成人", "伦理", "福利", "AV", "麻豆", "91", "草榴",
    "森林", "奶香", "鲨鱼", "奥斯卡", "玉兔", "乐播", "老色", "番外", "大地",
    "鸡坤", "色猫", "桃花", "探探", "小鸡", "辣椒", "大奶", "丝袜", "性爱",
    "抖阴", "黄瓜", "杏吧", "色南", "百万", "滴滴", "越南", "精品资源",
    "番号", "美少女", "淫水", "香奶", "白嫖", "小湿妹", "黄AV", "JKUN",
    "155资源", "91麻豆", "老鸭", "色窝", "日日", "羞羞", "污污", "黄色", "黑料",
]

SHORTS_KEYWORDS = ["短剧", "爽剧", "微短剧", "漫剧"]
FOURK_KEYWORDS = ["4K", "4k", "蓝光"]
ANIME_KEYWORDS = ["动漫", "番剧", "二次元", "樱花", "魔都动漫"]
TV_PLATFORM_KEYWORDS = ["点播", "爱奇艺", "iqiyi", "优酷", "U酷", "360", "新浪", "虎牙", "电视", "TV", "腾讯", "芒果", "搜狐"]

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE


def fetch_json(url: str, timeout: int = 20):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, context=CTX, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def norm_url(url: str) -> str:
    if not url:
        return ""
    u = url.strip().rstrip("/")
    # Normalize scheme/host casing while preserving path
    p = urllib.parse.urlsplit(u)
    if p.scheme not in ("http", "https") or not p.netloc:
        return ""
    return urllib.parse.urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), p.query, ""))


def url_dedup_key(url: str) -> str:
    """Dedup key ignoring http vs https and trailing slash."""
    p = urllib.parse.urlsplit(url)
    return f"{p.netloc.lower()}{p.path.rstrip('/').lower()}"


def provider_group_key(url: str) -> str:
    """Canonical provider/brand key to collapse mirror domains and /from/ variants."""
    p = urllib.parse.urlsplit(url)
    host = (p.hostname or p.netloc or "").lower()
    for token, canon in PROVIDER_FAMILIES:
        if token in host:
            return canon
    stripped = host
    while True:
        nxt = MIRROR_SUBDOMAIN_RE.sub("", stripped)
        if nxt == stripped:
            break
        stripped = nxt
    return stripped or host


def dedup_working_by_provider(records: list) -> tuple:
    """Keep the single highest-ranked endpoint per provider/brand."""
    seen = set()
    kept = []
    dropped = 0
    for rec in records:
        gk = provider_group_key(rec["url"])
        if gk in seen:
            dropped += 1
            continue
        seen.add(gk)
        kept.append(rec)
    return kept, dropped


def is_fresh_record(rec: dict, max_age_days: int = 90) -> bool:
    raw_time = (rec.get("latest_time") or "").strip()
    if not raw_time:
        return True
    date_part = raw_time[:10]
    try:
        dt = datetime.strptime(date_part, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - dt).days
        return age <= max_age_days
    except Exception:
        return True


def clean_name(name: str) -> str:
    s = (name or "").strip()
    # Strip decorative leading emojis/prefixes for consistent category tagging
    s = re.sub(r"^[🎬📺🔥⚡🔞📱🎌✨🔅🎞️🍿🌟💎\ufe0f\s\-•·]+", "", s).strip()
    s = re.sub(r"[\-]+$", "", s).strip()
    return s or (name or "").strip()


def format_display_name(rec: dict) -> str:
    base = clean_name(rec.get("name", ""))
    if rec.get("is_adult"):
        return f"🔞 {base}"
    if rec.get("is_shorts"):
        return f"📱 {base}"
    if any(k in base for k in FOURK_KEYWORDS):
        return f"💎 {base}"
    if rec.get("is_anime") or any(k.lower() in base.lower() for k in ANIME_KEYWORDS):
        return f"🎌 {base}"
    if rec.get("no_ad") or any(k in base for k in ["无广", "无水印", "纯净", "极品"]):
        return f"✨ {base}"
    if any(k.lower() in base.lower() for k in TV_PLATFORM_KEYWORDS):
        return f"📺 {base}"
    return f"🎬 {base}"


def make_stable_key(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    host = re.sub(r"[^a-z0-9]+", "_", p.netloc.lower()).strip("_")
    h = hashlib.md5(url.encode("utf-8")).hexdigest()[:6]
    return f"{host}_{h}"


def is_adult_text(text: str) -> bool:
    t = (text or "").upper()
    return any(k.upper() in t for k in ADULT_KEYWORDS)


def is_shorts_text(text: str) -> bool:
    t = text or ""
    return any(k in t for k in SHORTS_KEYWORDS)


def collect_sources():
    """Fetch all upstream repositories and merge metadata by deduplicated API URL."""
    merged = {}  # dedup_key -> record
    live_candidates = []
    upstream_status = {}

    def upsert(raw_url: str, name: str, source_tag: str, is_adult: bool = False,
               is_shorts: bool = False, no_ad: bool = False, detail: str = ""):
        u = norm_url(raw_url)
        if not u:
            return
        dk = url_dedup_key(u)
        cname = clean_name(name)
        adult = is_adult or is_adult_text(name)
        shorts = (not adult) and (is_shorts or is_shorts_text(name))

        if dk not in merged:
            merged[dk] = {
                "url": u,
                "name": cname or dk,
                "detail": detail,
                "is_adult": adult,
                "is_shorts": shorts,
                "no_ad": no_ad,
                "upstreams": [source_tag],
            }
        else:
            rec = merged[dk]
            # Prefer https over http
            if u.startswith("https://") and rec["url"].startswith("http://"):
                rec["url"] = u
            rec["is_adult"] = rec["is_adult"] or adult
            rec["is_shorts"] = (not rec["is_adult"]) and (rec["is_shorts"] or shorts)
            rec["no_ad"] = rec["no_ad"] or no_ad
            if source_tag not in rec["upstreams"]:
                rec["upstreams"].append(source_tag)
            if not rec["detail"] and detail:
                rec["detail"] = detail

    # 1. smallmain full.json (SFW)
    sfw_dks = set()
    try:
        d = fetch_json(UPSTREAMS["smallmain_full"])
        cnt = 0
        for k, v in (d.get("api_site") or {}).items():
            api = v.get("api", "")
            if api:
                upsert(api, v.get("name", k), "smallmain_full", is_adult=False, detail=v.get("detail", ""))
                sfw_dks.add(url_dedup_key(norm_url(api)))
                cnt += 1
        upstream_status["smallmain_full"] = {"ok": True, "count": cnt}
    except Exception as e:
        upstream_status["smallmain_full"] = {"ok": False, "error": str(e)}

    # 2. smallmain full-plus18.json (extract 18+ additions)
    try:
        d = fetch_json(UPSTREAMS["smallmain_full18"])
        cnt = 0
        for k, v in (d.get("api_site") or {}).items():
            api = v.get("api", "")
            if api:
                dk = url_dedup_key(norm_url(api))
                is_18 = dk not in sfw_dks
                upsert(api, v.get("name", k), "smallmain_full18", is_adult=is_18, detail=v.get("detail", ""))
                cnt += 1
        upstream_status["smallmain_full18"] = {"ok": True, "count": cnt}
    except Exception as e:
        upstream_status["smallmain_full18"] = {"ok": False, "error": str(e)}

    # 3. rss1126 libretv-sources.json (VOD + Shorts + Live M3U)
    try:
        d = fetch_json(UPSTREAMS["rss1126"])
        cnt = 0
        for s in d.get("sources") or []:
            api = s.get("url", "")
            if api:
                upsert(
                    api,
                    s.get("name", ""),
                    "rss1126",
                    is_adult=bool(s.get("isAdult", False)),
                    is_shorts=is_shorts_text(s.get("name", "")),
                    detail=s.get("detail", ""),
                )
                cnt += 1
        for ls in d.get("liveSources") or []:
            if ls.get("url"):
                live_candidates.append({"name": ls.get("name", ""), "url": ls["url"].strip()})
        upstream_status["rss1126"] = {"ok": True, "count": cnt, "live": len(live_candidates)}
    except Exception as e:
        upstream_status["rss1126"] = {"ok": False, "error": str(e)}

    # 4. mylazily/ziyuanzhan online.json (exclusive sources + no-ad tags)
    try:
        d = fetch_json(UPSTREAMS["ziyuanzhan"])
        cnt = 0
        for s in d.get("data") or []:
            api = s.get("api", "")
            if api:
                tags_str = " ".join(s.get("tags") or []) + " " + (s.get("description") or "")
                no_ad = any(w in tags_str for w in ["无广告", "无水印", "纯净"])
                adult = is_adult_text(s.get("name", "") + " " + tags_str)
                shorts = is_shorts_text(s.get("name", "") + " " + tags_str)
                upsert(api, s.get("name", ""), "ziyuanzhan", is_adult=adult, is_shorts=shorts, no_ad=no_ad, detail=s.get("link", ""))
                cnt += 1
        upstream_status["ziyuanzhan"] = {"ok": True, "count": cnt}
    except Exception as e:
        upstream_status["ziyuanzhan"] = {"ok": False, "error": str(e)}

    # 5. Curated verified live CMS seeds
    curated_cnt = 0
    for name, api, is_adult, is_shorts, no_ad in EXTRA_CURATED_CMS:
        upsert(api, name, "curated", is_adult=is_adult, is_shorts=is_shorts, no_ad=no_ad)
        curated_cnt += 1
    upstream_status["curated"] = {"ok": True, "count": curated_cnt}

    return list(merged.values()), live_candidates, upstream_status


def test_vod(rec: dict) -> dict:
    url = rec["url"]
    sep = "&" if "?" in url else "?"
    test_url = f"{url}{sep}ac=videolist&pg=1"
    t0 = time.time()
    out = dict(rec)
    out.update({
        "ok": False,
        "latency_ms": None,
        "total": 0,
        "has_m3u8": False,
        "latest_time": "",
        "error": None,
    })
    try:
        req = urllib.request.Request(test_url, headers=HEADERS)
        with urllib.request.urlopen(req, context=CTX, timeout=VOD_TIMEOUT) as resp:
            body = resp.read(5_000_000).decode("utf-8", errors="replace")
            out["latency_ms"] = round((time.time() - t0) * 1000)
            s = body.lstrip()
            if not s.startswith("{"):
                out["error"] = "xml_or_html"
                return out
            data = json.loads(body)
            items = data.get("list") or []
            if not isinstance(items, list) or len(items) == 0:
                out["error"] = "empty_list"
                return out
            out["ok"] = True
            try:
                out["total"] = int(data.get("total", 0))
            except Exception:
                out["total"] = len(items)
            times = [str(it.get("vod_time", "")) for it in items if it.get("vod_time")]
            out["latest_time"] = max(times) if times else ""
            out["has_m3u8"] = any(".m3u8" in str(it.get("vod_play_url", "")).lower() for it in items)
            # Detect shorts-focused and anime-focused sites by item types/names
            if not out["is_adult"]:
                sample = items[:10]
                if sample:
                    if not out["is_shorts"]:
                        short_hits = sum(
                            1 for it in sample
                            if any(k in str(it.get("type_name", "")) or k in str(it.get("vod_name", "")) for k in ("短剧", "漫剧"))
                        )
                        if short_hits / len(sample) >= 0.8:
                            out["is_shorts"] = True
                    anime_hits = sum(
                        1 for it in sample
                        if any(k in str(it.get("type_name", "")) for k in ["动漫", "番剧", "动画"])
                    )
                    if anime_hits / len(sample) >= 0.9:
                        out["is_anime"] = True
    except urllib.error.HTTPError as e:
        out["latency_ms"] = round((time.time() - t0) * 1000)
        out["error"] = f"HTTP_{e.code}"
    except Exception as e:
        out["latency_ms"] = round((time.time() - t0) * 1000)
        out["error"] = type(e).__name__
    return out


def test_live(item: dict) -> dict:
    url = item["url"]
    t0 = time.time()
    out = {"name": item["name"], "url": url, "ok": False, "channels": 0, "latency_ms": None, "error": None}
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, context=CTX, timeout=LIVE_TIMEOUT) as resp:
            body = resp.read(3_000_000).decode("utf-8", errors="replace")
            out["latency_ms"] = round((time.time() - t0) * 1000)
            if "#EXTM3U" in body[:500] or "#EXTINF" in body[:2000]:
                out["ok"] = True
                out["channels"] = body.count("#EXTINF")
            else:
                out["error"] = "not_m3u"
    except Exception as e:
        out["latency_ms"] = round((time.time() - t0) * 1000)
        out["error"] = type(e).__name__
    return out


def quality_sort_key(rec: dict):
    """Lower tuple = higher priority."""
    now_ym = datetime.now(timezone.utc).strftime("%Y-%m")
    is_fresh = 0 if (rec.get("latest_time") or "").startswith(now_ym) else 1
    has_m3u8 = 0 if rec.get("has_m3u8") else 1
    is_https = 0 if (rec.get("url") or "").startswith("https://") else 1
    no_ad = 0 if rec.get("no_ad") else 1
    # Prefer sources endorsed by multiple upstreams
    multi_src = 0 if len(rec.get("upstreams") or []) >= 2 else 1
    lat = rec.get("latency_ms") if rec.get("latency_ms") is not None else 99999
    return (has_m3u8, is_fresh, is_https, no_ad, multi_src, lat)


def to_eshow_db(records: list) -> dict:
    sites = []
    seen_keys = set()
    for r in records:
        key = make_stable_key(r["url"])
        while key in seen_keys:
            key += "_2"
        seen_keys.add(key)
        entry = {
            "key": key,
            "name": format_display_name(r),
            "api": r["url"],
        }
        if r.get("no_ad"):
            entry["ad_tier"] = "noburn"
        sites.append(entry)
    return {"sites": sites}


def to_ouonnki_sub(records: list) -> list:
    items = []
    seen_ids = set()
    for r in records:
        sid = make_stable_key(r["url"])
        while sid in seen_ids:
            sid += "_2"
        seen_ids.add(sid)
        items.append({
            "id": sid,
            "name": format_display_name(r),
            "url": r["url"],
            "isEnabled": True,
        })
    return items


def write_json(path: str, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def main():
    print("Fetching upstream source repositories...")
    candidates, live_candidates, upstream_status = collect_sources()
    print(f"Collected {len(candidates)} unique VOD endpoints, {len(live_candidates)} live M3U candidates.")

    tested = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futs = [ex.submit(test_vod, c) for c in candidates]
        for f in as_completed(futs):
            tested.append(f.result())

    working = [r for r in tested if r["ok"]]
    failed = [r for r in tested if not r["ok"]]

    # Guardrail: don't overwrite dist/ if almost everything failed (e.g., transient network outage)
    if len(working) < 10:
        print(f"ERROR: Only {len(working)} working sources found — aborting to protect existing dist/.", file=sys.stderr)
        sys.exit(1)

    sfw_candidates = [
        r for r in working
        if not r["is_adult"] and r.get("has_m3u8") and is_fresh_record(r, 90)
    ]
    sfw_movies_raw = sorted([r for r in sfw_candidates if not r["is_shorts"]], key=quality_sort_key)
    shorts_raw = sorted([r for r in sfw_candidates if r["is_shorts"]], key=quality_sort_key)
    adult_raw = sorted([r for r in working if r["is_adult"]], key=quality_sort_key)

    sfw_movies, dropped_movies = dedup_working_by_provider(sfw_movies_raw)
    shorts, dropped_shorts = dedup_working_by_provider(shorts_raw)
    adult, dropped_adult = dedup_working_by_provider(adult_raw)
    deduped_mirrors_dropped = dropped_movies + dropped_shorts + dropped_adult

    # Full SFW includes general VOD + shorts; lite is top N fastest high-quality general VOD
    sfw_full = sfw_movies + shorts
    sfw_lite = sfw_movies[:LITE_COUNT]
    full_plus18 = sfw_full + adult

    # Test Live M3U
    live_tested = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(test_live, c) for c in live_candidates]
        for f in as_completed(futs):
            live_tested.append(f.result())
    live_ok = sorted([x for x in live_tested if x["ok"]], key=lambda x: x["latency_ms"] or 99999)

    # Write e-show outputs
    write_json(os.path.join(DIST_DIR, "eshow-lite.json"), to_eshow_db(sfw_lite))
    write_json(os.path.join(DIST_DIR, "eshow-full.json"), to_eshow_db(sfw_full))
    write_json(os.path.join(DIST_DIR, "eshow-full-plus18.json"), to_eshow_db(full_plus18))
    write_json(os.path.join(DIST_DIR, "eshow-shorts.json"), to_eshow_db(shorts))
    write_json(os.path.join(DIST_DIR, "eshow-adult.json"), to_eshow_db(adult))

    # Write OUONNKI TV outputs (native auto-refresh subscription bare array)
    write_json(os.path.join(DIST_DIR, "ouonnki-lite.json"), to_ouonnki_sub(sfw_lite))
    write_json(os.path.join(DIST_DIR, "ouonnki-full.json"), to_ouonnki_sub(sfw_full))
    write_json(os.path.join(DIST_DIR, "ouonnki-full-plus18.json"), to_ouonnki_sub(full_plus18))
    write_json(os.path.join(DIST_DIR, "ouonnki-shorts.json"), to_ouonnki_sub(shorts))
    write_json(os.path.join(DIST_DIR, "ouonnki-adult.json"), to_ouonnki_sub(adult))

    # Write Live M3U list
    write_json(os.path.join(DIST_DIR, "live-sources.json"), live_ok)

    # Write report
    report = {
        "updated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "upstreams": upstream_status,
        "stats": {
            "total_tested": len(tested),
            "working": len(working),
            "failed": len(failed),
            "deduped_mirrors_dropped": deduped_mirrors_dropped,
            "sfw_lite": len(sfw_lite),
            "sfw_movies": len(sfw_movies),
            "shorts": len(shorts),
            "sfw_full": len(sfw_full),
            "adult": len(adult),
            "full_plus18": len(full_plus18),
            "live_ok": len(live_ok),
        },
        "top_10_fastest_sfw": [
            {"name": r["name"], "url": r["url"], "latency_ms": r["latency_ms"], "no_ad": r["no_ad"], "total": r["total"]}
            for r in sfw_movies[:10]
        ],
        "failed_endpoints": [
            {"name": r["name"], "url": r["url"], "error": r["error"], "upstreams": r["upstreams"]}
            for r in failed
        ],
    }
    write_json(os.path.join(DIST_DIR, "report.json"), report)

    print("\n=== SYNC COMPLETE ===")
    for k, v in report["stats"].items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
