"""Which tennis data sites answer a GitHub server? Loads each page in a headless browser and reports
status, title, text size, table-row count and the first words. Reads nothing else, changes nothing."""
from playwright.sync_api import sync_playwright

URLS = [
    ("control: ITF", "https://www.itftennis.com/en/tournament-calendar/mens-world-tennis-tour-calendar/"),
    ("ATP rankings (blocked before)", "https://www.atptour.com/en/rankings/singles?rankRange=1-100"),
    ("Flashscore ATP rankings", "https://www.flashscore.com/tennis/rankings/atp/"),
    ("Flashscore ATP calendar", "https://www.flashscore.com/tennis/calendar/atp/"),
    ("Tennis Abstract rankings", "https://www.tennisabstract.com/reports/atpRankings.html"),
    ("Ultimate Tennis Statistics", "https://www.ultimatetennisstatistics.com/rankingsTable"),
    ("Live-tennis.eu ATP ranking", "https://live-tennis.eu/en/official-atp-ranking"),
    ("Tennis Temple ATP", "https://en.tennistemple.com/rankings/atp"),
    ("ESPN rankings", "https://www.espn.com/tennis/rankings"),
    ("Wikipedia ATP rankings", "https://en.wikipedia.org/wiki/ATP_rankings"),
]

with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1400, "height": 900})
    for label, url in URLS:
        page = ctx.new_page()
        try:
            r = page.goto(url, timeout=60000, wait_until="domcontentloaded")
            page.wait_for_timeout(6000)
            body = page.inner_text("body")
            rows = page.evaluate("document.querySelectorAll('tr').length")
            print(f"{label}\n   status={r.status if r else '?'} title={page.title()!r} chars={len(body)} tr={rows}\n   {body[:140]!r}\n", flush=True)
        except Exception as e:
            print(f"{label}\n   FAILED: {str(e)[:120]}\n", flush=True)
        page.close()
    b.close()
