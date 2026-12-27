"""
atp_rank.py -- current ATP singles ranking for every roster player, from Flashscore.

Replaces the Tennis Explorer lookup (that site now redirects to Flashscore; atptour.com blocks
GitHub's servers). One page load plus one click on "Show more" reads the WHOLE ranking list
(about 2,300 players), so there is no per-player search. Names there are 'Surname Given', so a
roster player is matched on the set of name words, not their order.

Same interface as rankings_data.lookup, and the same cache format (data/rank_lookup.json).
Career highs from the old cache are kept and raised to the current rank when it is better.
"""
import re
from datetime import date, timedelta

import tennis_tracker as tt
from rankings_data import toks, same_person

URL = "https://www.flashscore.com/tennis/rankings/atp/"
LOG = []
MIN_PLAYERS = 1500     # a shorter list means the page did not load fully: change nothing

_ROWS_JS = """() => Array.from(document.querySelectorAll('.rankingTable__row')).map(r => {
  const rk = (r.querySelector('.rankingTable__cell--rank') || {}).textContent || '';
  const a = r.querySelector('a.rankingTable__href');
  const nat = (r.querySelector('.rankingTable__nationality') || {}).textContent || '';
  const m = a ? /\\/player\\/([^\\/]+)\\/([^\\/]+)\\//.exec(a.getAttribute('href') || '') : null;
  const n = /\\d+/.exec(rk);
  return (m && n) ? {name: a.textContent.trim(), slug: m[1], id: m[2], rank: parseInt(n[0], 10), country: nat.trim()} : null;
}).filter(x => x)"""

# Flashscore writes a few country names differently from the rest of the site; "World" means no country.
FIX_COUNTRY = {"USA": "United States", "World": "", "Korea": "South Korea", "Czechia": "Czech Republic"}


def monday_of(d):
    return d - timedelta(days=d.weekday())


def _note(page):
    try:
        body = page.inner_text("body")[:200].replace("\n", " ")
        return f"title={page.title()!r} body={body!r}"
    except Exception as e:
        return f"(could not read page: {str(e)[:60]})"


def read_list(page):
    """Every ranked player: [{name, slug, id, rank, country}] from Flashscore ('Show more' loads the whole list)."""
    try:
        page.goto(URL, timeout=60000, wait_until="domcontentloaded")
        page.wait_for_selector(".rankingTable__row", state="attached", timeout=40000)
        page.wait_for_timeout(1500)
        for _ in range(3):
            # one click on "Show more" loads the rest of the list (about 2,300 players)
            page.evaluate("""() => { const b = Array.from(document.querySelectorAll('button')).find(e => /^show more$/i.test((e.textContent || '').trim())); if (b) b.click(); }""")
            page.wait_for_timeout(4000)
            if page.evaluate("document.querySelectorAll('.rankingTable__row').length") >= MIN_PLAYERS:
                break
        rows = page.evaluate(_ROWS_JS)
        m = re.search(r"Rankings \((\d{2})\.(\d{2})\.(\d{4})\)", page.inner_text("body"))
        asof = date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None
    except Exception as e:
        print(f"  [!] could not read the rankings page: {str(e)[:150]}")
        LOG.append({"step": "rankings page", "error": str(e)[:150], "page": _note(page)})
        return [], None
    print(f"Rankings page: {len(rows)} players, dated {asof}.")
    return rows, asof


def lookup(page, players, cache, ranks_out, today=None):
    today = today or date.today()
    rows, page_date = read_list(page)
    if len(rows) < MIN_PLAYERS:
        print(f"ATP rankings: only {len(rows)} players read, keeping the old rankings.")
        LOG.append({"step": "atp rankings", "players": len(rows), "kept_old": True})
        _fill_out(players, cache, ranks_out)
        return
    ranked = [(set(toks(r["name"])), r) for r in rows]
    by_key = {}
    for t, r in ranked:
        by_key.setdefault(" ".join(sorted(t)), []).append(r)
    asof = monday_of(page_date or today).isoformat()
    found = 0
    for p in players:
        rt = set(toks(p["name"]))
        hits = list(by_key.get(" ".join(sorted(rt)), []))
        if not hits and len(rt) >= 2:
            # one side has an extra middle name: every word of the shorter name is in the longer one
            hits = [r for t, r in ranked if len(t & rt) >= 2 and (t <= rt or rt <= t)]
        c = cache.get(p["id"]) or {}
        if hits:
            r = sorted(hits, key=lambda x: x["rank"])[0]
            found += 1
            new = {"found": True, "slug": c.get("slug", ""), "fs": r["slug"] + "/" + r["id"], "rank": r["rank"],
                   "country": c.get("country") or FIX_COUNTRY.get(r["country"], r["country"]), "asof": asof}
            if c.get("best"):
                new["best"] = c["best"]
            cache[p["id"]] = new
        elif c.get("found"):
            c.pop("rank", None)       # was ranked before, not on the list now: no longer ranked
            c["asof"] = asof
            cache[p["id"]] = c
        else:
            cache[p["id"]] = {"found": False, "asof": asof}
    print(f"ATP rankings: {found} of {len(players)} roster players are ranked.")
    LOG.append({"step": "atp rankings", "players": len(rows), "matched": found, "asof": asof})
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
