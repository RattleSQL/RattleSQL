"""Optional browser checks against local Pages files or the public deployment."""
import argparse
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import shutil
import subprocess
from threading import Thread
from urllib.parse import parse_qs, quote, urlsplit
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

SITE = Path(__file__).resolve().parents[1] / "site"


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@contextmanager
def serve(live):
    if live:
        yield "https://rattlesql.dev/"
        return
    handler = partial(Quiet, directory=SITE)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


def check_deployment(url):
    """A previous Pages revision can pass the interaction checks after a copy change."""
    files = subprocess.check_output(["git", "ls-files", "-z", "--", "."], cwd=SITE)
    names = [name.decode() for name in files.split(b"\0") if name]
    if "index.html" not in names:
        raise ValueError("no tracked Pages home page")
    for name in names:
        endpoint = url if name == "index.html" else url + quote(name)
        with urlopen(endpoint, timeout=15) as response:
            if response.read() != (SITE / name).read_bytes():
                raise ValueError(f"{endpoint} differs from site/{name}. Check the Pages deployment.")
    print(f"{len(names)} published files match the checkout", flush=True)


def visit(page, url, ready):
    response = page.goto(url, wait_until="domcontentloaded")
    if response is not None:
        assert response.ok, (url, response.status)
    page.locator(ready).wait_for(state="visible")
    page.evaluate("document.fonts.ready")
    fits(page)


def fits(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), page.url


def press(page, selector, key="Enter"):
    page.locator(selector).focus()
    page.keyboard.press(key)
    fits(page)


def transfer(page, url):
    rows = json.loads((SITE / "transfer.json").read_text())
    rollback = json.loads((SITE / "rollback.json").read_text())

    def pair():
        return [int(page.inner_text("#" + name)) for name in ("titan", "europa")]

    visit(page, url + "#crash", "#cut:enabled")
    press(page, "#reader-exit summary")
    assert page.locator("#reader-exit dl").is_visible()
    outcomes = page.locator("#reader-exit dd").all_inner_texts()
    assert len(outcomes) == 2 and "185" in outcomes[0] and "186" in outcomes[1]
    press(page, "#reader-exit summary", "Space")
    assert not page.locator("#reader-exit dl").is_visible()
    for i, row in enumerate(rows):
        press(page, "#cut", "ArrowRight" if i else "Home")
        for key in ("raw", "reopened"):
            if key == "reopened":
                press(page, "#kill")
            assert pair() == row[key], (page.url, pair(), row[key])
            assert int(page.inner_text("#total")) == sum(row[key])
            result = page.inner_text("#driver-result")
            if key == "raw" and row["journal"] != "none":
                assert "refused" in result
            elif row["journal"] == "draft":
                assert "clean backup" in result
            else:
                assert result == f"Titan {row[key][0]} · Europa {row[key][1]}"
            params = parse_qs(urlsplit(page.url).query)
            assert params["cut"] == [row["cut"]]
            assert (params.get("view") == ["sqlite"]) == (key == "reopened")
    for cut in ("debit", "credit", "synced", "commit"):
        press(page, f'[data-cut="{cut}"]')
        assert rows[int(page.input_value("#cut"))]["cut"] == cut
        assert page.inner_text("#file-view") == "File alone"
    visit(page, url + "?cut=debit&view=sqlite#crash", "#cut:enabled")
    assert pair() == [70, 30] and page.inner_text("#file-view") == "SQLite reopened"
    press(page, "[data-kills=two]")
    for cut, key in (("flush", "flushed"), ("rollback", "partial"), ("restart", "recovered")):
        assert pair() == rollback[key]
        result = page.inner_text("#driver-result")
        assert result == "Titan 70 · Europa 30" if key == "recovered" else "refused" in result
        assert page.url.endswith(f"?cut={cut}#crash"), page.url
        page.reload(wait_until="domcontentloaded")
        page.locator("#kill:enabled").wait_for()
        assert pair() == rollback[key], page.url
        press(page, "#kill")
    press(page, "[data-kills=one]")
    assert page.is_visible("#cut")


def flight(page, url):
    visit(page, url + "flight.html", "#advance:enabled")
    for writer, count in (("broken", 3), ("checked", 4)):
        press(page, f"[data-writer={writer}]")
        assert page.inner_text("#saved") == f"{count} backups"
        for size in (3, 4):
            press(page, "#advance")
            assert page.inner_text("#size") == f"{size} pages"
        assert page.url.endswith(f"?writer={writer}&step=reopen")
        page.reload(wait_until="domcontentloaded")
        page.locator("#advance:enabled").wait_for()
        assert page.inner_text("#check") == "integrity_check · ok"
        assert page.inner_text("#message") == ("20 zero bytes" if count == 3 else "Touchdown confirmed.")
        press(page, "#advance")
        assert page.inner_text("#step").startswith("01")


def wal(page, url):
    record = json.loads((SITE / "wal.json").read_text())
    visit(page, url + "wal.html", "#advance:enabled")

    def check(i):
        row = record["cases"][i]
        assert page.get_by_role("button", pressed=True).get_attribute("data-end") == ["short", "exact", "extra"][i]
        assert page.inner_text("#length") == f"{row['bytes']:,} bytes"
        assert " ".join(page.inner_text("#query").split()) == record["sql"]
        assert "".join(page.locator("#tail span:not(.vacant)").all_text_contents()).lower() == row["tail"]
        assert page.locator("#tail .active").count() == 1
        assert page.locator("table").evaluate("(t) => t.offsetWidth <= t.parentNode.clientWidth")
        frame = record["pageSize"] + 24
        for key in ("sqlite", "checked", "broken"):
            assert page.inner_text("#" + key) == ("No rows" if row[key] == "empty" else row[key])
        assert page.inner_text("#checked-test") == f"{frame:,} ≤ {frame+i-1:,}"
        assert page.inner_text("#broken-test") == f"{frame:,} < {frame+i-1:,}"
        fits(page)

    check(1)
    for i, name in [(2, "extra"), (0, "short"), (1, "exact")]:
        press(page, "#advance")
        assert page.url.endswith(f"?end={name}")
        check(i)
        visit(page, page.url, "#advance:enabled")
        check(i)
    press(page, "[data-end=short]", "Space")
    check(0)


def moons(page, url):
    visit(page, url + "#demo", ".example.scan")
    release = "https://github.com/RattleSQL/RattleSQL/releases/"
    assert "drop-in replacement for SQLite" in " ".join(page.inner_text("h1").split())
    # The home page installs the latest release so its copy survives the next one.
    assert page.locator('.hero a[href="#run"]').is_visible()
    assert page.locator('.hero a[href="#progress"]').is_visible()
    sdk = "rattlesql-sdk-preview-linux-x86_64"
    archive = f"{release}latest/download/{sdk}.tar.gz"
    assert page.locator("#run p a[href*='/download/']").evaluate_all(
        "(links) => links.map(a => a.href)") == [archive, archive + ".sha256"]
    assert page.locator('#run a[href="https://www.npmjs.com/package/rattlesql"]').is_visible()
    assert "npm install rattlesql" in page.inner_text("#run")
    assert page.inner_text(".install code").startswith("$ pip install rattlesql\n")
    assert page.inner_text(".example:visible samp") == '[128, null, "Titan", "Saturn"]'
    press(page, "#raw", "ArrowRight")
    assert page.inner_text(".example:visible samp") == '[128, "Titan", "Saturn"]'
    press(page, "#sql", "ArrowRight")
    assert page.inner_text(".example:visible samp") == "[(128, 'Titan', 'Saturn')]"
    assert page.locator("#demo fieldset").evaluate("(box) => box.scrollWidth <= box.clientWidth")
    press(page, "#python", "ArrowRight")
    assert page.inner_text(".example:visible samp") == "[ [ 128n, 'Titan', 'Saturn' ] ]"
    assert page.locator("#demo fieldset").evaluate("(box) => box.scrollWidth <= box.clientWidth")
    assert page.locator("#run > a").evaluate_all("(links) => new Set(links.map(a => a.offsetTop)).size === 1")
    assert page.locator("#demo label").evaluate_all("(labels) => new Set(labels.map(l => l.offsetTop)).size === 1")
    press(page, "#node", "ArrowRight")
    assert page.locator("#raw").is_checked()


def middle(page, url):
    """Compare the overflow demo with Java's 32-bit binary search for the last entry."""
    def search(size, fixed):
        low, high, step = 0, size - 1, 0
        while True:
            step += 1
            total = low + high
            wrapped = (total + 2**31) % 2**32 - 2**31
            mid = low + (high - low) // 2 if fixed else int(wrapped / 2)
            if mid < 0:
                return f"Crash on step {step}", mid
            if mid == size - 1:
                return f"Found in {step} steps", mid
            low = mid + 1

    visit(page, url + "#why", "#fix:enabled")
    for fixed in (False, True):
        for size in (10, 1000, 10**6, 10**9, 1200 * 10**6):
            press(page, f'[data-length="{size}"]')
            verdict, mid = search(size, fixed)
            assert verdict.startswith("Crash") == (size > 2**30 and not fixed)
            assert page.inner_text("#verdict") == verdict, (size, fixed, page.inner_text("#verdict"))
            assert page.inner_text("#list-size") == f"{size:,}"
            assert page.locator("#ranges i").count() == int(verdict.split()[3 if mid < 0 else 2])
            if mid < 0:
                assert f"{mid:,}".replace("-", "−") in page.inner_text("#because")
        assert page.locator("[data-result=fail]").count() == (not fixed)
        press(page, "#fix")
    press(page, "#length", "End")
    assert page.inner_text("#list-size") == f"{2**31 - 1:,}" and "Crash" in page.inner_text("#verdict")


def progress(page, url):
    report = json.loads((SITE / "progress.json").read_text())
    visit(page, url + "#progress", "#gates")
    assert page.inner_text("#today") == report["today"]
    assert report["release"] in page.inner_text("#as-of")
    lines = page.locator("#gates tbody tr")
    assert lines.count() == len(report["rows"])
    for line, row in zip(lines.all(), report["rows"]):
        assert line.locator("th").text_content() == row["name"] + row["detail"]
        cells = [row[key] for key in ("works", "tested", "proved")]
        assert line.locator("td").evaluate_all("(cells) => cells.map(c => c.className)") == [
            ("none", "part", "full")[level] for level, _ in cells]
        assert line.locator(".words").all_text_contents() == [words for _, words in cells]


def still(browser, url):
    """The artwork replaces the live scene for reduced motion and without scripts."""
    for options in ({"reduced_motion": "reduce"}, {"java_script_enabled": False}):
        page = browser.new_page(viewport={"width": 390, "height": 844}, **options)
        page.goto(url, wait_until="load")
        page.locator(".hero .planet").wait_for(state="visible")
        assert page.locator("#space").count() == 0
        page.close()


def trial_replay(page, url):
    visit(page, url + "coverage.html#digits", "#digit-replay")
    data = json.loads((SITE / "digits.json").read_text())
    assert page.locator("#plot i").count() == 24
    assert page.inner_text("#budget-result") == "Trial 21 · 304 / 360 correct"
    press(page, "#digits summary")
    assert page.locator("#digit-trials tr").count() == 24
    press(page, "#frontier-only", "Space")
    front = [str(i) for i in data["frontier"]]
    assert page.locator("#plot i:visible").count() == len(front) == 11
    assert page.locator("#digit-trials tr:visible td:first-child").all_text_contents() == front
    assert page.inner_text("#budget-result") == "Trial 21 · 304 / 360 correct"
    press(page, "#frontier-only", "Space")
    assert page.locator("#plot i:visible").count() == 24
    for power in range(2, 11):
        press(page, "#model-budget", "Home" if power == 2 else "ArrowRight")
        fits = [(r["correct"], i) for i, r in enumerate(data["trials"]) if r["bytes"] <= 1024 << power]
        best = [str(i) for score, i in fits if score == max(fits)[0]]
        assert page.locator("#digit-trials .selected td:first-child").all_text_contents() == best
        assert page.locator("#plot .best").count() == len(best)
        if not best:
            assert "No model fits" in page.inner_text("#budget-result")
    assert page.inner_text("#budget-result") == "Trial 19 · 345 / 360 correct"
    visit(page, url + "coverage.html#optuna", "#trial-replay")
    for index, (trial, value) in enumerate(((2, 0.1), (0, 0.8), (1, 0.4))):
        if index:
            press(page, "#trial-rule input:checked", "ArrowRight")
        assert page.inner_text("#trial-answer") == f"Both engines chose trial {trial} with x = {value}."
        assert page.locator("#trial-bars .won").inner_text().startswith(f"Trial {trial}")
        assert page.locator("#trial-bars .pruned").count() == int(index == 2)
    press(page, "#optuna summary")
    assert page.locator("#optuna pre").is_visible()
    assert page.locator("#optuna tbody tr").count() == 4
    assert page.locator("#optuna table").evaluate("table => table.getBoundingClientRect().right <= innerWidth")


def release_replay(page, url):
    visit(page, url + "coverage.html#releases", "#query-choice:enabled")
    report = json.loads((SITE / "versions.json").read_text())
    queries = report["queries"]
    assert len(queries) == 24
    assert page.locator("#releases .scores span").all_text_contents() == report["releases"]
    assert page.locator("#query-choice option").all_text_contents() == [q["name"] for q in queries]
    assert page.inner_text("#example-rows") == '["2024-02-29"]'
    for version, strip in enumerate(page.locator("#releases .cells").all()):
        expected = [q["matches"][version] for q in queries]
        assert strip.locator("i").evaluate_all("(cells) => cells.map(c => c.classList.contains('hit'))") == expected
        assert page.locator("#releases .scores strong").nth(version).inner_text() == f"{sum(expected)} / 24"
    for i, query in enumerate(queries):
        press(page, "#query-choice", "Home" if i == 0 else "ArrowDown")
        assert page.locator("#example-sql").text_content() == query["sql"]
        assert [json.loads(row) for row in page.inner_text("#example-rows").splitlines()] == query["rows"]
        assert page.locator("#outcomes strong").all_text_contents() == [
            "Match" if match else "Refused" for match in query["matches"]]
        assert page.locator(f".cells i.selected:nth-child({i + 1})").count() == len(report["releases"])


def full_leaf(page, url):
    replay = url + "coverage.html"
    data = json.loads((SITE / "priority.json").read_text())
    visit(page, replay + "#full-leaf", "#full-leaf[open] #job-replay")
    assert page.is_checked("#job-write-10")
    assert page.inner_text("#job-rows") == f"{data['jobs']+1:,}"
    for stop in data["stops"]:
        if stop["step"] == "write-1":
            press(page, "#job-write-1", "Space")
        else:
            press(page, "#full-leaf input:checked", "ArrowRight")
        assert page.is_checked("#job-" + stop["step"])
        assert page.url == replay + "?cut=" + stop["step"] + "#full-leaf"
        assert page.locator("#full-leaf dd").all_text_contents() == [
            str(stop["table"]), " and ".join(map(str, stop["index"])),
            f"{stop['rows']:,}", str(stop["recovered"])]
        assert page.inner_text("#job-note")
    page.reload(wait_until="domcontentloaded")
    page.locator("#full-leaf[open] #job-commit:checked").wait_for(state="attached")
    assert page.inner_text("#job-recovered") == "3"
    press(page, "#full-leaf summary")
    assert not page.is_visible("#job-replay")


def index_split(page, url):
    replay = url + "coverage.html"
    queues = json.loads((SITE / "split.json").read_text())["queues"]
    visit(page, replay + "#index-split", "#index-split[open] #split-replay")
    assert page.is_checked("#split-synced")
    assert page.is_checked("#queue-1700")
    for data in queues:
        jobs = data["jobs"]
        press(page, "#split-queues input:checked", "ArrowRight")
        assert page.is_checked(f"#queue-{jobs}")
        assert page.inner_text("#split-size") == (
            f"{data['beforePages']} pages before the edit · {data['sqlitePages']} pages if SQLite makes the edit")
        assert str(data["job"]) in page.inner_text("#split-edit")
        writes = []
        for stop in data["stops"]:
            if not writes:
                press(page, "#split-write-1", "Space")
            else:
                press(page, "#split-cuts input:checked", "ArrowRight")
            step = stop["step"]
            assert page.is_checked("#split-" + step)
            params = {"cut": [step]}
            if jobs != 1700:
                params["jobs"] = [str(jobs)]
            assert parse_qs(urlsplit(page.url).query) == params and page.url.endswith("#index-split")
            counts = [stop[key] for key in ("header", "pages", "recoveredPages")]
            assert page.locator("#split-bars strong").all_text_contents() == [f"{n} pages" for n in counts]
            for row, count in zip(page.locator("#split-bars dd").all(), counts, strict=True):
                assert row.locator("i").all_text_contents() == [
                    str(n) if n <= count else "" for n in range(1, stop["header"] + 1)]
            if step.startswith("write-"):
                writes.append(step[6:])
            assert page.locator("#split-pages .written").all_text_contents() == writes
            assert page.inner_text("#split-count") == f"{len(writes)} of {len(data['stops']) - 2} pages written"
            assert f"{stop['priority']:,}" in page.inner_text("#split-result")
            assert page.inner_text("#split-note")
        page.reload(wait_until="domcontentloaded")
        page.locator("#index-split[open] #split-commit:checked").wait_for(state="attached")
        assert page.is_checked(f"#queue-{jobs}")
        assert f"{data['stops'][-1]['priority']:,}" in page.inner_text("#split-result")
    # Both replays accept ?cut=commit. Only the targeted one should change.
    assert page.is_checked("#job-write-10")
    press(page, "#index-split summary")
    assert not page.is_visible("#split-replay")


def page_reuse(page, url):
    replay = url + "coverage.html"
    ready = "#page-reuse[open] #reuse-replay"
    visit(page, replay + "#page-reuse", ready)
    stages = json.loads((SITE / "reuse.json").read_text())
    for stage in ("before", "merge", "split"):
        if stage != "before":
            press(page, "#reuse-steps input:checked", "ArrowRight")
            assert page.url.endswith(f"?stage={stage}#page-reuse")
        data = stages[stage]
        assert page.is_checked("#reuse-" + stage)
        assert page.inner_text("#reuse-size") == "743 jobs · 14 pages · 56 KiB"
        assert f"{len(data['leaves'])-1} keys" in page.inner_text("#reuse-title")
        counts = [n for _, n in data["leaves"]] + ([0] if data["free"] else [])
        assert page.locator("#reuse-pages strong").all_inner_texts() == list(map(str, counts))
        marker = ".free" if data["free"] else ".back"
        assert page.inner_text("#reuse-pages " + marker).startswith("p14")
        fits(page)
    page.reload(wait_until="domcontentloaded")
    page.locator(ready).wait_for(state="visible")
    assert page.is_checked("#reuse-split")
    assert page.locator("#reuse-pages li").nth(1).inner_text().startswith("p14")
    press(page, "#page-reuse summary")


def root_split(page, url):
    replay = url + "coverage.html"
    ready = "#root-split[open] #root-replay"
    visit(page, replay + "#root-split", ready)
    assert page.is_checked("#root-2")
    for case in json.loads((SITE / "root.json").read_text()):
        free = case["free"]
        press(page, "#root-steps input:checked", "ArrowRight")
        assert page.url.endswith(f"?free={free}#root-split")
        assert page.is_checked("#root-" + str(free))
        before, after = case["before"]*4, case["after"]*4
        size = f"Stays at {after}" if before == after else f"{before} → {after}"
        assert f"{case['keys']} keys" in page.inner_text("#root-split")
        assert page.inner_text("#root-length") == f"{size} KiB · {case['after']} pages after INSERT"
        records = ", ".join(map(str, case["records"]))
        assert f"{case['journal']:,} bytes to save pages {records}." in page.inner_text("#root-log")
        assert page.locator("#root-children .old").count() == free
        assert page.locator("#root-children .new").count() == 2-free
        for i, (n, keys) in enumerate(case["leaves"]):
            node = page.locator("#root-children div").nth(i)
            assert f"Page {n}" in node.inner_text() and f"{keys} keys" in node.inner_text()
    press(page, "#root-steps input:checked", "ArrowLeft")
    page.reload(wait_until="domcontentloaded")
    page.locator(ready).wait_for(state="visible")
    assert page.is_checked("#root-1")
    press(page, "#root-split summary")


def check_resume(page, url):
    run = json.loads((SITE / "imports.json").read_text())["resume"]
    visit(page, url + "coverage.html#engines", '#engines[open] a[href="#resume"]')
    press(page, '#engines a[href="#resume"]')
    page.wait_for_url(url + "coverage.html#resume")
    page.locator("#resume[open] #resume-sql mark").wait_for()
    assert page.locator("#resume-entries span").all_text_contents() == [f"Album {i}" for i in run["albums"]]
    for album in run["albums"]:
        expected = [str(i) for key, i in run["entries"] if key == album]
        assert page.get_by_label(f"Track IDs on album {album}").locator("li").all_text_contents() == expected
    for key, cutoff in ((None, 14), ("ArrowRight", 15), ("End", 76), ("Home", 0), ("ArrowRight", 1)):
        if key:
            press(page, "#resume-id", key)
        sql = run["sql"]
        for value in [cutoff, cutoff, *run["albums"]]:
            sql = sql.replace("?", str(value), 1)
        assert page.locator("#resume-sql").text_content() == sql
        assert page.inner_text("#resume-sql mark").startswith("min(TrackId)")
        assert page.locator("#resume-sql").evaluate("el => el.scrollWidth <= el.clientWidth")
        assert page.inner_text("#resume-cutoff") == str(cutoff)
        assert page.locator("#resume-result strong").all_text_contents() == [
            "NULL" if i is None else str(i) for i in run["rows"][cutoff]]
    assert "jumps from 1 to 6" in page.inner_text("#resume-note")
    visit(page, url + "coverage.html#resume", "#resume[open] #resume-next")
    displayed = page.locator("#resume-id").evaluate("""slider => Array.from({length: 77}, (_, i) => {
        slider.value = i;
        slider.dispatchEvent(new Event('input'));
        const ids = name => Array.from(document.querySelectorAll('#resume-entries .' + name), el => Number(el.textContent));
        return [ids('previous'), ids('next'), ids('done')];
    })""")
    for (_, previous, following), (before, after, done) in zip(run["rows"], displayed, strict=True):
        assert before == ([] if previous is None else [previous])
        assert after == ([] if following is None else [following])
        assert done == [i for _, i in run["entries"] if previous is not None and i < previous]


def check_imports(page, url):
    runs = json.loads((SITE / "imports.json").read_text())
    visit(page, url + "coverage.html#new-tracks", "#new-tracks[open] #import-sql mark")
    for mode in ("filter", "where", "compare", "share"):
        if mode != "filter":
            press(page, "#new-tracks fieldset input:checked", "ArrowRight")
        run = runs[mode]
        recorded = runs["filter" if mode == "compare" else mode]["rows"]
        assert page.locator("#import-songs").is_visible() == (mode != "where")
        assert page.locator("#import-option").is_visible() == ("unknown" in run)

        def display(row):
            if mode == "share":
                return [str(row[0]), "NULL" if row[1] is None else f"{row[1]:.1%}", f"{row[2]:.1f}"]
            return ["NULL" if value is None else str(value) for value in row]

        for key, cutoff in ((None, 10), ("End", 76), ("ArrowLeft", 75), ("Home", 0), ("ArrowRight", 1)):
            if key:
                press(page, "#import-id", key)
            assert page.inner_text("#import-cutoff") == str(cutoff)
            sql = run["sql"]
            params = {"filter": [cutoff, 1, 8], "where": [1, 8, cutoff]}.get(mode, [cutoff, cutoff, 1, 8])
            for v in params:
                sql = sql.replace("?", str(v), 1)
            assert page.locator("#import-sql").text_content() == sql
            assert page.inner_text("#import-sql mark").startswith(
                {"filter": "FILTER", "where": "AND TrackId", "compare": "sum(", "share": "avg("}[mode])
            assert page.locator("#import-sql").evaluate("el => el.scrollWidth <= el.clientWidth")
            rows = recorded[cutoff]
            cells = [value for row in rows for value in display(row)]
            assert page.locator("#import-rows :is(th,td)").all_text_contents() == (cells or ["No rows"])
            assert page.locator("#import-rows .zero").count() == sum(row[-1] == 0 for row in rows)
            assert page.locator("#import-rows .left").evaluate_all("""bars =>
                bars.every(bar => bar.clientHeight <= Math.ceil(parseFloat(getComputedStyle(bar).lineHeight)))""")
            note = page.inner_text("#import-note")
            assert note.startswith(f"{76-cutoff} track")
            if mode == "share":
                mixed = next((album for album, fraction, _ in rows if 0 < fraction < 1), None)
                if mixed is None:
                    assert "DISTINCT" not in note
                else:
                    assert f"Album {mixed} has both" in note and "DISTINCT would give 50%" in note
        page.locator("#import-id").fill("10")
        if page.viewport_size["width"] == 1280:
            displayed = page.locator("#import-id").evaluate("""slider => {
                const results = [];
                for (let i = 0; i <= 76; i++) {
                    slider.value = i;
                    slider.dispatchEvent(new Event('input'));
                    results.push(Array.from(document.querySelectorAll('#import-rows tr:has(th)'),
                                            tr => Array.from(tr.cells, c => c.textContent)));
                }
                return results;
            }""")
            assert displayed == [[display(row) for row in rows] for rows in recorded]
            page.locator("#import-id").fill("10")
        if "unknown" in run:
            heading, note = ("Known", "zero known answers") if mode == "compare" else ("Share", "AVG returns NULL")
            assert page.inner_text("#import-songs") == heading
            press(page, "#import-null", "Space")
            assert page.locator("#import-id").is_disabled()
            assert page.inner_text("#import-cutoff") == "NULL"
            assert page.inner_text("#import-sql").count("TrackId > NULL") == 2
            cells = [value for row in run["unknown"] for value in display(row)]
            assert page.locator("#import-rows :is(th,td)").all_text_contents() == cells
            assert page.locator("#import-rows .zero").count() == 0
            assert note in page.inner_text("#import-note")
            press(page, "#import-null", "Space")
            assert page.locator("#import-id").is_enabled()
            assert page.inner_text("#import-cutoff") == "10"
    press(page, "#import-share", "ArrowRight")
    assert page.locator("#import-distinct").is_checked()
    assert page.locator("#import-rows").is_hidden() and page.locator("#import-option").is_hidden()
    assert page.locator("#import-sets").is_visible()
    totals = runs["totals"]
    for keys, cutoff, overlap in (([], 10, "Album 1 counts twice"), (["Home"], 0, "No album"),
                                  (["ArrowRight"] * 3, 3, "Albums 1 and 3 count twice"), (["End"], 76, "No album")):
        for key in keys:
            press(page, "#import-id", key)
        sql = totals["sql"]
        for v in (cutoff, cutoff, cutoff, cutoff, 1, 8):
            sql = sql.replace("?", str(v), 1)
        assert page.locator("#import-sql").text_content() == sql
        assert page.inner_text("#import-sql mark").startswith("count(DISTINCT")
        assert page.locator("#import-sql").evaluate("el => el.scrollWidth <= el.clientWidth")
        started, remaining, done, todo = totals["rows"][cutoff][0]
        assert page.inner_text("#import-started") == str(started)
        assert page.inner_text("#import-remaining") == str(remaining)
        assert page.inner_text("#import-done") == str(done)
        assert page.inner_text("#import-todo") == str(todo)
        assert page.inner_text("#import-note").startswith(
            f"{done} + {todo} = 76 tracks. Each track counts once. "
            f"{started} + {remaining} = {started + remaining} for 8 albums. {overlap}")
    if page.viewport_size["width"] == 1280:
        displayed = page.locator("#import-id").evaluate("""slider => Array.from({length: 77}, (_, i) => {
            slider.value = i;
            slider.dispatchEvent(new Event('input'));
            const counts = Array.from(document.querySelectorAll('#import-sets strong'), el => Number(el.textContent));
            const lists = Array.from(document.querySelectorAll('#import-sets ol'), list =>
                Array.from(list.children, chip => [chip.textContent, chip.className]));
            const bar = document.querySelector('#import-sets .bar');
            return [counts, parseFloat(bar.style.getPropertyValue('--share')), ...lists];
        })""")
        for cutoff, (counts, share, started, remaining) in enumerate(displayed):
            assert counts == totals["rows"][cutoff][0]
            assert counts[2:] == [cutoff, 76 - cutoff] and abs(share - 100 * cutoff / 76) < 1e-6
            albums = runs["filter"]["rows"][cutoff]
            for chips, side in ((started, 0), (remaining, 1)):
                expected = []
                for album, size, left in albums:
                    present = (left < size, left > 0)[side]
                    style = "both" if 0 < left < size else ""
                    expected.append([str(album), style] if present else ["–", "absent"])
                assert chips == expected, (cutoff, side)
    press(page, "#import-distinct", "ArrowRight")
    assert page.locator("#import-progress").is_checked()
    assert page.locator("#import-means").is_visible() and page.locator("#import-sets").is_hidden()
    assert page.locator("#import-rows").is_hidden()
    run = runs["progress"]
    for key, cutoff in (("End", 76), ("ArrowLeft", 75), ("Home", 0), ("ArrowRight", 1)):
        press(page, "#import-id", key)
        sql = run["sql"]
        for v in (cutoff, cutoff, cutoff, 1, 8):
            sql = sql.replace("?", str(v), 1)
        assert page.locator("#import-sql").text_content() == sql
        assert page.inner_text("#import-sql mark").startswith("avg(DISTINCT")
        assert page.locator("#import-sql").evaluate("el => el.scrollWidth <= el.clientWidth")
        albums, left, share, mean = run["rows"][cutoff][0]
        assert page.locator("#import-means strong").all_text_contents() == [f"{share:.1%}", f"{mean:.1%}"]
        assert page.inner_text("#import-note").startswith(f"{left} of 76 tracks left across {albums} albums.")
    press(page, "#import-null", "Space")
    assert page.locator("#import-id").is_disabled()
    assert page.locator("#import-means strong").all_text_contents() == ["NULL", "NULL"]
    assert page.locator("#import-means .bar:visible").count() == 0
    assert page.inner_text("#import-sql").count("TrackId > NULL") == 3
    press(page, "#import-null", "Space")
    assert page.locator("#import-means .bar:visible").count() == 2
    if page.viewport_size["width"] == 1280:
        displayed = page.locator("#import-id").evaluate("""slider => Array.from({length: 77}, (_, i) => {
            slider.value = i;
            slider.dispatchEvent(new Event('input'));
            return Array.from(document.querySelectorAll('#import-means .bar'), bar =>
                [bar.previousElementSibling.querySelector('strong').textContent,
                 parseFloat(bar.style.getPropertyValue('--share'))]);
        })""")
        for rows, bars in zip(run["rows"], displayed, strict=True):
            assert bars == [[f"{value:.1%}", value * 100] for value in rows[0][2:]]
    press(page, "#import-progress", "ArrowRight")
    assert page.locator("#import-filter").is_checked()
    assert page.locator("#import-rows").is_visible() and page.locator("#import-means").is_hidden()
    visit(page, url + "coverage.html#import-progress", "#new-tracks[open] #import-mean")
    assert page.inner_text("#import-cutoff") == "75"
    assert page.locator("#import-means strong").all_text_contents() == ["1.3%", "50.0%"]
    press(page, "#import-null", "Space")
    visit(page, url + "coverage.html#import-distinct", "#new-tracks[open] #import-started")
    assert page.locator("#import-distinct").is_checked()
    assert page.inner_text("#import-cutoff") == "10" and page.locator("#import-id").is_enabled()
    assert page.inner_text("#import-started") == "3"
    fits(page)


def check_title_range(page, url):
    visit(page, url + "coverage.html#engines", '#engines[open] a[href="#title-range"]')
    press(page, '#engines a[href="#title-range"]')
    page.locator("#title-range[open] #range-sql mark").first.wait_for()
    assert page.locator("#title-range label").all_text_contents() == ["The Number Of The Beast", "The Trooper"]

    def check(left, right, tracks):
        assert page.inner_text("#range-total") == f"{tracks} tracks"
        assert page.locator("#range-sql mark").all_text_contents() == [left, right]
        assert page.locator("#range-sql").evaluate("n => n.scrollWidth <= n.clientWidth")
        assert page.locator("#range-strip span:not(.excluded)").count() == tracks
        for side, op in (("low", left), ("high", right)):
            assert page.locator(f"#range-strip [data-end={side}].excluded").count() == (0 if "=" in op else 5)
        fits(page)

    check(">=", "<=", 57)
    press(page, "#range-high", "Space")
    check(">=", "<", 52)
    press(page, "#range-low", "Space")
    check(">", "<", 47)
    press(page, "#range-high", "Space")
    check(">", "<=", 52)
    press(page, "#range-low", "Space")
    check(">=", "<=", 57)


def check_country_ranges(page, url):
    runs = json.loads((SITE / "bands.json").read_text())["runs"]
    visit(page, url + "coverage.html#engines", '#engines[open] a[href="#country-ranges"]')
    press(page, '#engines a[href="#country-ranges"]')
    page.locator("#country-ranges[open] #band-sql mark").wait_for()

    def check(index):
        run = runs[index]
        assert page.input_value("#country-ranges input:checked") == str(index)
        args = ["NULL" if s is None else f"'{s}'" for s in run["params"]]
        assert page.inner_text("#band-sql mark") == "BETWEEN " + " AND ".join(args)
        assert page.locator("#band-sql").evaluate("n => n.scrollWidth <= n.clientWidth")
        counts = dict(run["rows"])
        assert sum(counts.values()) == 412
        width = page.locator("#band-bar").bounding_box()["width"]
        for key, attr in ((1, "1"), (0, "0"), (None, "null")):
            target = f'[data-band="{attr}"]'
            n = counts.get(key, 0)
            assert page.inner_text("#band-results " + target + " strong") == str(n)
            actual = page.locator("#band-bar " + target).evaluate("n => n.getBoundingClientRect().width")
            assert abs(actual - n * width / 412) < 1
        assert page.inner_text("#band-note")
        fits(page)

    assert len(runs) == 5
    for i in range(len(runs)):
        check(i)
        press(page, "#country-ranges input:checked", "ArrowRight")
    check(0)
    visit(page, url + "coverage.html#band-low", "#band-low:checked + label")
    check(1)
    visit(page, url + "coverage.html#country-ranges", "#band-full:checked + label")
    check(0)


def check_billing_states(page, url):
    runs = json.loads((SITE / "states.json").read_text())
    visit(page, url + "coverage.html#engines", '#engines[open] a[href="#billing-states"]')
    press(page, '#engines a[href="#billing-states"]')
    page.locator("#billing-states[open] #state-ne:checked + label").wait_for()
    page.locator("#state-sql mark").wait_for()

    def check(name, total):
        run = runs[name]
        missing = sum(n for key, n in run["rows"] if key is None)
        assert sum(n for key, n in run["rows"]) == total
        assert page.inner_text("#state-count") == str(total)
        assert page.locator("#state-dots i").count() == 412
        assert page.locator("#state-dots .known").count() == total - missing
        assert page.locator("#state-dots .missing").count() == missing
        assert page.inner_text("#state-missing") == f"{missing} without one"
        assert page.inner_text("#state-known") == f"{total - missing} with a state"
        sql = run["sql"]
        for value in run["params"]:
            sql = sql.replace("?", "NULL" if value is None else f"'{value}'", 1)
        assert page.inner_text("#state-sql mark") == "HAVING " + sql.split(" HAVING ")[1].split(" ORDER BY")[0]
        assert page.locator("#state-sql").evaluate("n => n.scrollWidth <= n.clientWidth")
        assert page.inner_text("#state-note")

    for name, total in (("other states", 189), ("including missing", 391), ("missing state", 202),
                        ("unknown exclusion", 0)):
        check(name, total)
        press(page, "#billing-states input:checked", "ArrowRight")
    check("other states", 189)
    visit(page, url + "coverage.html#state-is-not", "#billing-states[open] #state-is-not:checked + label")
    check("including missing", 391)
    visit(page, url + "coverage.html#state-not-in", "#billing-states[open] #state-not-in:checked + label")
    check("unknown exclusion", 0)
    visit(page, url + "coverage.html#billing-states", "#billing-states[open] #state-ne:checked + label")
    check("other states", 189)


def check_album_credits(page, url, runs):
    visit(page, url + "coverage.html#album-credits", "#album-credits[open] #album-credit-sql mark")
    def check(name, count):
        assert page.inner_text("#album-credit-note").startswith(f"{count} of 8 albums.")
        run = runs[name]
        sql = run["sql"]
        for value in run["params"]:
            sql = sql.replace("?", str(value), 1)
        assert page.locator("#album-credit-sql").text_content() == sql
        assert page.inner_text("#album-credit-sql mark") == sql.splitlines()[-2]
        if name == "all or none":
            assert 41 not in [row[0] for row in run["rows"]]
            assert "Only album 41" in page.inner_text("#album-credit-note")
        assert page.locator("#credit-bars li").count() == len(run["rows"]) == count
        for row, (album, tracks, credits) in zip(page.locator("#credit-bars li").all(), run["rows"]):
            assert row.locator("strong").inner_text() == f"Album {album}"
            assert row.locator("span").inner_text() == f"{credits} of {tracks} credited"
            assert row.locator(".missing").count() == tracks - credits
            assert row.locator(".credited").count() == credits
        assert page.locator("#album-credit-sql").evaluate("el => el.scrollWidth <= el.clientWidth")
        fits(page)

    assert page.locator("#credit-rule").is_hidden()
    check("credit gaps", 2)
    for name, count in (("partial credits", 1), ("full credits", 6), ("all or none", 7)):
        press(page, '[name="by-credit"]:checked', "ArrowRight")
        check(name, count)
    assert page.locator("#credit-rule").is_visible()
    press(page, "#invert-credits", "Space")
    check("not extremes", 1)
    press(page, "#min-off", "ArrowRight")
    check("not long complete", 3)
    press(page, "#min-full", "ArrowRight")
    check("not long extremes", 4)
    visit(page, url + "coverage.html#credit-rule", "#album-credits[open] #min-full:checked + label")
    check("long complete", 5)
    assert "Album 38" in page.inner_text("#credit-bars .focus")
    press(page, "#min-full", "ArrowRight")
    check("long extremes", 4)
    assert page.locator("#credit-bars .focus").count() == 0
    press(page, "#extremes", "ArrowRight")
    assert page.locator("#credit-rule").is_hidden()
    check("credits true", 7)
    assert page.locator("#credit-none").is_hidden()
    press(page, "#credits-true", "ArrowRight")
    check("exactly one credit", 0)
    assert page.locator("#credit-none").is_visible() and page.locator("#credit-bars").is_hidden()
    assert "0 albums" in page.inner_text("#credit-none")
    press(page, "#credits-one", "ArrowRight")
    check("credit gaps", 2)
    visit(page, url + "coverage.html#credits-true", "#album-credits[open] #credits-true:checked + label")
    check("credits true", 7)
    visit(page, url + "coverage.html#credits-one", "#album-credits[open] #credit-none")
    check("exactly one credit", 0)


def check_album_sizes(page, url, runs):
    visit(page, url + "coverage.html#album-sizes", "#album-sizes[open] #size-sql mark")
    all_rows = runs["all sizes"]["rows"]
    assert len(all_rows) == 8
    for exclude, names in ((True, ("other sizes", "unknown sizes", "all sizes")),
                           (False, ("picked sizes", "sizes with null", "no sizes"))):
        if not exclude:
            press(page, "#size-out", "ArrowRight")
            press(page, "#size-empty", "ArrowRight")
        for i, name in enumerate(names):
            if i:
                press(page, '#album-sizes [name="size-list"]:checked', "ArrowRight")
            run = runs[name]
            sql = run["sql"]
            for value in run["params"]:
                sql = sql.replace("?", "NULL" if value is None else str(value), 1)
            assert page.locator("#size-sql").text_content() == sql
            assert page.inner_text("#size-sql mark").startswith("HAVING tracks " + ("NOT IN" if exclude else "IN"))
            assert page.locator("#size-sql").evaluate("el => el.scrollWidth <= el.clientWidth")
            assert page.inner_text("#size-note").startswith(f"{len(run['rows'])} of 8 albums returned.")
            cards = page.locator("#size-grid li").evaluate_all("els => els.map(el => Array.from(el.children, c => c.textContent))")
            assert len(cards) == 8
            for card, (album, tracks) in zip(cards, all_rows):
                kept = [album, tracks] in run["rows"]
                unknown = i == 1 and tracks not in (10, 12, 14)
                assert card == [f"Album {album}", str(tracks), "NULL" if unknown else "TRUE" if kept else "FALSE"]


def coverage(page, url):
    requests = json.loads((SITE / "catalogue.json").read_text())
    suites = json.loads((SITE / "queries.json").read_text())["suites"]
    rows = json.loads((SITE / "rows.json").read_text())
    visit(page, url + "coverage.html", "#suites details:first-child summary")
    assert page.inner_text("#reads") == f"{sum(len(row['matches']) for row in suites.values())} / 358"
    assert page.locator("#suites summary").count() == 8
    assert page.locator("#suites li span").count() == sum(len(s.get("differentOrder", [])) for s in suites.values())
    apps = json.loads((SITE / "workloads.json").read_text())
    for group, score, size, cases in [("catalogue", "songs", 16, requests),
                                      ("issues", "tickets", 10, apps["issues"]),
                                      ("airports", "flights", 10, apps["airports"])]:
        assert page.locator(f"#{group} summary").count() == size
        assert page.inner_text(f"#{score}") == f"{sum(r['matched'] for r in cases)} / {size}"
        for i, request in enumerate(cases):
            details = page.locator(f"#{group} details").nth(i)
            assert details.locator("p").count() == int(request["matched"])
            assert request["sql"] in details.locator("pre").text_content()
            if request["matched"]:
                work = details.locator("p").text_content().split(" · ")
                units = [("rows", "row"), ("pages", "page"), ("decoded", "record")]
                for part, (key, unit) in zip(work, units, strict=True):
                    assert part.startswith(f"{request['work'][key]:,} {unit}")
                result = rows[request["name"]] if group == "catalogue" else request["result"]
                assert details.locator("th").all_text_contents() == result["columns"]
                values = ["NULL" if v is None else str(v) for row in result["rows"] for v in row]
                assert details.locator("td").all_text_contents() == (values or ["No rows"])
            else:
                assert "Refused" in details.locator("summary").text_content()
                assert not details.locator("table").count()
    press(page, "#owner-workload summary")
    press(page, "#heathrow summary")
    assert "London Heathrow Airport" in page.inner_text("#heathrow table")
    fits(page)
    press(page, "#catalogue details:first-child summary")
    assert page.locator("#catalogue details[open] p").is_visible()
    fits(page)
    press(page, "#catalogue details:last-child summary")
    assert requests[-1]["sql"] in page.inner_text("#catalogue details:last-child pre")
    press(page, "#suites details:first-child summary")
    links = page.locator("#suites details[open] li a").evaluate_all("(a) => a.map(n => n.hash)")
    assert links == [f"#L{line}" for line in suites["select"]["matches"].values()]
    fits(page)
    extra = json.loads((SITE / "extra.json").read_text())["suites"]
    visit(page, url + "coverage.html#extra", "#extra[open] #more-suites details:first-child summary")
    assert page.inner_text("#extra-count") == f"{sum(len(row['matches']) for row in extra.values())} / 568"
    assert page.locator("#more-suites summary").count() == len(extra)
    for i, (name, suite) in enumerate(extra.items()):
        details = page.locator("#more-suites details").nth(i)
        assert name in details.locator("summary").inner_text()
        assert details.locator("li").count() == len(suite["matches"])
        assert details.locator("summary span").inner_text() == f"{len(suite['matches'])} / {suite['queries']}"
    press(page, "#more-suites details:nth-child(3) summary")
    fits(page)
    for section, prefix, count in (("navigation", "nav", 82), ("frames", "frame", 46)):
        data = json.loads((SITE / f"{section}.json").read_text())
        suites_id = f"#{prefix}-suites"
        visit(page, url + f"coverage.html#{section}", f"#{section}[open] {suites_id} details:first-child summary")
        hits = sum(len(s["matches"]) for s in data["suites"].values())
        assert page.inner_text(f"#{prefix}-count") == f"{hits} / {count}"
        assert page.locator(f"{suites_id} details").count() == len(data["suites"])
        for i, (name, suite) in enumerate(data["suites"].items()):
            details = page.locator(f"{suites_id} details").nth(i)
            details.locator("summary").press("Enter")
            source = (f"https://github.com/tursodatabase/turso/blob/{data['pin']}"
                      f"/sqlite/conformance/sqlite-sqltests/window/{name}.sqltest")
            assert details.locator("a").first.get_attribute("href") == source
            links = details.locator("li a").evaluate_all("(a) => a.map(n => n.href)")
            assert links == [f"{source}#L{line}" for line in suite["matches"].values()]
            fits(page)
    album = json.loads((SITE / "neighbors.json").read_text())
    visit(page, url + "coverage.html#engines", "#engines[open] tbody")
    # Every demo shares a document. Reusing an id or radio group can
    # silently change another example, even inside closed details.
    ids = page.locator("[id]").evaluate_all("(nodes) => nodes.map(n => n.id)")
    assert len(ids) == len(set(ids)), [name for name in set(ids) if ids.count(name) > 1]
    groups = page.locator("fieldset").evaluate_all("""(sets) =>
        sets.flatMap(s => [...new Set([...s.querySelectorAll('input[type=radio]')].map(n => n.name))])""")
    assert len(groups) == len(set(groups)), groups
    ordered = sum(len(s["matches"]) - len(s.get("differentOrder", [])) for s in suites.values())
    assert page.locator("#engines tbody td").all_text_contents() == [str(ordered), "3", "0", "357", "0", "1"]
    assert page.locator("#engines th:last-child").evaluate("""(th) => {
        const range = document.createRange();
        range.selectNodeContents(th);
        return range.getClientRects().length === 1;
    }""")
    for text in ("450 parameterized queries", "matched 448", "13,411 rows", "3,503 titles",
                 "seven albums disappear", "you get 210", "all 412", "977 tracks", "Composer IS ?", "Composer = ?", "matched SQLite on all 63",
                 "rejected all four invalid queries"):
        assert text in page.inner_text("#engines")
    assert "Turso 0.8.4" in page.inner_text("#engines")
    assert "RIGHT JOIN products q" in page.inner_text("#engines pre")
    assert page.locator("#engines pre").evaluate("(node) => node.scrollWidth <= node.clientWidth")
    press(page, '#engines a[href="#parentheses"]')
    page.wait_for_url(url + "coverage.html#parentheses")
    page.locator("#parentheses[open] #parens-sql mark").first.wait_for()
    search = json.loads((SITE / "parentheses.json").read_text())
    for i, track in enumerate(search["examples"]):
        if i:
            press(page, "#parens-track", "ArrowDown")
        assert page.input_value("#parens-track") == str(track["id"])
        assert page.inner_text("#parens-album") == "Album · " + track["album"]
        for mode, case in enumerate(track["cases"]):
            work = case["work"]
            sql = search["sql"][mode].replace("?", str(track["id"]), 1).replace("?", "'%live%'")
            assert page.locator("#parens-sql").text_content() == sql
            assert page.locator("#parens-sql mark").all_text_contents() == (
                ["AND", "OR"] if mode else ["AND", "(", "OR", ")"])
            assert page.locator("#parens-sql").evaluate("e => e.scrollWidth <= e.clientWidth")
            assert page.inner_text("#parens-result") == ("1 match" if work["rows"] == 1 else f'{work["rows"]} matches')
            assert page.inner_text("#parens-work") == f'{work["decoded"]:,} records decoded · {work["pages"]} page visits'
            cells = [str(value) for row in case["first"] for value in row]
            assert page.locator("#parens-rows tbody td").all_text_contents() == (cells or ["No rows"])
            fits(page)
            press(page, "#drop-parens", "Space")
    press(page, "#parentheses summary")
    press(page, '#engines a[href="#queue"]')
    page.wait_for_url(url + "coverage.html#queue")
    page.locator("#queue[open] #queue-sql mark").wait_for()
    queues = json.loads((SITE / "queues.json").read_text())
    assert len(queues["pages"]) == 5
    for i, item in enumerate(queues["pages"]):
        if i:
            press(page, "#queue-owner", "ArrowDown")
        assert page.input_value("#queue-owner") == item["name"]
        sql = queues["sql"]
        for param in item["params"]:
            sql = sql.replace("?", "NULL" if param is None else repr(param), 1)
        assert page.locator("#queue-sql").text_content() == sql
        assert page.locator("#queue-sql").evaluate("e => e.scrollWidth <= e.clientWidth")
        index, table, scan = item["index"], item["table"], item["scan"]
        counts = ["Scan", 0, scan[1], scan[0], "Index", index[1], table[1], index[0] + table[0]]
        assert page.locator("#queue-cost td").all_text_contents() == list(map(str, counts))
        cells = [str(x) for row in item["rows"] for x in row]
        assert page.locator("#queue-rows td").all_text_contents() == (cells or ["No rows"])
        fits(page)
    press(page, "#queue summary")
    press(page, '#engines a[href="#compare-credits"]')
    page.wait_for_url(url + "coverage.html#compare-credits")
    page.locator("#compare-credits[open] #compare-sql mark").wait_for()
    comparisons = json.loads((SITE / "comparisons.json").read_text())
    assert "four page visits" in page.inner_text("#compare-credits")
    assert comparisons["operators"] == ["<>", "IS DISTINCT FROM", "=", "IS"]
    for i, op in enumerate(comparisons["operators"]):
        if i:
            press(page, "#credit-op", "ArrowDown")
        assert page.locator("#compare-sql mark").text_content() == op
        assert page.locator("#compare-sql").evaluate("e => e.scrollWidth <= e.clientWidth")
        cells = []
        for row in comparisons["rows"]:
            flag = row[3 + i]
            cells.extend([str(row[0]), row[1], "Missing" if row[2] else "Listed", "NULL" if flag is None else str(flag)])
        assert page.locator("#credit-pairs td").all_text_contents() == cells
        ids = [[60, 61, 62], [60, 61, 62, 63], [], list(range(64, 71))][i]
        assert page.locator("#credit-pairs .hit td:first-child").all_text_contents() == list(map(str, ids))
        assert page.inner_text("#credit-matches") == f"{len(ids)} of 11 tracks match"
        fits(page)
    press(page, "#compare-credits summary")
    press(page, '#engines a[href="#radio"]')
    page.wait_for_url(url + "coverage.html#radio")
    page.locator("#radio[open] #rotation li").first.wait_for()
    radio = json.loads((SITE / "radio.json").read_text())
    assert [slot["ms"] for slot in radio["slots"]] == list(range(180000, 300001, 15000))
    for i, slot in enumerate(radio["slots"]):
        if i:
            press(page, "#airtime", "ArrowRight")
        ms = slot["ms"]
        assert page.locator("#slot-time").text_content() == f"{ms//60000}:{ms%60000//1000:02d}"
        sql = radio["sql"].replace("?", str(ms), 2).replace("?", "3")
        assert page.locator("#radio-sql").text_content() == sql
        assert page.locator("#radio-sql").evaluate("(e) => e.scrollWidth <= e.clientWidth")
        for item, (_, track, record, length, left) in zip(page.locator("#rotation li").all(), slot["rows"], strict=True):
            assert length + left == ms
            assert item.locator("strong").text_content() == track
            assert item.locator("span").text_content() == record
            assert item.locator("small").text_content() == f"{length//60000}:{length%60000/1000:06.3f} · {left} ms left"
        fits(page)
    press(page, "#radio summary")
    press(page, '#engines a[href="#rates"]')
    page.wait_for_url(url + "coverage.html#rates")
    page.locator("#rates[open] #rate-sql mark").wait_for()
    rates = json.loads((SITE / "rates.json").read_text())
    for i, song in enumerate(rates["songs"]):
        if i:
            press(page, "#rates input:checked", "ArrowRight")
        assert page.locator("#rates input:checked + label").text_content() == song["title"]
        title = "'" + song["title"].replace("'", "''") + "'"
        assert page.locator("#rate-sql").text_content() == rates["sql"].replace("?", title)
        bars = page.locator("#rate-chart li")
        assert bars.count() == len(song["rows"])
        for bar, (recording_album, size, ms, rate) in zip(bars.all(), song["rows"], strict=True):
            mins, rest = divmod(ms, 60000)
            assert rate == size // ms
            assert bar.locator("strong").text_content() == recording_album
            assert bar.locator("span").text_content() == f"{mins}:{rest/1000:06.3f} · {size/1e6:.2f} MB · {rate} kB/s"
            assert bar.evaluate("e => e.style.getPropertyValue('--rate')") == f"{100*rate/40:g}%"
        assert page.locator("#rate-sql").evaluate("(e) => e.scrollWidth <= e.clientWidth")
        press(page, "#rate-limit", "Space")
        expected_albums = [row[0] for row in song["rows"] if row[3] < 25]
        assert page.locator("#rate-chart strong").all_text_contents() == expected_albums
        assert page.locator("#rate-sql").text_content() == rates["compact"].replace("?", title, 1).replace("?", "25")
        assert page.locator("#rate-sql").evaluate("(e) => e.scrollWidth <= e.clientWidth")
        press(page, "#rate-limit", "Space")
        assert bars.count() == len(song["rows"])
    press(page, "#rates summary")
    press(page, '#engines a[href="#count-pages"]')
    page.wait_for_url(url + "coverage.html#count-pages")
    page.locator("#count-pages[open] #count-sql").wait_for()
    counts = json.loads((SITE / "counts.json").read_text())
    for i, case in enumerate(counts):
        if i:
            press(page, "#count-pages input:checked", "ArrowRight")
        values = [" · ".join(str(n) for [n] in case[key]) or "No rows" for key in ("sqlite", "turso")]
        assert page.locator("#count-pages td").all_text_contents() == [values[0], *values]
        assert page.locator("#count-pages td.different").count() == int(i != 0)
        args = iter(case["params"])
        assert page.locator("#count-sql").text_content() == re.sub(r"\?", lambda _: str(next(args)), case["sql"])
        assert f'{case["visits"]} ' in page.inner_text("#count-work")
        fits(page)
    press(page, "#count-pages summary")
    press(page, '#engines a[href="#playlist-lengths"]')
    page.wait_for_url(url + "coverage.html#playlist-lengths")
    page.locator("#playlist-lengths[open] tbody tr").first.wait_for()
    lengths = json.loads((SITE / "search.json").read_text())["lengths"]
    assert len(lengths["cases"]) == 3
    for i, case in enumerate(lengths["cases"]):
        if i:
            press(page, "#playlist-lengths input:checked", "ArrowRight")
        values = ["NULL" if v is None else str(v) for v in case["params"]]
        assert page.locator("#lengths-sql mark").all_text_contents() == values
        assert page.inner_text("#lengths-sql") == lengths["sql"].replace("?", "{}").format(*values)
        flags = {None: "NULL", 0: "No", 1: "Yes"}
        expected = [cell for a, b, n, missing in case["rows"] for cell in (flags[a], flags[b], str(n), str(missing))]
        assert page.locator("#playlist-lengths td").all_text_contents() == expected
        assert ("One of", "other nine", "Every duration")[i] in page.inner_text("#lengths-note")
        fits(page)
    press(page, "#playlist-lengths summary")
    press(page, '#engines a[href="#inventory"]')
    page.wait_for_url(url + "coverage.html#inventory")
    page.locator("#inventory[open] tbody tr").first.wait_for()
    for text in ("10 index pages", "58 table pages", "3,503 entries"):
        assert text in page.inner_text("#inventory")
    inventory = json.loads((SITE / "search.json").read_text())["inventory"]
    for i, n in enumerate(("15,607", "0")):
        if i:
            press(page, "#inventory input:checked", "ArrowRight")
        assert page.locator("#inventory input:checked + label").text_content() == ("COUNT(column)", "COUNT(*)")[i]
        assert page.inner_text("#inventory-work") == f"{n} records decoded · 120 page visits"
        expected = [v for row in inventory["rows"]
                    for v in (row["name"], f'{row["count"]:,}', f'{row["decoded"][i]:,}')]
        assert page.locator("#inventory td").all_text_contents() == expected
        assert "".join(page.inner_text("#inventory-sql").split()) == "".join(inventory["examples"][i].split())
        assert page.locator("#inventory pre").evaluate("(node) => node.scrollWidth <= node.clientWidth")
        fits(page)
    press(page, "#inventory summary")
    press(page, '#engines a[href="#library"]')
    page.wait_for_url(url + "coverage.html#library")
    page.locator("#library[open] #library-sql mark").wait_for()
    search = json.loads((SITE / "search.json").read_text())
    for i, case in enumerate(search["pages"]):
        if i:
            press(page, "#library input:checked", "ArrowRight")
        assert page.locator("#library th").all_text_contents() == case["columns"]
        assert page.locator("#library td").all_text_contents() == [str(x) for row in case["rows"] for x in row]
        args = iter(case["params"])
        sql = re.sub(r"\?", lambda _: repr(next(args)), search["sql"])
        assert page.locator("#library-sql").text_content() == sql
        assert page.inner_text("#library-sql mark") == sql.splitlines()[-1]
        work = case["work"]
        assert f'{work["decoded"]:,} records in {work["pages"]} page visits' in page.inner_text("#library-work")
        fits(page)
    press(page, "#library summary")
    press(page, '#engines a[href="#title-sets"]')
    page.wait_for_url(url + "coverage.html#title-sets")
    page.locator("#title-sets[open] #set-sql mark").first.wait_for()
    for i, case in enumerate(search["sets"]):
        if i:
            press(page, "#title-sets input:checked", "ArrowRight")
        assert page.inner_text("#title-count") == f'{len(case["rows"])} titles'
        assert page.locator("#title-rows td").all_text_contents() == [title for [title] in case["rows"]]
        args = iter(case["params"])
        assert page.locator("#set-sql").text_content() == re.sub(r"\?", lambda _: str(next(args)), case["sql"])
        assert page.locator("#set-sql mark").all_text_contents() == re.findall("INTERSECT|EXCEPT", case["sql"])
        if i == 0:
            press(page, "#title-rows", "End")
        else:
            assert page.locator("#title-rows").evaluate("(box) => box.scrollTop") == 0
        fits(page)
    press(page, "#title-sets summary")
    press(page, '#engines a[href="#spelling"]')
    page.wait_for_url(url + "coverage.html#spelling")
    page.locator("#spelling[open] #spelling-sql mark:first-of-type").wait_for()
    press(page, "#engines summary", "Enter")
    assert not page.locator("#engines").evaluate("(box) => box.open")
    spelling = json.loads((SITE / "spelling.json").read_text())
    sql = spelling["sql"].replace("?", str(spelling["params"][0]))
    songs = page.locator("#spelling-song")
    assert songs.locator("option").count() == 8
    for first in dict.fromkeys(row[3] for row in spelling["rows"]):
        songs.select_option(str(first))
        tracks = [row for row in spelling["rows"] if row[3] == first]
        for slot, name in ((2, "folded"), (4, "exact")):
            if not page.locator(f"#{name}").is_checked():
                press(page, "#spelling input:checked", "ArrowRight")
            assert page.locator("#spelling-sql").text_content() == sql
            assert page.locator("#spelling-sql mark").all_text_contents() == [
                line for line in sql.splitlines() if name in line]
            groups = {}
            for row in tracks:
                groups.setdefault(row[slot + 1], []).append(row)
            sections = page.locator("#spelling-groups section")
            assert sections.count() == len(groups)
            for i, group in enumerate(groups.values()):
                section = sections.nth(i)
                count = group[0][slot]
                assert section.locator("strong").inner_text() == f"{count} recording" + ("s" if count > 1 else "")
                assert section.locator("span").all_text_contents() == [str(v) for row in group for v in row[:2]]
                assert section.locator("mark").count() >= count
            fits(page)
    visit(page, url + "coverage.html#neighbors", "#neighbors[open] #track-sql mark")
    assert page.locator("#track-sql").text_content() == album["sql"].replace("?", str(album["params"][0]))
    assert page.locator('#neighbors a[href$="/docs/indexes.md#filtering-before-a-join"]').is_visible()
    assert "from 60 to 6" in page.inner_text("#neighbors")
    for i, (track, *titles) in enumerate(album["rows"]):
        if i:
            press(page, "#next-track")
        assert page.inner_text("#track-id") == f"{i+1} of 10 · TrackId {track}"
        assert page.locator("#neighbors dd").all_text_contents() == [x or "NULL" for x in titles]
        assert page.locator("#previous-track").is_disabled() == (i == 0)
        assert page.locator("#next-track").is_disabled() == (i == 9)
    press(page, "#previous-track")
    assert page.inner_text("#track-title") == album["rows"][-2][1]
    around = json.loads((SITE / "around.json").read_text())
    press(page, "#adjacent", "ArrowRight")
    assert page.locator("#track-sql").text_content() == around["sql"].replace("?", str(around["params"][0]))
    assert page.inner_text("#track-title") == around["rows"][-2][1]
    for i, (track, name, opening, closing, count) in enumerate(around["rows"]):
        press(page, f"#track-strip button:nth-child({i+1})")
        assert page.inner_text("#track-id") == f"{i+1} of 10 · TrackId {track} · {count} songs"
        assert page.locator("#neighbors dd").all_text_contents() == [name, opening, closing]
        assert page.inner_text("#track-strip [aria-pressed=true]") == str(track)
        assert page.locator("#track-strip .included").count() == count
    changes = json.loads((SITE / "changes.json").read_text())
    press(page, "#moving", "ArrowRight")
    assert page.locator("#track-sql").text_content() == changes["sql"].replace("?", str(changes["params"][0]))
    assert page.inner_text("#track-sql mark") == "  Milliseconds - lag(Milliseconds)\n  OVER play AS change_ms"
    for i, (track, name, ms, delta) in enumerate(changes["rows"]):
        press(page, f"#track-strip button:nth-child({i+1})")
        assert [track, name] == album["rows"][i][:2]
        assert delta == (ms - changes["rows"][i-1][2] if i else None)
        label = f"{delta:,} ms" if i else "NULL"
        assert page.locator("#neighbors dd").all_text_contents() == [name, f"{ms:,} ms", label]
        ids = [str(r[0]) for r in album["rows"][max(0, i-1):i+1]]
        assert page.locator("#track-strip .included").all_text_contents() == ids
        if track == 6:
            assert "138.057 seconds shorter than track 1" in page.inner_text("#track-note")
        fits(page)
    jumps = json.loads((SITE / "jumps.json").read_text())
    press(page, "#delta", "ArrowRight")
    statement = jumps["sql"]
    for param in jumps["params"]:
        statement = statement.replace("?", str(param), 1)
    assert page.locator("#track-sql").text_content() == statement
    assert page.inner_text("#track-sql mark") == "  lead(TrackId, Milliseconds / 60000)\n  OVER play AS destination"
    for i, (track, name, ms, target) in enumerate(jumps["rows"]):
        press(page, f"#track-strip button:nth-child({i+1})")
        assert [track, name, ms] == changes["rows"][i][:3]
        j = i + ms // 60000
        hit = j < len(album["rows"])
        assert target == (album["rows"][j][0] if hit else None)
        label = f"Track {target} · {album['rows'][j][1]}" if hit else "NULL"
        assert page.inner_text("#track-after") == label
        assert page.locator("#next-track").is_disabled() == (not hit)
        ids = [str(track), str(target)] if hit else [str(track)]
        assert page.locator("#track-strip .included").all_text_contents() == ids
        fits(page)
    press(page, "#track-strip button:first-child")
    for target in (10, 14):
        press(page, "#next-track")
        assert page.inner_text("#track-strip [aria-pressed=true]") == str(target)
    assert page.inner_text("#track-after") == "NULL"
    press(page, "#jump", "ArrowRight")
    assert page.inner_text("#track-after") == "NULL"
    filters = json.loads((SITE / "filter.json").read_text())
    visit(page, url + "coverage.html#filter", "#filter[open] #filter-sql mark")
    for name, ids, count, clause in (
        ("filter", [10, 11, 12], 2, "FILTER (WHERE Milliseconds >= 240000)"),
        ("where", [1, 10, 12], 3, "AND Milliseconds >= 240000"),
        ("sum", [10, 11, 12], 2, "sum(Milliseconds >= 240000) OVER w AS long_tracks"),
        ("count", [10, 11, 12], 3, "count(Milliseconds >= 240000) OVER w AS known_lengths"),
    ):
        run = filters[name]
        statement = run["sql"]
        for value in run["params"]:
            statement = statement.replace("?", str(value), 1)
        assert page.locator("#filter-sql").text_content() == statement
        assert page.inner_text("#filter-result") == ("Known" if name == "count" else "Long")
        assert page.inner_text("#filter-sql mark") == clause
        cells = [v for i, ms, n in run["rows"] for v in [str(i), f"{ms//60000}:{ms//1000%60:02d}", str(n)]]
        assert page.locator("#filter-rows :is(th,td)").all_text_contents() == cells
        assert page.locator("#filter-rows :is(.inside,.next) th").all_text_contents() == list(map(str, ids))
        assert page.locator("#filter-rows .skipped th").all_text_contents() == (["11"] if name == "filter" else [])
        assert page.inner_text("#filter-rows .next td:last-child") == str(count)
        assert f"count of {count}." in page.inner_text("#filter-note")
        fits(page)
        press(page, "#filter input:checked", "ArrowRight")
    visit(page, url + "coverage.html#picks", "#picks[open] #picks-sql mark")
    for cutoff, ids in (("360000", "[]"), ("240000", "[1,10,12,14]")):
        run = filters["picks"][cutoff]
        assert page.locator("#picks-sql").text_content() == run["sql"].replace("?", cutoff)
        assert page.inner_text("#picks-sql mark") == f"FILTER (WHERE Milliseconds >= {cutoff})"
        cells = [str(v) if v is not None else "NULL" for row in run["rows"] for v in row]
        assert page.locator("#picks-rows :is(th,td)").all_text_contents() == cells
        assert page.locator("#picks-rows .next td:last-child").all_text_contents() == [ids, "NULL"]
        assert ("empty" in page.inner_text("#picks-note")) == (ids == "[]")
        fits(page)
        press(page, "#picks input:checked", "ArrowLeft")
    totals = json.loads((SITE / "totals.json").read_text())
    visit(page, url + "coverage.html#totals", "#totals[open] #title-stats table")
    for album in ("100", "112", "1", "0"):
        run = totals["albums"][album]
        assert page.inner_text("#title-sql") == totals["sql"].replace("?", album)
        assert page.locator("#title-stats td").all_text_contents() == [
            "NULL" if n is None else str(n) for n in run["totals"]]
        tracks = [str(x) for i, (_, name, value) in enumerate(run["tracks"])
                  for x in (name, value, run["windows"][i][0])]
        assert page.locator("#title-list td").all_text_contents() == (tracks or ["No rows"])
        assert page.inner_text("#title-note")
        press(page, "#totals input:checked", "ArrowRight")
    elements = json.loads((SITE / "elements.json").read_text())
    visit(page, url + "coverage.html#records", "#records[open] #record-sql mark")
    for name, token in (("IDs", "'id'"), ("details", "'title'"), ("ends", "json_extract"), ("scan", "NOT INDEXED")):
        run = elements["records"][name]
        sql = run["sql"].replace("?", str(run["params"][0]))
        assert page.locator("#record-sql").text_content() == sql
        assert page.inner_text("#record-sql mark").startswith(token)
        value = run["rows"][0][0]
        rows = json.loads(value)
        assert json.loads(page.inner_text("#record-result")) == (rows if name == "ends" else rows[0])
        assert page.inner_text("#record-bytes") == f"{len(value.encode())} bytes"
        assert page.inner_text("#record-caption") == ("Both titles" if name == "ends" else "First of ten tracks")
        fits(page)
        cost = run["work"]
        assert page.locator("#record-pages i.read").count() == cost["pages"]
        assert page.inner_text("#record-work") == f"{cost['pages']} page visits · {cost['decoded']:,} records decoded"
        press(page, "#records input:checked", "ArrowRight")
    visit(page, url + "coverage.html#playlist-cuts", "#playlist-cuts[open] #playlist-sql mark")
    titles = [track["title"] for track in json.loads(elements["records"]["details"]["rows"][0][0])]
    # Request names also turn into fragment IDs after the data loads.
    ids = page.locator("[id]").evaluate_all("nodes => nodes.map(node => node.id)")
    assert len(set(ids)) == len(ids), "duplicate coverage fragment"
    for (first, second), run in zip([(1, 3), (3, 1), (1, 1)], elements["playlist"], strict=True):
        sql = run["sql"].replace("?", "1")
        assert page.locator("#playlist-sql").text_content() == sql
        assert page.inner_text("#playlist-sql mark") == f"'$[{first}]', '$[{second}]'"
        expected = titles.copy()
        removed = [expected.pop(first), expected.pop(second)]
        assert removed == run["removed"]
        assert json.loads(run["rows"][0][0]) == expected
        cells = page.locator("#playlist-rows tr")
        assert cells.count() == len(titles)
        for i, title in enumerate(titles):
            after = f"Cut {removed.index(title)+1}" if title in removed else str(expected.index(title))
            assert cells.nth(i).locator("td").all_text_contents() == [str(i), title, after]
        assert page.locator("#playlist-rows del").all_text_contents() == [t for t in titles if t in removed]
        old = titles.index(removed[1])
        move = f"moves from {old} to {second}" if old != second else f"stays at {old}"
        assert page.inner_text("#playlist-note") == f"Cut “{removed[0]}” first. “{removed[1]}” {move}."
        assert page.inner_text("#playlist-work") == "8 songs left · 4 page visits · file unchanged"
        press(page, "#playlist-cuts input:checked", "ArrowRight")
    visit(page, url + "coverage.html#discs", "#discs[open] #disc-sql mark")
    discs = elements["discs"]
    for run in discs["runs"]:
        root = "'" + run["root"] + "'"
        query = discs["sql"].replace("?", "'" + discs["request"] + "'", 1).replace("?", root)
        assert page.locator("#disc-sql").text_content() == query
        assert page.inner_text("#disc-sql mark") == root
        cells = page.locator("#disc-rows tbody tr")
        expected = [[str(v) if v is not None else "NULL" for v in row] for row in run["rows"]]
        assert [row.locator("td").all_text_contents() for row in cells.all()] == (expected or [["No rows"]])
        pages, count = run["work"]["pages"], run["work"]["decoded"]
        unit = "record" if count == 1 else "records"
        assert page.inner_text("#disc-work") == f"{pages} page visits · {count} {unit} decoded"
        assert page.inner_text("#disc-note")
        press(page, "#discs input:checked", "ArrowRight")
    visit(page, url + "coverage.html#elements", "#elements[open] #element-sql mark")
    for name, highlight, first in [
        ("nested arrays", "-> '$'", 2), ("quoted arrays", "->> '$'", "["),
        ("format each", "json_pretty(ids,'  ')", "["), ("format last", "json_pretty(json_group_array(", 2),
    ]:
        run = elements[name]
        statement = run["sql"]
        for value in run["params"]:
            statement = statement.replace("?", str(value), 1)
        assert page.locator("#element-sql").text_content() == statement
        assert page.locator("#element-sql mark").text_content() == highlight
        assert page.locator("#element-result").text_content() == run["rows"][0][0]
        assert page.inner_text("#element-note")
        assert page.inner_text("#element-first") == "// " + json.dumps(first)
        assert json.loads(run["rows"][0][0])[1][0] == first
        press(page, "#elements input:checked", "ArrowRight")
    albums = json.loads((SITE / "albums.json").read_text())
    check_album_sizes(page, url, albums["sizes"])
    check_album_credits(page, url, albums["credits"])
    check_billing_states(page, url)
    check_title_range(page, url)
    check_country_ranges(page, url)
    visit(page, url + "coverage.html#duration", "#duration[open] #duration-sql mark")
    for name, over in (("whole minutes", ["1", "4"]), ("exact time", [])):
        run = albums[name]
        statement = run["sql"]
        for value in run["params"]:
            statement = statement.replace("?", str(value), 1)
        assert page.locator("#duration-sql").text_content() == statement
        assert page.inner_text("#duration-sql mark") == statement.splitlines()[-2]
        cells = [str(x) for album, songs, minutes, ms in run["rows"]
                 for x in (album, songs, f"{minutes}:{ms/1000:06.3f}")]
        assert page.locator("#duration-rows :is(th,td)").all_text_contents() == cells
        assert page.locator("#duration-rows .next th").all_text_contents() == over
        assert ("415 milliseconds" in page.inner_text("#duration-note")) == bool(over)
        fits(page)
        press(page, "#duration input:checked", "ArrowRight")
    visit(page, url + "coverage.html#albums", "#albums[open] #album-sql mark")
    for name, previous, clause, current, prior, answer in (
        ("all albums", 4, "HAVING count(*) >= 1", "Songs", "Songs", 4),
        ("long albums", 1, "HAVING count(*) >= 10", "Songs", "Songs", 1),
        ("filtered songs", 4, "FILTER (WHERE Milliseconds >= 240000) AS long_songs,", "4 min+", "Songs", 8),
        ("long songs only", 4, "WHERE Milliseconds >= 240000", "4 min+", "4 min+", 7),
    ):
        run = albums[name]
        statement = run["sql"]
        for value in run["params"]:
            statement = statement.replace("?", str(value), 1)
        assert page.locator("#album-sql").text_content() == statement
        assert page.inner_text("#album-sql mark") == clause
        assert page.locator("#album-sql").evaluate("el => el.scrollWidth <= el.clientWidth")
        assert page.inner_text("#album-songs") == current
        assert page.inner_text("#previous-songs") == prior
        assert page.inner_text("#album-rows .next .answer") == str(answer)
        cells = ["NULL" if x is None else str(x) for row in run["rows"] for x in row]
        assert page.locator("#album-rows :is(th,td)").all_text_contents() == cells
        assert page.inner_text("#album-rows .next td:nth-child(3)") == str(previous)
        assert page.inner_text("#album-note").startswith(f"Album {previous} comes before album 5.")
        if name in ("all albums", "long albums"):
            assert "76 tracks takes 2 index pages" in page.inner_text("#album-reads")
        else:
            assert "3,503 tracks on 58 table pages" in page.inner_text("#album-reads")
        fits(page)
        press(page, "#albums input:checked", "ArrowRight")
    check_imports(page, url)
    check_resume(page, url)
    ties = json.loads((SITE / "ties.json").read_text())
    visit(page, url + "coverage.html#ties", "#ties[open] #tie-sql mark")
    statement = ties["sql"].replace("?", str(ties["params"][0]))
    for i, name in enumerate(("rank", "dense", "range", "rows")):
        assert page.inner_text("#tie-column") == name
        assert page.locator("#tie-column").evaluate("(x) => getComputedStyle(x).whiteSpace") == "nowrap"
        assert page.locator("#tie-sql").text_content() == statement
        assert page.locator("#tie-sql mark").text_content() == statement.splitlines()[i+1]
        cells = [value for row in ties["rows"] for value in (row[0], f"{row[1]:,}", str(row[i+2]))]
        assert page.locator("#tie-rows :is(th,td)").all_text_contents() == cells
        highlighted = page.locator("#tie-rows .next td:last-child").all_text_contents()
        assert highlighted == [["7"], ["6"], ["6", "6"], ["5", "6"]][i]
        fits(page)
        press(page, "#ties input:checked", "ArrowRight")
    credits = json.loads((SITE / "credits.json").read_text())
    visit(page, url + "coverage.html#credit-list", "#credit-list[open] #exclusion-sql:not(:empty)")
    assert [case["count"] for case in credits["exclusions"]] == [0, 228]
    for i, case in enumerate(credits["exclusions"]):
        assert page.inner_text("#excluded") == f"{case['count']} artists"
        assert page.locator("#exclusion-sql").text_content() == case["sql"].replace("?", str(case["params"][0]))
        assert page.locator("#exclusion-sql mark").count() == i
        assert page.inner_text("#exclusion-note")
        fits(page)
        press(page, "#credit-list input:checked", "ArrowRight")
    visit(page, url + "coverage.html#missing-credits", "#missing-credits[open] #gap-sql mark")
    assert page.locator("#missing-credits input").count() == len(credits["orders"]) == 6
    assert credits["orders"][-2]["rows"] == credits["orders"][-1]["rows"]
    for run in credits["orders"]:
        sql = run["sql"].replace("?", str(run["params"][0]))
        assert page.locator("#gap-sql").text_content() == sql
        assert page.inner_text("#gap-sql mark") == sql.splitlines()[2 if "INDEXED" in sql else 3]
        assert page.locator("#gap-rows th").all_text_contents() == run["columns"]
        cells = page.locator("#gap-rows tbody tr")
        expected = [[str(v) for v in row] for row in run["rows"]]
        assert [row.locator("td").all_text_contents() for row in cells.all()] == expected
        assert page.locator("#gap-rows .missing").count() == sum(row[2] for row in run["rows"])
        pages, count = run["work"]["pages"], run["work"]["decoded"]
        assert page.inner_text("#gap-work") == f"{pages} page visits · {count:,} records decoded"
        assert page.locator("#gap-pages .read").count() == pages
        assert page.locator("#gap-pages i").count() == 58
        assert page.inner_text("#gap-note")
        assert page.locator("#missing-credits fieldset").evaluate("(el) => el.scrollWidth <= el.clientWidth")
        assert page.locator("#gap-rows").evaluate("(el) => el.scrollWidth <= el.clientWidth")
        press(page, "#missing-credits input:checked", "ArrowRight")
    visit(page, url + "coverage.html#credits", "#credits[open] #credit-sql mark")
    for case in credits["cases"]:
        ids = ", ".join(map(str, case["ids"]))
        assert page.inner_text("#credit-sql") == credits["sql"].replace("?, ?, ?", ids)
        assert page.inner_text("#credit-work") == f"{sum(n for _, n in case['work'])} records decoded"
        for i, (pages, count) in enumerate(case["work"]):
            tree = page.locator("#credit-trees li").nth(i)
            assert tree.locator(".read").count() == count
            assert f"{pages} pages" in tree.inner_text()
        values = [value for row in case["rows"] for value in row]
        assert page.locator("#credit-rows td").all_text_contents() == (values or ["No rows"])
        fits(page)
        press(page, "#credits input:checked", "ArrowRight")
    limits = json.loads((SITE / "limits.json").read_text())
    visit(page, url + "coverage.html#limit", "#limit[open] #limit-sql mark")
    assert page.locator("#limit-4").is_checked()
    assert page.locator("#limit-grid i").count() == 100
    for plan in limits:
        # Native radio groups use the arrow keys to move one option.
        for limit, (decoded, pages) in enumerate(plan["work"], start=1):
            if limit == 1:
                press(page, "#limit-1", "Space")
            else:
                press(page, "#limit .amount :checked", "ArrowRight")
            assert page.locator(f"#limit-{limit}").is_checked()
            assert page.inner_text("#limit-sql") == plan["sql"].replace("?", str(limit))
            assert page.inner_text("#limit-work") == f"{decoded} tracks read · {pages} pages"
            rows = plan["rows"][:limit]
            assert page.locator("#limit-rows li").all_text_contents() == [str(i)+s for i, s in rows]
            assert page.locator("#limit-grid .read").count() == decoded
            hits = page.locator("#limit-grid .returned.read").evaluate_all(
                "(xs) => xs.map(x => Array.from(x.parentNode.children).indexOf(x)+1)")
            assert hits == sorted(i for i, _ in rows)
            fits(page)
        press(page, "#limit input[name=sequence]:checked", "ArrowRight")
    artists = json.loads((SITE / "artists.json").read_text())
    visit(page, url + "coverage.html#self-titled", "#self-titled[open] #artist-sql mark:first-of-type")
    for slot, (grid, total) in enumerate([("artists", 275), ("album-map", 347)]):
        assert page.locator(f"#{grid} i").count() == total
        hits = page.locator(f"#{grid} .hit").evaluate_all(
            "(xs) => xs.map(x => [Array.from(x.parentNode.children).indexOf(x)+1, x.title])")
        assert hits == sorted([hit[slot], hit[2]] for hit in artists["hits"])
    for mode in ("FULL", "LEFT", "RIGHT"):
        for clause in ("AND", "WHERE"):
            plan = next(p for p in artists["plans"] if p["join"] == mode and p["filter"] == clause)
            assert page.locator("#artist-sql").text_content() == plan["sql"]
            assert page.locator("#artist-sql mark").all_text_contents() == [mode, clause]
            assert page.inner_text("#artist-count") == f"{plan['rows']} rows"
            assert page.inner_text("#artist-total") == f"{plan['artists']} artists"
            assert page.inner_text("#album-total") == f"{plan['albums']} albums"
            assert page.locator("#artists.filtered").count() == int(plan["artists"] == 11)
            assert page.locator("#album-map.filtered").count() == int(plan["albums"] == 11)
            press(page, "#self-titled input[name=clause]:checked", "ArrowRight")
        press(page, "#self-titled input[name=outer]:checked", "ArrowRight")
    example = json.loads((SITE / "unsold.json").read_text())
    visit(page, url + "coverage.html#tracks-never-sold", "#tracks-never-sold[open] #plan-sql")
    assert page.inner_text("#unsold") == f"{example['unsold']:,}"
    assert page.inner_text("#decoded") == f"{example['decoded']:,}"
    assert page.locator("#plan-3").is_checked()
    for i, plan in enumerate(example["plans"]):
        press(page, "#plans input:checked", "ArrowRight")
        assert page.locator(f"#plan-{i}").is_checked()
        assert page.inner_text(f"#plans label[for=plan-{i}] span") == f"{plan['pages']} pages"
        assert page.inner_text("#plan-sql") == plan["sql"]
    visit(page, url + "coverage.html#quiet-issues", "#quiet-issues[open] tbody tr:first-child td:first-child")
    assert page.inner_text("#quiet-issues td:first-child >> nth=0") == "8"
    visit(page, url + "coverage.html#album-totals", "#album-totals[open] tbody tr:first-child td:first-child")
    assert page.locator("#album-totals tbody tr").first.locator("td").all_text_contents() == ["1", "10", "2400415"]
    visit(page, url + "coverage.html#artist-totals", "#artist-totals[open] tbody tr:first-child td:first-child")
    assert page.locator("#artist-totals tbody tr").first.locator("td").all_text_contents() == ["90", "Iron Maiden", "21"]


def previous_demos(page, url):
    visit(page, url, "#fault")
    assert page.locator("header nav a").evaluate_all(
        "(links) => links.every(a => a.offsetHeight <= 1.5 * parseFloat(getComputedStyle(a).fontSize))")
    press(page, '.hero a[href="#why"]')
    assert page.url == url + "#why"
    page.wait_for_function("document.getElementById('why').getBoundingClientRect().top < innerHeight / 2")
    press(page, ".bits summary")
    assert page.locator("#digits").is_visible()
    for name, result, good, broken in (("bit", '[-129, "Titan"]', "−1", "−129"), ("cursor", "[128, 0]", "42", "0")):
        press(page, f"[data-case={name}]")
        assert page.inner_text("#stored") == page.inner_text("#decoded") == good
        press(page, "#fault")
        assert page.inner_text("#result") == result
        assert page.inner_text("#stored") == good and page.inner_text("#decoded") == broken
        assert page.inner_text("#status") == "Rejected change"
        press(page, "#fault")
        assert page.inner_text("#status") == "Checked reader"
        assert page.inner_text("#decoded") == good
    visit(page, url + "blob.html", "#readbytes")
    for field, count in (("all", "4,206,692"), ("title", "8,292"), ("tail", "16,484")):
        press(page, f"[data-field={field}]")
        assert page.inner_text("#readbytes") == count


def main():
    if not __debug__:
        raise SystemExit("Run without -O to check assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="check rattlesql.dev after Pages deploys")
    parser.add_argument("--releases", action="store_true", help="check the status table, releases and queue replays")
    args = parser.parse_args()
    with serve(args.live) as url, sync_playwright() as api:
        if args.live:
            check_deployment(url)
        browser = api.chromium.launch(executable_path=shutil.which("chromium"))
        for width in (1280, 830, 820, 390, 320):
            page = browser.new_page(viewport={"width": width, "height": 910})
            page.set_default_timeout(12000)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            if not args.releases:
                moons(page, url)
                middle(page, url)
            progress(page, url)
            trial_replay(page, url)
            release_replay(page, url)
            full_leaf(page, url)
            index_split(page, url)
            page_reuse(page, url)
            root_split(page, url)
            if not args.releases:
                transfer(page, url)
                flight(page, url)
                wal(page, url)
                previous_demos(page, url)
                coverage(page, url)
            assert not errors, errors
            checks = "progress, releases and queue replays" if args.releases else "all website checks"
            print(f"{width}px · {checks} passed", flush=True)
            page.close()
        if not args.releases:
            still(browser, url)
        browser.close()


if __name__ == "__main__":
    main()
