"""
fs_data.py -- ATP Challenger and ATP Tour events, read from Flashscore.

Replaces te_data.collect (Tennis Explorer is gone; atptour.com blocks GitHub's servers).
For every event on Flashscore's Challenger Men and ATP singles pages it reads the Results and
Fixtures pages and builds the same records the site already uses:
  * the event itself (name, dates from its matches, category, link)
  * entries: roster players on the draw (main draw and qualifying)
  * matches: singles matches that involve a roster player, and every match of the event ("draw")

Names on Flashscore are 'Roca Batalla O.'; the full name ('Oriol Roca Batalla') comes from the match link.
Challenger levels (50 / 75 / 100 ...) are not shown there, so the site counts a Challenger as a 75 for now.
"""
import re
from datetime import date, timedelta

import tennis_tracker as tt

BASE = "https://www.flashscore.com"
LOG = []
LISTINGS = [
    ("Challenger", "ATP Challenger", BASE + "/tennis/challenger-men-singles/", r"^/tennis/challenger-men-singles/([a-z0-9-]+)/$"),
    ("ATP", "ATP Tour", BASE + "/tennis/atp-singles/", r"^/tennis/atp-singles/([a-z0-9-]+)/$"),
]
MAX_EVENTS = 40

_LIST_JS = """() => {
  const out = [], seen = new Set();
  document.querySelectorAll('a[href]').forEach(a => {
    const h = a.getAttribute('href') || '';
    const hd = a.closest('.headerLeague__wrapper, .wcl-header_HrElx');
    if (!hd || seen.has(h)) return;
    seen.add(h);
    const t = ((hd.querySelector('.headerLeague__title') || {}).innerText || '').trim();
    out.push({href: h, title: t});
  });
  return out;
}"""

_MATCH_JS = """() => {
  const out = []; let section = 'Main Draw', round = '';
  document.querySelectorAll('.headerLeague__wrapper, .event__round, .event__match').forEach(e => {
    if (e.classList.contains('headerLeague__wrapper')) { section = /qualif/i.test(e.innerText) ? 'Qualifying' : 'Main Draw'; return; }
    if (e.classList.contains('event__round')) { round = e.innerText.trim(); return; }
    const a = e.querySelector('a.eventRowLink');
    const h = e.querySelector('.event__homeParticipant'), w = e.querySelector('.event__awayParticipant');
    if (!a || !h || !w) return;
    if (e.getAttribute('data-is-doubles') === 'true') return;
    const sets = [];
    for (let i = 1; i <= 5; i++) {
      const hp = e.querySelector('.event__part--home.event__part--' + i), ap = e.querySelector('.event__part--away.event__part--' + i);
      if (hp && ap) sets.push([hp.textContent.trim(), ap.textContent.trim()]);
    }
    const hs = e.querySelector('.event__score--home'), as = e.querySelector('.event__score--away');
    out.push({section, round, href: a.href, home: h.innerText.trim(), away: w.innerText.trim(), sets,
              hs: hs ? hs.textContent.trim() : '', as: as ? as.textContent.trim() : '',
              time: ((e.querySelector('.event__stageTime') || {}).innerText || '').trim(),
              live: e.classList.contains('event__match--live'),
              stage: ((e.querySelector('.event__stage--block') || {}).innerText || '').trim()});
  });
  return out;
}"""

ROUNDS = {"final": "Final", "semi-finals": "Semifinals", "quarter-finals": "Quarterfinals",
          "1/8-finals": "Round of 16", "1/16-finals": "Round of 32", "1/32-finals": "Round of 64", "1/64-finals": "Round of 128"}
_INITIALS = re.compile(r"^(?:[A-Z]\.?)+$")


def _note(page):
    try:
        body = page.inner_text("body")[:200].replace("\n", " ")
        return f"title={page.title()!r} body={body!r}"
    except Exception as e:
        return f"(could not read page: {str(e)[:60]})"


def round_name(raw):
    r = (raw or "").strip().lower()
    return ROUNDS.get(r) or (raw or "Round").strip().title()


def parse_time(txt, today):
    """'20.12. 09:05' -> a date (year chosen so that it is close to today)."""
    m = re.match(r"(\d{1,2})\.(\d{1,2})\.", txt or "")
    if not m:
        return None
    d, mo = int(m.group(1)), int(m.group(2))
    for yr in (today.year, today.year - 1, today.year + 1):
        try:
            c = date(yr, mo, d)
        except ValueError:
            continue
        if abs((c - today).days) < 200:
            return c
    return None


def _slug_words(part):
    """'roca-batalla-oriol-Auos4BEK' -> ['roca', 'batalla', 'oriol']"""
    w = part.split("-")
    return [x.lower() for x in w[:-1]] if len(w) > 1 else []


def split_names(abbr_home, abbr_away, href):
    """Full names for (home, away) from the match link, which holds both players as 'surname-given-id'."""
    m = re.search(r"/match/tennis/([^/]+)/([^/]+)/", href or "")
    parts = [m.group(1), m.group(2)] if m else []

    def surname_words(abbr):
        toks = abbr.replace(",", " ").split()
        while toks and _INITIALS.match(toks[-1]):
            toks = toks[:-1]
        return [tt.strip_accents(x).lower().replace(".", "") for x in toks]

    def full(abbr, words):
        sn = surname_words(abbr)
        if not words or words[:len(sn)] != sn:
            return None
        given = words[len(sn):]
        return " ".join(x.capitalize() for x in given + sn).replace("- ", "-")

    if len(parts) == 2:
        w0, w1 = _slug_words(parts[0]), _slug_words(parts[1])
        for a, b in ((w0, w1), (w1, w0)):
            h, v = full(abbr_home, a), full(abbr_away, b)
            if h and v:
                return h, v
    return abbr_home.rstrip("."), abbr_away.rstrip(".")


def _games(txt):
    """Flashscore set cell: games, then tiebreak points when there was a tiebreak ('63' = 6 games, tiebreak 3)."""
    t = (txt or "").strip()
    if not t.isdigit():
        return None, None
    return int(t[0]), (int(t[1:]) if len(t) > 1 else None)


def convert_sets(raw_sets):
    out = []
    for h, a in raw_sets:
        gh, th = _games(h)
        ga, ta = _games(a)
        if gh is None or ga is None:
            continue
        tb = [x for x in (th, ta) if x is not None]
        lose_tb = min(tb) if tb else None
        sh, sa = str(gh), str(ga)
        if lose_tb is not None:
            if gh < ga:
                sh = f"{gh}({lose_tb})"
            elif ga < gh:
                sa = f"{ga}({lose_tb})"
        out.append([sh, sa])
    return out


def read_listing(page, tour, category, url, pattern):
    """Events shown on a Flashscore listing page: [{slug, title, tour, category}]."""
    print(f"Loading Flashscore {tour} list ...")
    try:
        page.goto(url, timeout=60000, wait_until="domcontentloaded")
        page.wait_for_selector(".event__match, .headerLeague__wrapper", state="attached", timeout=40000)
        page.wait_for_timeout(2500)
        raw = page.evaluate(_LIST_JS)
    except Exception as e:
        print(f"  [!] could not read the {tour} list: {str(e)[:150]}")
        LOG.append({"step": f"list {tour}", "error": str(e)[:120], "page": _note(page)})
        return []
    out, seen = [], set()
    for r in raw:
        m = re.match(pattern, r["href"])
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        out.append({"slug": m.group(1), "title": re.sub(r"\s*-\s*Qualification", "", r["title"]), "tour": tour, "category": category})
    print(f"  {len(out)} {tour} event(s) listed")
    return out


def read_matches(page, path):
    """All singles matches on one event page (results or fixtures), 'Show more matches' opened."""
    try:
        page.goto(BASE + path, timeout=60000, wait_until="domcontentloaded")
        page.wait_for_selector(".event__match, .headerLeague__wrapper", state="attached", timeout=30000)
        page.wait_for_timeout(2000)
        return page.evaluate(_MATCH_JS)
    except Exception as e:
        LOG.append({"step": "matches", "path": path, "error": str(e)[:100], "page": _note(page)})
        return []


def collect(page, today, back_days, ahead_days, classify, roster_ids_for, prepared, id_by_key,
            cache=None, only=None, limit=None):
    """Same return as te_data.collect: (records, read_ok, entries by tournament, roster matches, every match)."""
    events = []
    for tour, category, url, pattern in LISTINGS:
        events += read_listing(page, tour, category, url, pattern)
    events = [e for e in events if not only or only.lower() in e["title"].lower()][: (limit or MAX_EVENTS)]

    records, read_ok, entries_by_t, matches_by_t, draws_by_t = {}, {}, {}, {}, {}
    for i, ev in enumerate(events, 1):
        base = f"/tennis/{'challenger-men-singles' if ev['tour'] == 'Challenger' else 'atp-singles'}/{ev['slug']}/"
        city = re.split(r"\s*\(", ev["title"])[0].strip()
        country = (re.search(r"\(([^)]+)\)", ev["title"]) or [None, ""])[1]
        print(f"[FS {i}/{len(events)}] {ev['title']}")
        try:
            rows = read_matches(page, base + "results/")
            fixtures = read_matches(page, base + "fixtures/")
            allrows = [dict(r, fixture=False) for r in rows] + [dict(r, fixture=True) for r in fixtures]
            days = [parse_time(r["time"], today) for r in allrows]
            days = [d for d in days if d]
            if not days:
                LOG.append({"step": "event", "slug": ev["slug"], "note": "no dated matches"})
                continue
            start = min(days) - timedelta(days=min(days).weekday())          # the Monday of the first match
            end = max(start + timedelta(days=6), max(days))
            status = classify(start, end, today, ahead_days, back_days)
            tid = f"fs-{ev['slug']}-{start.year}"
            if status is None:
                continue
            name = f"{city} Challenger" if ev["tour"] == "Challenger" else f"{city} ATP"
            ents, ms, alls = [], [], []
            seen_ent = set()
            for r in allrows:
                hname, aname = split_names(r["home"], r["away"], r["href"])
                sides = []
                for k, (full, ab) in enumerate(((hname, r["home"]), (aname, r["away"])), 1):
                    roster = [pid for pid, kind in roster_ids_for(full, prepared, id_by_key, strict=True)]
                    sides.append({"name": full, "country": "", "seed": "", "winner": False, "roster": roster})
                    for pid in roster:
                        if status in ("upcoming", "current") and (pid, r["section"]) not in seen_ent:
                            seen_ent.add((pid, r["section"]))
                            ents.append({"tournament": tid, "player": pid, "section": r["section"], "match": "full name"})
                if r["fixture"] and not r["live"]:
                    continue            # a scheduled match: it counts for entries only
                sets = convert_sets(r["sets"])
                if not sets and not r["live"]:
                    continue
                try:
                    hs_, as_ = int(r["hs"]), int(r["as"])
                except ValueError:
                    hs_ = as_ = 0
                winner = 1 if hs_ > as_ else 2 if as_ > hs_ else 0
                live = bool(r["live"]) and status == "current"
                if live:
                    winner = 0
                sides[0]["winner"], sides[1]["winner"] = winner == 1, winner == 2
                item = {"tournament": tid, "draw": r["section"], "round": round_name(r["round"]),
                        "p1": sides[0], "p2": sides[1], "winner": winner, "sets": sets, "live": live}
                alls.append(item)
                if sides[0]["roster"] or sides[1]["roster"]:
                    ms.append(item)
            print(f"    {start} to {end} ({status}): {len(alls)} matches, {len(ms)} roster match(es), {len(ents)} roster entr(ies)")
            LOG.append({"step": "event", "id": tid, "name": name, "status": status, "matches": len(alls), "roster": len(ms), "entries": len(ents)})
            if not alls and not ents:
                continue
            records[tid] = {"id": tid, "name": name, "category": ev["category"], "tour": ev["category"], "country": country,
                            "start": start.isoformat(), "end": end.isoformat(), "status": status,
                            "url": BASE + base}
            read_ok[tid] = True
            if ents:
                entries_by_t[tid] = ents
            if ms:
                matches_by_t[tid] = ms
            if alls:
                draws_by_t[tid] = alls
        except Exception as e:
            print(f"    [!] problem: {str(e)[:150]}")
            LOG.append({"step": "event", "slug": ev["slug"], "error": str(e)[:120]})
    return records, read_ok, entries_by_t, matches_by_t, draws_by_t
