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
  1. EdNovas/e-show  ({"sites": [{"key","name","api"}]}) — SFW zero 18+ & isolated *-adult.json / *-plus18.json
  2. OuonnkiTV       ([{"id","name","url","isEnabled":true}]) — SFW zero 18+ & isolated *-adult.json / *-plus18.json
  3. Curated Shorts  (dist/eshow-shorts.json, dist/ouonnki-shorts.json)
  4. Live M3U list   (dist/live-sources.json)
  5. Merge report    (dist/report.json)

Zero third-party dependencies (Python 3.9+ stdlib only).
"""

import json
import os
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DIST_DIR = os.path.join(BASE_DIR, "dist")
CUSTOM_SOURCES_PATH = os.path.join(BASE_DIR, "custom_sources.json")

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
    "custom": "custom",
}

NAME_NORMALIZATION_MAP = {
    "IK": "爱坤资源",
    "wujinapi无尽": "无尽资源",
    "无尽影视": "无尽资源",
    "无尽资源3": "无尽资源",
    "百度云zy": "百度云资源",
    "非凡资源站": "非凡资源",
    "茅台资源站": "茅台资源",
    "豪华资源站": "豪华资源",
    "虎牙资源站": "虎牙资源",
    "索尼采集站": "索尼资源",
    "360 资源": "360资源",
    "樱花资源ᴴ": "樱花资源",
}

DEFAULT_PREFERRED_FAMILIES = [
    "ffzy",
    "bfzy",
    "rycj",
    "dytt",
    "xigua",
    "jisu",
    "uku",
    "liangzi",
    "wsyzy",
]

SHORTS_CURATED_FAMILIES = ("rycj", "ffzy", "xigua", "dytt")

KNOWN_HTTPS_HOSTS = {
    "caiji.dyttzyapi.com",
    "fhapi9.com",
}

TWO_PART_SUFFIXES = {
    "com.cn", "net.cn", "org.cn", "gov.cn", "edu.cn",
    "co.uk", "org.uk", "ac.uk",
    "com.hk", "com.tw", "org.tw",
}

PROVIDER_FAMILY_RULES = [
    # SFW canonical provider families
    ("wujin", ("wujinapi",)),
    ("ffzy", ("ffzy",)),
    ("bfzy", ("bfzyapi",)),
    ("rycj", ("rycjapi",)),
    ("dytt", ("dyttzyapi",)),
    ("xigua", ("xgzyapi",)),
    ("wsyzy", ("wsyzy",)),
    ("ikun", ("ikunzyapi",)),
    ("jisu", ("jszyapi",)),
    ("muji", ("mujiziyuan",)),
    ("360zy", ("360zy",)),
    ("hongniu", ("hongniuzy",)),
    ("jinying", ("jyzyapi", "jinyingzy")),
    ("zuida", ("zuidazy", "zuidapi")),
    ("tianya", ("tyyszy",)),
    ("uku", ("ukuapi",)),
    ("huya", ("huyaapi", "huyazy")),
    ("maotai", ("maotaizy", "mtzy")),
    ("subo", ("subocj", "subocaiji")),
    ("shandian", ("sdzyapi",)),
    ("haohua", ("hhzyapi", "haohuazy")),
    ("suoni", ("suoniapi", "suonizy")),
    ("liangzi", ("lzcaiji", "lziapi")),
    ("yinghua", ("apiyhzy", "yhzy")),
    ("modu", ("moduapi", "mdzyapi", "moduzy")),
    ("yzzy_1080", ("1080zyku", "yzzy-api")),
    # 18+ cross-domain families (isolated into *-adult.json / *-plus18.json)
    ("xingba", ("xingba111", "xingba222")),
    ("ckzy", ("ckzy.me", "ckzy1.com")),
    ("hsck", ("hsckzy888", "hsckzy.xyz")),
    ("yutu_lsb", ("apiyutu", "apilsbzy")),
]

# Known adult hosts (always blocked from SFW outputs even if listed upstream)
KNOWN_ADULT_HOSTS = {
    "dadiapi.com",
    "hsckzy888.com",
    "hsckzy.xyz",
    "xxavs.com",
    "xxibaozyw.com",
    "xiangjiaozyw.com",
    "bhziyuan.com",
    "fqzy.me",
    "jipinvip1.com",
    "lovedan.net",
}

# Known standalone shorts-focused hosts (kept empty after removing adult-disguised jipinvip1.com)
KNOWN_SHORTS_HOSTS = set()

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


def expand_github_mirrors(url: str) -> list:
    """Expand raw.githubusercontent.com URLs with jsDelivr CDN fallback to avoid 503 outages."""
    m = re.match(r"^https://raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)/(.+)$", url)
    if not m:
        return [url]
    owner, repo, branch, path = m.groups()
    if branch.startswith("refs/heads/"):
        branch = branch[len("refs/heads/"):]
    jsdelivr = f"https://cdn.jsdelivr.net/gh/{owner}/{repo}@{branch}/{path}"
    return [url, jsdelivr]


def fetch_json(url: str, timeout: int = 20, retries: int = 3):
    candidates = expand_github_mirrors(url)
    last_err = None
    for attempt in range(retries):
        for cand in candidates:
            try:
                req = urllib.request.Request(cand, headers=HEADERS)
                with urllib.request.urlopen(req, context=CTX, timeout=timeout) as resp:
                    return json.loads(resp.read().decode("utf-8", errors="replace"))
            except Exception as e:
                last_err = e
        if attempt + 1 < retries:
            time.sleep(1.5 * (attempt + 1))
    raise last_err


def norm_url(url: str) -> str:
    if not url:
        return ""
    u = url.strip().rstrip("/")
    p = urllib.parse.urlsplit(u)
    scheme = p.scheme.lower()
    if scheme not in ("http", "https") or not p.netloc:
        return ""
    netloc = p.netloc.lower()
    bare_host = netloc[4:] if netloc.startswith("www.") else netloc
    if scheme == "http" and (netloc in KNOWN_HTTPS_HOSTS or bare_host in KNOWN_HTTPS_HOSTS):
        scheme = "https"
    return urllib.parse.urlunsplit((scheme, netloc, p.path.rstrip("/"), p.query, ""))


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
    s = re.sub(r"^[🎬📺🔥⚡🔞📱🎌✨🔅🎞️🍿🌟💎🟢🔵⚪⭐\ufe0f\s\-•·]+", "", s).strip()
    s = re.sub(r"(采集接口|采集网|\(主站\)|\(镜像\)|（主站）|（镜像）)", "", s).strip()
    s = re.sub(r"[\-]+$", "", s).strip()
    s = re.sub(r"[ᴴ\ufe0f]+$", "", s).strip()
    if s in NAME_NORMALIZATION_MAP:
        s = NAME_NORMALIZATION_MAP[s]
    return s or (name or "").strip()


def registrable_domain(host: str) -> str:
    """Return eTLD+1 root domain using stdlib rules (leaves raw IPv4 intact)."""
    h = (host or "").lower().split(":", 1)[0].strip(".")
    if not h:
        return ""
    if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", h):
        return h
    parts = h.split(".")
    if len(parts) <= 2:
        return h
    last2 = ".".join(parts[-2:])
    if last2 in TWO_PART_SUFFIXES and len(parts) >= 3:
        return ".".join(parts[-3:])
    return last2


def provider_family_of(host: str, name: str = "") -> str:
    hl = (host or "").lower()
    for fam, tokens in PROVIDER_FAMILY_RULES:
        if any(tok in hl for tok in tokens):
            return fam
    return registrable_domain(hl) or hl


def load_custom_sources() -> dict:
    if not os.path.exists(CUSTOM_SOURCES_PATH):
        return {
            "add": [],
            "exclude_hosts": [],
            "ouonnki_exclude_hosts": [],
            "preferred_families": list(DEFAULT_PREFERRED_FAMILIES),
            "preferred_primary_hosts": {},
        }
    with open(CUSTOM_SOURCES_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    pref = data.get("preferred_families")
    if not isinstance(pref, list) or not pref:
        pref = list(DEFAULT_PREFERRED_FAMILIES)
    pref_hosts_raw = data.get("preferred_primary_hosts") or {}
    pref_hosts = {
        str(k).strip().lower(): host_key_of(norm_url(str(v)) or f"https://{str(v).strip()}")
        for k, v in pref_hosts_raw.items()
        if str(k).strip() and str(v).strip()
    }
    return {
        "add": data.get("add") or [],
        "exclude_hosts": data.get("exclude_hosts") or [],
        "ouonnki_exclude_hosts": data.get("ouonnki_exclude_hosts") or [],
        "preferred_families": [str(x).strip().lower() for x in pref if str(x).strip()],
        "preferred_primary_hosts": pref_hosts,
    }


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
    """Prefer custom and clean display names without noisy suffixes like '(hls)'."""
    has_variant_suffix = 1 if re.search(r"(\(hls\)|采集接口|采集网)", name, re.I) else 0
    source_rank = {"custom": -1, "smallmain_full": 0, "rss1126": 1, "ziyuanzhan": 2, "smallmain_full18": 3}.get(source_tag, 9)
    return (has_variant_suffix, source_rank, len(name), name)


def make_stable_key(host_key: str) -> str:
    """Stable client ID derived from normalized host (survives http/https, www, and path cleanup)."""
    key = re.sub(r"[^a-z0-9]+", "_", host_key.lower()).strip("_")
    return key or "source"


def format_display_name(rec: dict) -> str:
    base = clean_name(rec.get("name", ""))
    if rec.get("is_adult"):
        label = f"🔞 {base}"
    elif rec.get("priority_tier") == 1:
        label = f"⭐ {base}"
    else:
        label = base
    if rec.get("is_mirror"):
        label = f"{label} (备用{rec.get('mirror_index', 1)})"
    return label


def collect_and_merge():
    """Fetch all upstream JSONs and deduplicate by exact URL + same-host path/scheme/www variants."""
    endpoints = {}  # url_dedup_key -> endpoint metadata
    custom_overrides = {}  # host_key -> {"targets": set, "include_in_lite": bool, "is_adult": ..., "is_shorts": ...}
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

    # 5. Personal custom overrides (custom_sources.json)
    custom_cfg = load_custom_sources()
    preferred_families = set(custom_cfg.get("preferred_families") or DEFAULT_PREFERRED_FAMILIES)
    preferred_primary_hosts = custom_cfg.get("preferred_primary_hosts") or {}
    exclude_hosts = {host_key_of(norm_url(h) or f"https://{h.strip()}") for h in (custom_cfg.get("exclude_hosts") or []) if h and str(h).strip()}
    ouonnki_exclude_hosts = {host_key_of(norm_url(h) or f"https://{h.strip()}") for h in (custom_cfg.get("ouonnki_exclude_hosts") or []) if h and str(h).strip()}
    custom_added = []
    custom_cnt = 0
    for item in custom_cfg.get("add") or []:
        u = norm_url(item.get("url", ""))
        if not u:
            continue
        hk = host_key_of(u)
        targets = {str(t).strip().lower() for t in (item.get("targets") or ["eshow", "ouonnki"]) if str(t).strip()}
        if not targets:
            targets = {"eshow", "ouonnki"}
        inc_lite = bool(item.get("include_in_lite", False))
        is_ad = item.get("is_adult")
        is_sh = item.get("is_shorts")
        add_vod(
            u,
            item.get("name", ""),
            "custom",
            is_adult=bool(is_ad) if is_ad is not None else False,
            is_shorts=bool(is_sh) if is_sh is not None else False,
        )
        custom_overrides[hk] = {
            "targets": targets,
            "include_in_lite": inc_lite,
            "is_adult": is_ad,
            "is_shorts": is_sh,
        }
        custom_added.append({
            "name": clean_name(item.get("name", "")),
            "url": u,
            "host": hk,
            "include_in_lite": inc_lite,
            "targets": sorted(targets),
        })
        custom_cnt += 1
    upstream_status["custom"] = {"ok": True, "count": custom_cnt}

    # Guardrail: require at least 2 healthy external upstreams and reasonable merged volume
    ok_upstreams = sum(1 for name, st in upstream_status.items() if name != "custom" and st.get("ok"))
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
        if hk in exclude_hosts:
            continue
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

        ov = custom_overrides.get(hk)
        # If this host appears in smallmain_full (and is not a known adult host), keep it SFW
        if ov is not None and ov.get("is_adult") is not None:
            is_adult = bool(ov["is_adult"])
        elif hk in KNOWN_ADULT_HOSTS:
            is_adult = True
        elif hk in sfw_smallmain_hosts:
            is_adult = False
        else:
            is_adult = any(e["is_adult"] for e in eps)

        if ov is not None and ov.get("is_shorts") is not None:
            is_shorts = (not is_adult) and bool(ov["is_shorts"])
        else:
            is_shorts = (not is_adult) and (
                (hk in KNOWN_SHORTS_HOSTS) or any(e["is_shorts"] for e in eps)
            )

        targets = set(ov["targets"]) if ov is not None else {"eshow", "ouonnki"}
        if hk in ouonnki_exclude_hosts:
            targets.discard("ouonnki")
        include_in_lite = bool(ov["include_in_lite"]) if ov is not None else False
        ext_repos = [r for r in all_repos if r != "custom"]

        merged_urls = sorted({e["url"] for e in eps if e["url"] != winner["url"]})
        rec = {
            "key": make_stable_key(hk),
            "host": hk,
            "family": provider_family_of(hk, best_name),
            "name": best_name,
            "url": winner["url"],
            "is_adult": is_adult,
            "is_shorts": is_shorts,
            "is_mirror": False,
            "mirror_index": 0,
            "targets": sorted(targets),
            "include_in_lite": include_in_lite,
            "upstreams": all_upstreams,
            "repos": all_repos,
            "consensus_count": len(ext_repos),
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

    # Assign primary vs backup mirror inside EACH provider family (SFW movies AND 18+ adult)
    family_groups = {}
    for rec in merged_records:
        if rec["is_shorts"]:
            continue
        family_groups.setdefault((rec["is_adult"], rec["family"]), []).append(rec)

    provider_family_mirrors = {}
    for (is_ad, fam), members in sorted(family_groups.items()):
        if len(members) <= 1:
            continue
        members.sort(key=lambda r: (
            0 if preferred_primary_hosts.get(fam) == r["host"] else 1,
            -r["consensus_count"],
            0 if r["include_in_lite"] else 1,
            0 if r["url"].startswith("https://") else 1,
            r["host"],
        ))
        members[0]["is_mirror"] = False
        members[0]["mirror_index"] = 0
        for idx, m in enumerate(members[1:], start=1):
            m["is_mirror"] = True
            m["mirror_index"] = idx
        key_label = f"adult:{fam}" if is_ad else fam
        provider_family_mirrors[key_label] = {
            "category": "adult" if is_ad else "sfw",
            "primary": {"host": members[0]["host"], "name": members[0]["name"], "url": members[0]["url"]},
            "backups": [{"host": m["host"], "name": m["name"], "url": m["url"], "mirror_index": m["mirror_index"]} for m in members[1:]],
        }

    # Assign priority_tier for SFW records (1=preferred primary, 2=consensus primary, 3=supplementary/shorts/mirror)
    for rec in merged_records:
        if rec["is_adult"]:
            rec["priority_tier"] = 0
        elif rec["is_shorts"] or rec["is_mirror"]:
            rec["priority_tier"] = 3
        elif rec["family"] in preferred_families or rec["include_in_lite"]:
            rec["priority_tier"] = 1
        elif rec["consensus_count"] >= MIN_CONSENSUS_FOR_LITE:
            rec["priority_tier"] = 2
        else:
            rec["priority_tier"] = 3

    live_sources = sorted(live_by_url.values(), key=lambda x: (x["name"], x["url"]))

    meta = {
        "raw_vod_rows": raw_vod_rows,
        "unique_url_endpoints": len(endpoints),
        "raw_live_rows": raw_live_rows,
        "skipped_unhealthy_rows": skipped_unhealthy_rows,
        "xml_only_dropped": xml_only_dropped,
        "dedup_audit": dedup_audit,
        "upstream_status": upstream_status,
        "custom_sources": {
            "preferred_families": sorted(preferred_families),
            "preferred_primary_hosts": preferred_primary_hosts,
            "added": custom_added,
            "exclude_hosts": sorted(exclude_hosts),
            "ouonnki_exclude_hosts": sorted(ouonnki_exclude_hosts),
        },
        "provider_family_mirrors": provider_family_mirrors,
    }
    return merged_records, live_sources, meta


def record_sort_key(rec: dict):
    """Deterministic ordering: SFW gradient 🟢 -> 🔵 -> ⚪ primaries -> ⚪ (备用N); Adult primaries -> (备用N)."""
    if rec.get("is_adult"):
        return (1 if rec.get("is_mirror") else 0, -rec["consensus_count"], rec["host"])
    return (
        1 if rec.get("is_mirror") else 0,
        rec.get("priority_tier", 3),
        -rec["consensus_count"],
        rec["host"],
    )


def to_eshow_db(records: list) -> dict:
    """Clean e-show db.json format; marks backup mirrors with search:true so TitleIndex indexes each brand once."""
    sites = []
    seen_keys = set()
    for r in records:
        key = r["key"]
        while key in seen_keys:
            key += "_2"
        seen_keys.add(key)
        entry = {
            "key": key,
            "name": format_display_name(r),
            "api": r["url"],
        }
        if r.get("is_mirror"):
            entry["search"] = True
        sites.append(entry)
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
    print("Fetching upstream source repositories (SFW/18+ split, curated shorts, host-level dedup)...")
    records, live_sources, meta = collect_and_merge()

    sfw_movies = sorted(
        [r for r in records if not r["is_adult"] and not r["is_shorts"]],
        key=record_sort_key,
    )
    adult = sorted(
        [r for r in records if r["is_adult"]],
        key=record_sort_key,
    )

    # Curated shorts: pick clean/noburn primary sources in deterministic priority order.
    shorts_by_family = {
        r["family"]: r for r in sfw_movies if not r.get("is_mirror") and r["family"] in SHORTS_CURATED_FAMILIES
    }
    curated_shorts = [shorts_by_family[fam] for fam in SHORTS_CURATED_FAMILIES if fam in shorts_by_family]

    # Tiered collections:
    #   - lite: Tier-1 (⭐ preferred) + Tier-2 (consensus) primary SFW movies (zero mirrors, zero 18+)
    #   - primary: ALL unique primary SFW movies (zero mirrors, zero 18+)
    #   - full: primary + backup mirror domains (mirrors placed after primaries & labeled 备用N, zero 18+)
    #   - adult / plus18: strictly isolated optional 18+ split outputs
    sfw_lite = [
        r for r in sfw_movies
        if (not r.get("is_mirror")) and r.get("priority_tier") in (1, 2)
    ]
    sfw_primary = [r for r in sfw_movies if not r.get("is_mirror")]
    adult_primary = [r for r in adult if not r.get("is_mirror")]
    primary_plus18 = sfw_primary + adult_primary
    sfw_full = list(sfw_movies)
    full_plus18 = sfw_full + adult

    def for_target(recs: list, target: str) -> list:
        return [r for r in recs if target in r.get("targets", ["eshow", "ouonnki"])]

    # Write e-show outputs (SFW + isolated 18+ split)
    write_json(os.path.join(DIST_DIR, "eshow-lite.json"), to_eshow_db(for_target(sfw_lite, "eshow")))
    write_json(os.path.join(DIST_DIR, "eshow-primary.json"), to_eshow_db(for_target(sfw_primary, "eshow")))
    write_json(os.path.join(DIST_DIR, "eshow-primary-plus18.json"), to_eshow_db(for_target(primary_plus18, "eshow")))
    write_json(os.path.join(DIST_DIR, "eshow-full.json"), to_eshow_db(for_target(sfw_full, "eshow")))
    write_json(os.path.join(DIST_DIR, "eshow-full-plus18.json"), to_eshow_db(for_target(full_plus18, "eshow")))
    write_json(os.path.join(DIST_DIR, "eshow-shorts.json"), to_eshow_db(for_target(curated_shorts, "eshow")))
    write_json(os.path.join(DIST_DIR, "eshow-adult-primary.json"), to_eshow_db(for_target(adult_primary, "eshow")))
    write_json(os.path.join(DIST_DIR, "eshow-adult.json"), to_eshow_db(for_target(adult, "eshow")))

    # Write OUONNKI TV outputs (SFW + isolated 18+ split, native auto-refresh bare array)
    write_json(os.path.join(DIST_DIR, "ouonnki-lite.json"), to_ouonnki_sub(for_target(sfw_lite, "ouonnki")))
    write_json(os.path.join(DIST_DIR, "ouonnki-primary.json"), to_ouonnki_sub(for_target(sfw_primary, "ouonnki")))
    write_json(os.path.join(DIST_DIR, "ouonnki-primary-plus18.json"), to_ouonnki_sub(for_target(primary_plus18, "ouonnki")))
    write_json(os.path.join(DIST_DIR, "ouonnki-full.json"), to_ouonnki_sub(for_target(sfw_full, "ouonnki")))
    write_json(os.path.join(DIST_DIR, "ouonnki-full-plus18.json"), to_ouonnki_sub(for_target(full_plus18, "ouonnki")))
    write_json(os.path.join(DIST_DIR, "ouonnki-shorts.json"), to_ouonnki_sub(for_target(curated_shorts, "ouonnki")))
    write_json(os.path.join(DIST_DIR, "ouonnki-adult-primary.json"), to_ouonnki_sub(for_target(adult_primary, "ouonnki")))
    write_json(os.path.join(DIST_DIR, "ouonnki-adult.json"), to_ouonnki_sub(for_target(adult, "ouonnki")))

    # Write Live M3U list
    write_json(os.path.join(DIST_DIR, "live-sources.json"), live_sources)

    merged_variant_urls = sum(len(r["merged_urls"]) for r in records)

    report_path = os.path.join(DIST_DIR, "report.json")
    report_body = {
        "mode": "sfw_adult_split_curated_shorts_priority_tiers",
        "upstreams": meta["upstream_status"],
        "custom_sources": meta["custom_sources"],
        "stats": {
            "raw_vod_rows": meta["raw_vod_rows"],
            "unique_url_endpoints": meta["unique_url_endpoints"],
            "merged_same_host_variants": merged_variant_urls,
            "provider_families_with_mirrors": len(meta["provider_family_mirrors"]),
            "xml_only_dropped": len(meta["xml_only_dropped"]),
            "skipped_unhealthy_upstream_rows": meta["skipped_unhealthy_rows"],
            "sfw_lite": len(sfw_lite),
            "sfw_primary": len(sfw_primary),
            "sfw_movies": len(sfw_movies),
            "curated_shorts": len(curated_shorts),
            "sfw_full": len(sfw_full),
            "adult_primary": len(adult_primary),
            "adult": len(adult),
            "primary_plus18": len(primary_plus18),
            "full_plus18": len(full_plus18),
            "eshow_primary": len(for_target(sfw_primary, "eshow")),
            "eshow_full": len(for_target(sfw_full, "eshow")),
            "eshow_full_plus18": len(for_target(full_plus18, "eshow")),
            "ouonnki_primary": len(for_target(sfw_primary, "ouonnki")),
            "ouonnki_full": len(for_target(sfw_full, "ouonnki")),
            "live_sources": len(live_sources),
        },
        "lite_consensus_sources": [
            {
                "key": r["key"],
                "family": r["family"],
                "priority_tier": r.get("priority_tier"),
                "name": format_display_name(r),
                "url": r["url"],
                "consensus_count": r["consensus_count"],
                "include_in_lite": r.get("include_in_lite", False),
                "targets": r.get("targets", ["eshow", "ouonnki"]),
                "repos": r["repos"],
            }
            for r in sfw_lite
        ],
        "provider_family_mirrors": meta["provider_family_mirrors"],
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
