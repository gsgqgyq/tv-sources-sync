#!/usr/bin/env python3
"""
Pure upstream aggregation, host/URL deduplication, classification, and format
conversion for VOD & Live sources.

Design principles:
  - Zero third-party CMS HTTP probing (upstreams already maintain health checks).
  - Zero cross-domain mirror collapsing: distinct mirror domains are preserved
    for resilience/anti-blocking; only exact URL duplicates and same-host
    scheme/www/path variants (e.g. http vs https, /from/xxx, /at/json) are merged.
  - Zero hardcoded ad-tier/profile overrides (lets EdNovas/e-show use its own
    up-to-date built-in lib/site-profiles/profiles.json).
  - 100% deterministic ordering based on independent upstream consensus.

Outputs:
  1. EdNovas/e-show  ({"sites": [{"key","name","api"}]})
  2. OuonnkiTV       ([{"id","name","url","isEnabled":true}])
  3. Live M3U list   (dist/live-sources.json)
  4. Merge report    (dist/report.json)

Zero third-party dependencies (Python 3.9+ stdlib only).
"""

import json
import os
import re
import ssl
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DIST_DIR = os.path.join(BASE_DIR, "dist")

UPSTREAMS = {
    "smallmain_full": "https://raw.githubusercontent.com/smallmain/moontv-aggr-config/main/full.json",
    "smallmain_full18": "https://raw.githubusercontent.com/smallmain/moontv-aggr-config/main/full-plus18.json",
    "rss1126": "https://raw.githubusercontent.com/rss1126/libretv-sources/main/libretv-sources.json",
    "ziyuanzhan": "https://raw.githubusercontent.com/mylazily/ziyuanzhan/main/docs/data/online.json",
}

# Logical upstream repository ownership (smallmain_full + smallmain_full18 count as 1 repo)
UPSTREAM_REPO = {
    "smallmain_full": "smallmain",
    "smallmain_full18": "smallmain",
    "rss1126": "rss1126",
    "ziyuanzhan": "ziyuanzhan",
}

# Known adult hosts that occasionally appear in SFW upstream lists or lack adult tags upstream
KNOWN_ADULT_HOSTS = {
    "dadiapi.com",
    "hsckzy888.com",
    "hsckzy.xyz",
    "xxavs.com",
    "xxibaozyw.com",
    "xiangjiaozyw.com",
}

# Known shorts-focused hosts (static classification without live probing)
KNOWN_SHORTS_HOSTS = {
    "jipinvip1.com",
}

# Strict adult keywords matched ONLY against site name and explicit tags (never long descriptions)
ADULT_NAME_KEYWORDS = [
    "🔞", "18+", "18禁", "成人", "伦理", "福利", "麻豆", "草榴",
    "森林资源", "奶香", "鲨鱼资源", "奥斯卡", "玉兔", "乐播", "老色", "大地资源",
    "鸡坤", "色猫", "桃花资源", "探探", "小鸡资源", "辣椒资源", "大奶", "大X子",
    "丝袜", "性爱", "抖阴", "黄瓜", "杏吧", "色南", "滴滴资源", "越南资源",
    "精品X", "番号", "美少女", "淫水", "X水机", "香奶", "香X儿", "白嫖",
    "小湿妹", "湿乐园", "黄AV", "搜AV", "JKUN", "155资源", "91麻豆",
    "老鸭", "色窝", "日日", "羞羞", "污污", "黄色", "黑料", "细胞网", "香蕉资源",
]

SHORTS_KEYWORDS = ["短剧", "爽剧", "微短剧", "漫剧"]
FOURK_KEYWORDS = ["4K", "4k", "蓝光"]
ANIME_KEYWORDS = ["动漫", "番剧", "二次元", "樱花", "魔都动漫"]
TV_PLATFORM_KEYWORDS = [
    "点播", "爱奇艺", "iqiyi", "优酷", "U酷", "360", "新浪", "虎牙", "电视", "TV", "腾讯", "芒果", "搜狐",
]

MIN_CONSENSUS_FOR_LITE = 2

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; tv-sources-sync/2.0)",
    "Accept": "application/json, text/plain, */*",
}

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
    p = urllib.parse.urlsplit(u)
    if p.scheme.lower() not in ("http", "https") or not p.netloc:
        return ""
    return urllib.parse.urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), p.query, ""))


def host_key_of(url: str) -> str:
    """Canonical host key (lowercase hostname + non-default port, stripping leading www.)."""
    p = urllib.parse.urlsplit(url)
    netloc = (p.netloc or "").lower().rstrip(".")
    return netloc[4:] if netloc.startswith("www.") else netloc


def url_dedup_key(url: str) -> str:
    """Exact URL key ignoring http/https scheme and trailing slash."""
    p = urllib.parse.urlsplit(url)
    return f"{p.netloc.lower()}{p.path.rstrip('/').lower()}"


def clean_name(name: str) -> str:
    s = (name or "").strip()
    s = re.sub(r"^[🎬📺🔥⚡🔞📱🎌✨🔅🎞️🍿🌟💎\ufe0f\s\-•·]+", "", s).strip()
    s = re.sub(r"[\-]+$", "", s).strip()
    return s or (name or "").strip()


def is_adult_name_or_tags(name: str, tags: list) -> bool:
    combined = f"{name or ''} {' '.join(tags or [])}".upper()
    return any(k.upper() in combined for k in ADULT_NAME_KEYWORDS)


def is_shorts_name_or_tags(name: str, tags: list) -> bool:
    combined = f"{name or ''} {' '.join(tags or [])}"
    return any(k in combined for k in SHORTS_KEYWORDS)


def is_likely_xml_only_path(url: str) -> bool:
    """Detect legacy MacCMS XML-only endpoints (e.g. /inc/api.php or /api.php without /provide/vod)."""
    path = urllib.parse.urlsplit(url).path.rstrip("/").lower()
    return path in ("/inc/api.php", "/api.php")


def path_preference_rank(url: str) -> int:
    """Lower is better: prefer standard MacCMS v10 JSON paths over /from/ or legacy XML paths."""
    path = urllib.parse.urlsplit(url).path.rstrip("/").lower()
    if path == "/api.php/provide/vod":
        return 0
    if path in ("/provide/vod", "/xinlangapi.php/provide/vod", "/jacloudapi.php/provide/vod"):
        return 1
    if path.endswith("/apijson.php") or path.endswith("/json.html") or path.endswith("/json.php"):
        return 2
    if "/provide/vod" in path and "/from/" not in path and not path.startswith("/inc/"):
        return 3
    if "/provide/vod" in path and "/from/" not in path:
        return 4
    if "/provide/vod" in path:
        return 5
    if path.endswith("/api_mac10.php"):
        return 6
    return 7


def endpoint_choice_key(ep: dict):
    """
    Deterministic ranking to pick the single best URL among variants of the SAME host:
      1. Standard JSON path (e.g. /api.php/provide/vod beats /from/xxx or /at/json)
      2. Higher independent upstream consensus on this exact URL (respects www vs bare host)
      3. HTTPS over HTTP
      4. Shorter / cleaner URL
    """
    url = ep["url"]
    path_rank = path_preference_rank(url)
    repo_count = -len(ep["repos"])
    upstream_count = -len(ep["upstreams"])
    is_https = 0 if url.startswith("https://") else 1
    has_www = 1 if (urllib.parse.urlsplit(url).hostname or "").lower().startswith("www.") else 0
    return (path_rank, repo_count, upstream_count, is_https, has_www, len(url), url)


def name_choice_key(name: str, source_tag: str):
    """Prefer clean display names without noisy suffixes like '(hls)'."""
    has_variant_suffix = 1 if re.search(r"(\(hls\)|采集接口|采集网)", name, re.I) else 0
    source_rank = {"smallmain_full": 0, "rss1126": 1, "ziyuanzhan": 2, "smallmain_full18": 3}.get(source_tag, 9)
    return (has_variant_suffix, source_rank, len(name), name)


def make_stable_key(host_key: str) -> str:
    """Stable client ID derived from normalized host (survives http/https, www, and path cleanup)."""
    key = re.sub(r"[^a-z0-9]+", "_", host_key.lower()).strip("_")
    return key or "source"


def format_display_name(rec: dict) -> str:
    base = clean_name(rec.get("name", ""))
    if rec.get("is_adult"):
        return f"🔞 {base}"
    if rec.get("is_shorts"):
        return f"📱 {base}"
    if any(k in base for k in FOURK_KEYWORDS):
        return f"💎 {base}"
    if any(k.lower() in base.lower() for k in ANIME_KEYWORDS):
        return f"🎌 {base}"
    if any(k.lower() in base.lower() for k in TV_PLATFORM_KEYWORDS):
        return f"📺 {base}"
    return f"🎬 {base}"


def collect_and_merge():
    """Fetch all upstream JSONs and deduplicate by exact URL + same-host path/scheme/www variants."""
    endpoints = {}  # url_dedup_key -> endpoint metadata
    live_by_url = {}
    upstream_status = {}
    raw_vod_rows = 0
    raw_live_rows = 0
    skipped_unhealthy_rows = 0

    def add_vod(raw_url: str, name: str, source_tag: str, is_adult: bool = False,
                is_shorts: bool = False, tags: list = None):
        nonlocal raw_vod_rows
        u = norm_url(raw_url)
        if not u:
            return
        raw_vod_rows += 1
        dk = url_dedup_key(u)
        hk = host_key_of(u)
        cname = clean_name(name)
        repo = UPSTREAM_REPO[source_tag]

        adult = (hk in KNOWN_ADULT_HOSTS) or bool(is_adult) or is_adult_name_or_tags(cname, tags or [])
        shorts = (not adult) and (
            (hk in KNOWN_SHORTS_HOSTS) or bool(is_shorts) or is_shorts_name_or_tags(cname, tags or [])
        )

        if dk not in endpoints:
            endpoints[dk] = {
                "url": u,
                "host_key": hk,
                "names": [(cname or hk, source_tag)],
                "is_adult": adult,
                "is_shorts": shorts,
                "upstreams": {source_tag},
                "repos": {repo},
            }
        else:
            ep = endpoints[dk]
            if u.startswith("https://") and ep["url"].startswith("http://"):
                ep["url"] = u
            if cname:
                ep["names"].append((cname, source_tag))
            ep["is_adult"] = ep["is_adult"] or adult
            ep["is_shorts"] = (not ep["is_adult"]) and (ep["is_shorts"] or shorts)
            ep["upstreams"].add(source_tag)
            ep["repos"].add(repo)

    # 1. smallmain full.json (SFW) — track SFW hosts for host-level diff against full-plus18
    sfw_smallmain_hosts = set()
    try:
        d = fetch_json(UPSTREAMS["smallmain_full"])
        cnt = 0
        for k, v in (d.get("api_site") or {}).items():
            u = norm_url(v.get("api", ""))
            if u:
                hk = host_key_of(u)
                if hk not in KNOWN_ADULT_HOSTS:
                    sfw_smallmain_hosts.add(hk)
                add_vod(u, v.get("name", k), "smallmain_full", is_adult=False)
                cnt += 1
        upstream_status["smallmain_full"] = {"ok": True, "count": cnt}
    except Exception as e:
        upstream_status["smallmain_full"] = {"ok": False, "error": str(e)}

    # 2. smallmain full-plus18.json (diff by normalized host, NOT exact URL path)
    try:
        d = fetch_json(UPSTREAMS["smallmain_full18"])
        cnt = 0
        for k, v in (d.get("api_site") or {}).items():
            u = norm_url(v.get("api", ""))
            if u:
                hk = host_key_of(u)
                is_18 = hk not in sfw_smallmain_hosts
                add_vod(u, v.get("name", k), "smallmain_full18", is_adult=is_18)
                cnt += 1
        upstream_status["smallmain_full18"] = {"ok": True, "count": cnt}
    except Exception as e:
        upstream_status["smallmain_full18"] = {"ok": False, "error": str(e)}

    # 3. rss1126 libretv-sources.json (VOD + Live M3U)
    try:
        d = fetch_json(UPSTREAMS["rss1126"])
        cnt = 0
        live_cnt = 0
        for s in d.get("sources") or []:
            api = s.get("url", "")
            if api:
                add_vod(
                    api,
                    s.get("name", ""),
                    "rss1126",
                    is_adult=bool(s.get("isAdult", False)),
                )
                cnt += 1
        for ls in d.get("liveSources") or []:
            lu = norm_url(ls.get("url", ""))
            if lu:
                raw_live_rows += 1
                live_cnt += 1
                ldk = url_dedup_key(lu)
                if ldk not in live_by_url:
                    live_by_url[ldk] = {
                        "name": (ls.get("name") or "").strip() or ldk,
                        "url": lu,
                        "upstream": "rss1126",
                    }
                elif lu.startswith("https://") and live_by_url[ldk]["url"].startswith("http://"):
                    live_by_url[ldk]["url"] = lu
        upstream_status["rss1126"] = {"ok": True, "count": cnt, "live": live_cnt}
    except Exception as e:
        upstream_status["rss1126"] = {"ok": False, "error": str(e)}

    # 4. mylazily/ziyuanzhan online.json (respect upstream's own status/health flag)
    try:
        d = fetch_json(UPSTREAMS["ziyuanzhan"])
        cnt = 0
        for s in d.get("data") or []:
            api = s.get("api", "")
            if not api:
                continue
            health = s.get("health") or {}
            if health.get("is_alive") is False:
                skipped_unhealthy_rows += 1
                continue
            add_vod(
                api,
                s.get("name", ""),
                "ziyuanzhan",
                tags=s.get("tags") or [],
            )
            cnt += 1
        upstream_status["ziyuanzhan"] = {"ok": True, "count": cnt}
    except Exception as e:
        upstream_status["ziyuanzhan"] = {"ok": False, "error": str(e)}

    # Guardrail: require at least 2 healthy upstreams and reasonable merged volume
    ok_upstreams = sum(1 for st in upstream_status.values() if st.get("ok"))
    if ok_upstreams < 2 or len(endpoints) < 20:
        print(
            f"ERROR: Only {ok_upstreams} upstreams succeeded and {len(endpoints)} endpoints found "
            "— aborting to protect existing dist/.",
            file=sys.stderr,
        )
        sys.exit(1)

    # Group strictly by normalized host (strips www. only; preserves distinct mirror domains)
    by_host = {}
    for ep in endpoints.values():
        by_host.setdefault(ep["host_key"], []).append(ep)

    merged_records = []
    xml_only_dropped = []
    dedup_audit = []

    for hk, eps in sorted(by_host.items()):
        non_xml = [e for e in eps if not is_likely_xml_only_path(e["url"])]
        if not non_xml:
            for e in eps:
                xml_only_dropped.append({"host": hk, "url": e["url"], "upstreams": sorted(e["upstreams"])})
            continue

        ranked = sorted(non_xml, key=endpoint_choice_key)
        winner = ranked[0]

        all_upstreams = sorted({u for e in eps for u in e["upstreams"]})
        all_repos = sorted({r for e in eps for r in e["repos"]})
        all_names = [pair for e in eps for pair in e["names"]]
        best_name = sorted(all_names, key=lambda x: name_choice_key(x[0], x[1]))[0][0]

        # If this host appears in smallmain_full (and is not a known adult host), keep it SFW
        if hk in KNOWN_ADULT_HOSTS:
            is_adult = True
        elif hk in sfw_smallmain_hosts:
            is_adult = False
        else:
            is_adult = any(e["is_adult"] for e in eps)

        is_shorts = (not is_adult) and (
            (hk in KNOWN_SHORTS_HOSTS) or any(e["is_shorts"] for e in eps)
        )

        merged_urls = sorted({e["url"] for e in eps if e["url"] != winner["url"]})
        rec = {
            "key": make_stable_key(hk),
            "host": hk,
            "name": best_name,
            "url": winner["url"],
            "is_adult": is_adult,
            "is_shorts": is_shorts,
            "upstreams": all_upstreams,
            "repos": all_repos,
            "consensus_count": len(all_repos),
            "merged_urls": merged_urls,
        }
        merged_records.append(rec)

        if merged_urls:
            dedup_audit.append({
                "host": hk,
                "kept": winner["url"],
                "name": best_name,
                "category": "adult" if is_adult else ("shorts" if is_shorts else "sfw"),
                "merged_away": merged_urls,
            })

    live_sources = sorted(live_by_url.values(), key=lambda x: (x["name"], x["url"]))

    meta = {
        "raw_vod_rows": raw_vod_rows,
        "unique_url_endpoints": len(endpoints),
        "raw_live_rows": raw_live_rows,
        "skipped_unhealthy_rows": skipped_unhealthy_rows,
        "xml_only_dropped": xml_only_dropped,
        "dedup_audit": dedup_audit,
        "upstream_status": upstream_status,
    }
    return merged_records, live_sources, meta


def record_sort_key(rec: dict):
    """Objective, 100% deterministic ordering: higher independent upstream consensus first, then host."""
    return (-rec["consensus_count"], rec["host"])


def to_eshow_db(records: list) -> dict:
    """Clean e-show db.json format without overriding e-show's built-in lib/site-profiles."""
    sites = []
    seen_keys = set()
    for r in records:
        key = r["key"]
        while key in seen_keys:
            key += "_2"
        seen_keys.add(key)
        sites.append({
            "key": key,
            "name": format_display_name(r),
            "api": r["url"],
        })
    return {"sites": sites}


def to_ouonnki_sub(records: list) -> list:
    items = []
    seen_ids = set()
    for r in records:
        sid = r["key"]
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
    print("Fetching upstream source repositories (pure merge & host-level dedup mode)...")
    records, live_sources, meta = collect_and_merge()

    sfw_movies = sorted(
        [r for r in records if not r["is_adult"] and not r["is_shorts"]],
        key=record_sort_key,
    )
    shorts = sorted(
        [r for r in records if not r["is_adult"] and r["is_shorts"]],
        key=record_sort_key,
    )
    adult = sorted(
        [r for r in records if r["is_adult"]],
        key=record_sort_key,
    )

    # `lite`: objective multi-upstream consensus SFW VOD hosts (>= 2 independent upstream repos)
    sfw_lite = [r for r in sfw_movies if r["consensus_count"] >= MIN_CONSENSUS_FOR_LITE]
    sfw_full = sfw_movies + shorts
    full_plus18 = sfw_full + adult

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
    write_json(os.path.join(DIST_DIR, "live-sources.json"), live_sources)

    merged_variant_urls = sum(len(r["merged_urls"]) for r in records)

    report_path = os.path.join(DIST_DIR, "report.json")
    report_body = {
        "mode": "pure_merge_and_host_dedup",
        "upstreams": meta["upstream_status"],
        "stats": {
            "raw_vod_rows": meta["raw_vod_rows"],
            "unique_url_endpoints": meta["unique_url_endpoints"],
            "merged_same_host_variants": merged_variant_urls,
            "xml_only_dropped": len(meta["xml_only_dropped"]),
            "skipped_unhealthy_upstream_rows": meta["skipped_unhealthy_rows"],
            "sfw_lite": len(sfw_lite),
            "sfw_movies": len(sfw_movies),
            "shorts": len(shorts),
            "sfw_full": len(sfw_full),
            "adult": len(adult),
            "full_plus18": len(full_plus18),
            "live_sources": len(live_sources),
        },
        "lite_consensus_sources": [
            {
                "key": r["key"],
                "name": format_display_name(r),
                "url": r["url"],
                "consensus_count": r["consensus_count"],
                "repos": r["repos"],
            }
            for r in sfw_lite
        ],
        "same_host_dedup_merges": meta["dedup_audit"],
        "xml_only_dropped": meta["xml_only_dropped"],
    }

    # Keep previous timestamp when report content is unchanged so CI avoids no-op commits
    updated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if os.path.exists(report_path):
        try:
            with open(report_path, "r", encoding="utf-8") as f:
                prev = json.load(f)
            prev_ts = prev.pop("updated_at_utc", None)
            if prev == report_body and prev_ts:
                updated_at = prev_ts
        except Exception:
            pass

    report = {"updated_at_utc": updated_at, **report_body}
    write_json(report_path, report)

    print("\n=== MERGE & DEDUP COMPLETE ===")
    for k, v in report["stats"].items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
