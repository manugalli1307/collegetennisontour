"""
atp_rank.py -- current ATP singles ranking for every roster player, from atptour.com.

Replaces the Tennis Explorer lookup (that site now redirects to Flashscore). One request
reads the WHOLE ranking list (read 500 ranks at a time, about 2,300 players), so there is no
per-player search. A roster player is matched by name using the player's address
(/en/players/alexander-zverev/z355/...), which holds the full name.

Same interface as rankings_data.lookup, and the same cache format (data/rank_lookup.json).
Career highs from the old cache are kept and raised to the current rank when it is better.
"""
import re
from datetime import date, timedelta

import tennis_tracker as tt
from rankings_data import toks, same_person

BASE_URL = "https://www.atptour.com/en/rankings/singles"
LOG = []
MIN_PLAYERS = 1500     # a shorter list means the page did not load fully: change nothing

_ROWS_JS = """() => {
  const seen = new Set(), out = [];
  document.querySelectorAll('tr.lower-row').forEach(tr => {
    const a = tr.querySelector('td.player a[href*="/players/"]');
    const rk = tr.querySelector('td.rank');
    if (!a || !rk) return;
    const m = /\\/players\\/([^\\/]+)\\/([^\\/]+)\\//.exec(a.getAttribute('href') || '');
    const r = /\\d+/.exec(rk.textContent || '');
    if (!m || !r || seen.has(m[2])) return;
    seen.add(m[2]);
    const fl = tr.querySelector('svg use');
    const fc = /#flag-([a-z]+)/.exec(fl ? (fl.getAttribute('href') || '') : '');
    out.push({slug: m[1], id: m[2], rank: parseInt(r[0], 10), flag: fc ? fc[1] : ''});
  });
  return out;
}"""

# ATP flag code -> country name as written elsewhere on the site. Unknown codes give "" and the site
# falls back to its other country sources (draw sheets, hometown).
COUNTRY = {
    "usa": "United States", "gbr": "Great Britain", "fra": "France", "ger": "Germany", "esp": "Spain",
    "ita": "Italy", "aus": "Australia", "can": "Canada", "arg": "Argentina", "bra": "Brazil",
    "chi": "Chile", "col": "Colombia", "mex": "Mexico", "per": "Peru", "ecu": "Ecuador", "uru": "Uruguay",
    "ven": "Venezuela", "bol": "Bolivia", "par": "Paraguay", "dom": "Dominican Republic",
    "jpn": "Japan", "chn": "China", "kor": "South Korea", "tpe": "Taiwan", "ind": "India", "tha": "Thailand",
    "ind": "India", "pak": "Pakistan", "uzb": "Uzbekistan", "kaz": "Kazakhstan", "isr": "Israel",
    "tur": "Turkey", "egy": "Egypt", "tun": "Tunisia", "mar": "Morocco", "rsa": "South Africa",
    "zim": "Zimbabwe", "nzl": "New Zealand", "irl": "Ireland", "ned": "Netherlands", "bel": "Belgium",
    "sui": "Switzerland", "aut": "Austria", "swe": "Sweden", "nor": "Norway", "den": "Denmark",
    "fin": "Finland", "pol": "Poland", "cze": "Czech Republic", "svk": "Slovakia", "hun": "Hungary",
    "rou": "Romania", "bul": "Bulgaria", "gre": "Greece", "cyp": "Cyprus", "cro": "Croatia",
    "srb": "Serbia", "slo": "Slovenia", "bih": "Bosnia and Herzegovina", "mne": "Montenegro",
    "mkd": "North Macedonia", "alb": "Albania", "ukr": "Ukraine", "blr": "Belarus", "lat": "Latvia",
    "ltu": "Lithuania", "est": "Estonia", "geo": "Georgia", "arm": "Armenia", "por": "Portugal",
    "lux": "Luxembourg", "isl": "Iceland", "mon": "Monaco", "bar": "Barbados", "bah": "Bahamas",
    "jam": "Jamaica", "tto": "Trinidad and Tobago", "crc": "Costa Rica", "gua": "Guatemala",
    "ger": "Germany", "hkg": "Hong Kong", "sgp": "Singapore", "phi": "Philippines", "idn": "Indonesia",
    "mas": "Malaysia", "vie": "Vietnam", "lbn": "Lebanon", "jor": "Jordan", "uae": "United Arab Emirates",
    "qat": "Qatar", "ksa": "Saudi Arabia", "alg": "Algeria", "ken": "Kenya", "nga": "Nigeria",
    "gha": "Ghana", "rus": "Russia", "mda": "Moldova", "mlt": "Malta", "kos": "Kosovo",
}


def monday_of(d):
    return d - timedelta(days=d.weekday())


def _note(page):
    try:
        body = page.inner_text("body")[:200].replace("\n", " ")
        return f"title={page.title()!r} body={body!r}"
    except Exception as e:
        return f"(could not read page: {str(e)[:60]})"


CHUNK = 500
LAST_RANK = 2500


def read_list(page):
    """Every ranked player: [{slug, id, rank, flag}], read 500 ranks at a time; [] when nothing loaded."""
    rows, seen = [], set()
    for lo in range(1, LAST_RANK + 1, CHUNK):
        url = f"{BASE_URL}?rankRange={lo}-{lo + CHUNK - 1}"
        got = None
        for attempt in (1, 2):
            try:
                page.goto(url, timeout=60000, wait_until="domcontentloaded")
                page.wait_for_selector("tr.lower-row", state="attached", timeout=30000)
                page.wait_for_timeout(1000)
                got = page.evaluate(_ROWS_JS)
                break
            except Exception as e:
                print(f"  [!] ATP rankings {lo}-{lo + CHUNK - 1}, try {attempt}: {str(e)[:100]}")
                LOG.append({"step": "atp rankings page", "range": f"{lo}-{lo + CHUNK - 1}", "error": str(e)[:100], "page": _note(page)})
        if got is None:
            if not rows:
                return []          # the very first piece failed: the site is not answering, stop
            break
        for r in got:
            if r["id"] not in seen:
                seen.add(r["id"])
                rows.append(r)
        print(f"  ranks {lo}-{lo + CHUNK - 1}: {len(got)} players")
        if len(got) < CHUNK // 2:
            break
    print(f"ATP rankings page: {len(rows)} players.")
    return rows


def lookup(page, players, cache, ranks_out, today=None):
    today = today or date.today()
    rows = read_list(page)
    if len(rows) < MIN_PLAYERS:
        print(f"ATP rankings: only {len(rows)} players read, keeping the old rankings.")
        LOG.append({"step": "atp rankings", "players": len(rows), "kept_old": True})
        _fill_out(players, cache, ranks_out)
        return
    # name tokens come from the address: 'juan-manuel-cerundolo' -> juan manuel cerundolo
    ranked = []
    for r in rows:
        name = r["slug"].replace("-", " ")
        ranked.append((toks(name), name, r))
    by_key = {}
    for t, name, r in ranked:
        by_key.setdefault(" ".join(sorted(t)), []).append((name, r))
    asof = monday_of(today).isoformat()
    found = 0
    for p in players:
        rt = toks(p["name"])
        hits = list(by_key.get(" ".join(sorted(rt)), []))
        if not hits:
            hits = [(name, r) for t, name, r in ranked
                    if t and rt and t[0] == rt[0] and t[-1] == rt[-1] and len(set(t) & set(rt)) >= 2]
        c = cache.get(p["id"]) or {}
        if hits:
            name, r = sorted(hits, key=lambda x: x[1]["rank"])[0]
            found += 1
            new = {"found": True, "slug": c.get("slug", ""), "atp": r["slug"] + "/" + r["id"], "rank": r["rank"],
                   "country": c.get("country") or COUNTRY.get(r["flag"], ""), "asof": asof}
            if c.get("best"):
                new["best"] = c["best"]
            cache[p["id"]] = new
        elif c.get("found"):
            # was ranked before, not on the list now: no longer ranked
            c.pop("rank", None)
            c["asof"] = asof
            cache[p["id"]] = c
        else:
            cache[p["id"]] = {"found": False, "asof": asof}
    print(f"ATP rankings: {found} of {len(players)} roster players are ranked.")
    LOG.append({"step": "atp rankings", "players": len(rows), "matched": found})
    _fill_out(players, cache, ranks_out)


def _fill_out(players, cache, ranks_out):
    for p in players:
        c = cache.get(p["id"])
        if not c or not c.get("found"):
            continue
        if c.get("best") and c.get("rank") and c["rank"] < c["best"]:
            c["best"] = c["rank"]          # a new career high
        info = {"country": c.get("country", ""), "asof": c.get("asof", "")}
        if c.get("best"):
            info["best"] = c["best"]
        if c.get("rank"):
            info["rank"] = c["rank"]
        else:
            info["unranked"] = True
        old = ranks_out.get(p["id"], {})
        old.update(info)
        ranks_out[p["id"]] = old
