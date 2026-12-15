"""Tests for the file check and state handling in archive.py, against a fake Wayback Machine on localhost.
Run: python3 -m unittest discover tests"""
import http.server, json, os, re, sys, threading, time, unittest, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import archive

# fake captures: (ts, url) -> (status, content type, body or redirect target url)
CAPTURES = {}
# fake CDX index: url -> rows of (ts, original, status, mimetype)
CDX = {}
CDX_FAIL = set()


class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        path = self.path
        if path.startswith("/cdx/search/cdx"):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)
            url = q["url"][0]
            if url in CDX_FAIL:
                self.send_response(503)
                self.end_headers()
                return
            rows = CDX.get(url, [])
            for f in q.get("filter", []):
                neg = f.startswith("!")
                field, val = f.lstrip("!").split(":", 1)
                i = 2 if field == "statuscode" else 3
                # the real CDX server matches filters as regular expressions
                rows = [r for r in rows if bool(re.fullmatch(val, r[i])) != neg]
            if q.get("limit") == ["-1"]:
                rows = rows[-1:]
            elif q.get("limit") == ["1"]:
                rows = rows[:1]
            fields = q.get("fl", ["timestamp,original"])[0].split(",")
            pick = {"timestamp": 0, "original": 1, "statuscode": 2, "mimetype": 3}
            body = json.dumps([fields] + [[r[pick[f]] for f in fields] for r in rows]).encode() if rows else b""
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        # /web/<ts>id_/<url>
        rest = path[len("/web/"):]
        ts, url = rest.split("id_/", 1)
        hit = CAPTURES.get((ts, url))
        if not hit:
            self.send_response(404)
            self.end_headers()
            return
        status, ctype, body = hit
        if status in (301, 302):
            self.send_response(status)
            self.send_header("Location", body)
            self.end_headers()
            return
        data = body.encode() if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class ArchiveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        archive.WB = f"http://127.0.0.1:{cls.srv.server_port}"
        archive.CDX_GAP = 0
        archive.PLAYBACK_GAP = 0
        archive.REFUSED_PAUSE = 0

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        CAPTURES.clear()
        CDX.clear()
        CDX_FAIL.clear()

    def wb(self, ts, url):
        return f"{archive.WB}/web/{ts}id_/{url}"

    # follow(): what the site's file link gives a visitor
    def test_follow_file_html_missing(self):
        CAPTURES[("20100101000000", "http://a.com/f.zip")] = (200, "application/zip", b"PK\x03\x04rest")
        CAPTURES[("20100101000000", "http://a.com/login")] = (200, "text/html", "<html>sign in</html>")
        CAPTURES[("20100101000000", "http://a.com/d?id=1")] = (302, "", self.wb("20100101000000", "http://a.com/f.zip"))
        CAPTURES[("20100101000000", "http://a.com/d?id=2")] = (302, "", self.wb("20100101000000", "http://a.com/login"))
        CAPTURES[("20100101000000", "http://a.com/d?id=3")] = (302, "", self.wb("20100101000000", "http://a.com/gone.zip"))
        self.assertEqual(archive.follow("http://a.com/f.zip", "20100101000000"), "file")
        self.assertEqual(archive.follow("http://a.com/d?id=1", "20100101000000"), "file")
        self.assertEqual(archive.follow("http://a.com/d?id=2", "20100101000000"), "html")
        self.assertEqual(archive.follow("http://a.com/d?id=3", "20100101000000"), "missing")
        self.assertEqual(archive.follow("http://a.com/nothing", "20100101000000"), "missing")

    def test_follow_html_sniffed_without_content_type(self):
        CAPTURES[("1", "http://a.com/x")] = (200, "application/octet-stream", "  <!DOCTYPE html><p>error")
        self.assertEqual(archive.follow("http://a.com/x", "1"), "html")

    def test_follow_redirect_loop_gives_up(self):
        CAPTURES[("1", "http://a.com/loop")] = (302, "", self.wb("1", "http://a.com/loop"))
        self.assertIsNone(archive.follow("http://a.com/loop", "1"))

    def test_follow_url_with_space_and_control_chars(self):
        CAPTURES[("1", "http://a.com/my%20skin%0A.zip")] = (200, "application/zip", b"PK")
        self.assertEqual(archive.follow("http://a.com/my skin\n.zip", "1"), "file")

    # vet_many(): the loop check() runs, with archive.org refusing connections
    def test_vet_many_stops_after_three_refusals(self):
        import socket
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()  # nothing listens there now: connections are refused
        saved, orig_save, orig_wb = [], archive.save, archive.WB
        archive.save = lambda name, obj: saved.append(name)
        archive.WB = f"http://127.0.0.1:{port}"
        try:
            st = {f"http://a.com/{i}.zip": {"ts": "1"} for i in range(10)}
            seen = []
            tally = archive.vet_many(list(st), st, {}, time.time() + 60, lambda u, got, sec: seen.append(got))
        finally:
            archive.save, archive.WB = orig_save, orig_wb
        self.assertEqual(len(seen), 3)
        self.assertTrue(all(g.startswith("unsure: URLError") for g in seen))
        self.assertTrue(all(s == {"ts": "1"} for s in st.values()))  # nothing changed
        self.assertTrue(saved)

    def test_vet_many_mixed(self):
        CAPTURES[("1", "http://a.com/ok.zip")] = (200, "application/zip", b"PK")
        st = {"http://a.com/ok.zip": {"ts": "1"}, "http://a.com/gone.zip": {"ts": "1"}}
        orig_save = archive.save
        archive.save = lambda name, obj: None
        try:
            tally = archive.vet_many(list(st), st, {}, time.time() + 60)
        finally:
            archive.save = orig_save
        self.assertEqual(tally, {"file": 1, "missing": 1})
        self.assertEqual(st["http://a.com/gone.zip"], {"ts": None, "lost": "1"})

    # direct file links for file hosts
    def test_direct_file(self):
        from lib import direct_file
        want = "https://drive.usercontent.google.com/download?id=17Mq37uVdZFWP2cbdY-IkfUVyGP1Sx8-B&export=download"
        for u in ("https://drive.google.com/open?id=17Mq37uVdZFWP2cbdY-IkfUVyGP1Sx8-B",
                  "https://drive.google.com/file/d/17Mq37uVdZFWP2cbdY-IkfUVyGP1Sx8-B/view?usp=sharing",
                  "http://docs.google.com/uc?export=download&id=17Mq37uVdZFWP2cbdY-IkfUVyGP1Sx8-B"):
            self.assertEqual(direct_file(u), want)
        self.assertEqual(direct_file("https://www.dropbox.com/s/k/a%20b.rar?dl=0"), "https://www.dropbox.com/s/k/a%20b.rar?dl=1")
        self.assertEqual(direct_file("http://dropbox.com/scl/fi/x/a.zip?rlkey=r"), "https://www.dropbox.com/scl/fi/x/a.zip?rlkey=r&dl=1")
        for u in (None, "", "http://a.com/x.zip", "https://drive.google.com/drive/folders/1abcdefghijklmnopqrstuvwxyz",
                  "https://dl.dropboxusercontent.com/u/1/a.exe"):
            self.assertIsNone(direct_file(u))

    # saving: pacing and order
    def test_pacer_recovers_after_a_block(self):
        p = archive.Pacer()
        self.assertEqual(p.after(False), 20)
        self.assertEqual(p.after(True), archive.COOLDOWN)  # first block: one cooldown
        self.assertEqual(p.gap, 30)
        self.assertEqual(p.after(True), 2 * archive.COOLDOWN)  # blocks close together: longer cooldown
        self.assertEqual(p.gap, 45)
        waits = [p.after(False) for _ in range(30)]
        self.assertEqual(waits[-1], 20)  # back at the floor after a clean stretch
        self.assertLess(sum(waits) / len(waits), 35)
        self.assertEqual(p.blocks, 0)
        for _ in range(10):
            p.after(True)
        self.assertEqual(p.gap, archive.GAP_MAX)
        self.assertEqual(p.after(True), 4 * archive.COOLDOWN)  # cooldown is capped

    def test_queue_order_mixes_pages_and_downloads_previews_last(self):
        kinds = {"http://a.com/p1": ("page", None), "http://a.com/p2": ("page", None), "http://a.com/f1.zip": ("download", None),
                 "http://b.com/f2.zip": ("download", None), "http://a.com/i.png": ("preview", None), "http://a.com/p3": ("page", None)}
        st = {u: {"ts": None} for u in kinds}
        st["http://a.com/p1"]["fails"] = 2
        order = archive.queue_order(list(kinds), kinds, st)
        self.assertEqual(order[-1], "http://a.com/i.png")
        self.assertLess(order.index("http://a.com/f1.zip"), 3)
        self.assertLess(order.index("http://b.com/f2.zip"), 3)
        self.assertEqual(sorted(order), sorted(kinds))
        pages = [u for u in order if kinds[u][0] == "page"]
        self.assertEqual(pages[-1], "http://a.com/p1")  # failed before: after the untried ones

    # vet(): what the check does with each answer
    def test_vet_good_file_marked(self):
        u = "http://a.com/f.zip"
        CAPTURES[("1", u)] = (200, "application/zip", b"PK")
        st = {u: {"ts": "1"}}
        self.assertEqual(archive.vet(u, st, "download"), "file")
        self.assertEqual(st[u], {"ts": "1", "vetted": "file"})

    def test_vet_uses_recorded_final_url(self):
        u, final = "http://a.com/d?id=9", "http://cdn.a.com/f.zip"
        CAPTURES[("5", final)] = (200, "application/zip", b"PK")
        st = {u: {"ts": "5", "u": final, "saved": 1}}
        self.assertEqual(archive.vet(u, st, "download"), "file")

    def test_vet_broken_redirect_takes_later_good_copy(self):
        # first capture: a redirect to a file that was never saved; a later capture of the same link holds the file
        u = "http://a.com/d?id=3"
        CAPTURES[("1", u)] = (302, "", self.wb("1", "http://a.com/gone.zip"))
        CDX[u] = [("1", u, "302", "text/html"), ("7", u, "200", "application/zip")]
        st = {u: {"ts": "1"}}
        self.assertEqual(archive.vet(u, st, "download"), "replaced")
        self.assertEqual(st[u], {"ts": "7", "was": "1", "vetted": "file"})

    def test_vet_login_page_takes_good_copy_not_html(self):
        u = "http://w.com/download/1"
        CAPTURES[("1", u)] = (200, "text/html", "<html>log in</html>")
        CDX[u] = [("1", u, "200", "text/html"), ("3", u, "200", "text/html")]
        st = {u: {"ts": "1"}}
        self.assertEqual(archive.vet(u, st, "download"), "html")
        self.assertEqual(st[u], {"ts": "1", "vetted": "html"})
        CDX[u].append(("2", u, "200", "application/x-zip-compressed"))
        CDX[u].sort()
        st = {u: {"ts": "1"}}
        self.assertEqual(archive.vet(u, st, "download"), "replaced")
        self.assertEqual(st[u]["ts"], "2")

    def test_vet_missing_requeues_and_keeps_fail_count(self):
        u = "http://a.com/f.zip"
        st = {u: {"ts": "1", "saved": 5, "fails": 1}}
        self.assertEqual(archive.vet(u, st, "download"), "missing")
        self.assertEqual(st[u], {"ts": None, "lost": "1", "fails": 1})

    def test_vet_lookup_failure_keeps_capture(self):
        u = "http://a.com/f.zip"
        CDX_FAIL.add(u)
        st = {u: {"ts": "1"}}
        self.assertIsNone(archive.vet(u, st, "download"))
        self.assertEqual(st[u], {"ts": "1"})

    def test_vet_page_html_is_fine(self):
        u = "http://a.com/page"
        CAPTURES[("1", u)] = (200, "text/html", "<html>skin</html>")
        st = {u: {"ts": "1", "saved": 1}}
        self.assertEqual(archive.vet(u, st, "page"), "html")
        self.assertEqual(st[u]["vetted"], "html")

    # a captured "checking your browser" page is neither the file nor the page
    CHALLENGE = "<!DOCTYPE html><html><head><title>Just a moment...</title></head><body>cf-chl-widget</body></html>"

    def test_follow_bot_check(self):
        u = "http://mf.com/?abc"
        CAPTURES[("1", u)] = (200, "text/html", self.CHALLENGE)
        CAPTURES[("2", u)] = (403, "text/html", self.CHALLENGE)
        CAPTURES[("3", u)] = (404, "text/html", self.CHALLENGE)
        CAPTURES[("4", u)] = (200, "text/html", "<html><title>Just a moment of your time: skins</title></html>")
        self.assertEqual([archive.follow(u, t) for t in "1234"], ["blocked", "blocked", "blocked", "html"])

    def test_vet_bot_check_page_takes_older_real_page(self):
        u = "http://mf.com/?abc"
        CAPTURES[("9", u)] = (403, "text/html", self.CHALLENGE)
        CDX[u] = [("5", u, "200", "text/html"), ("9", u, "403", "text/html")]
        st = {u: {"ts": "9", "saved": 1}}
        self.assertEqual(archive.vet(u, st, "page"), "replaced")
        self.assertEqual(st[u], {"ts": "5", "was": "9", "vetted": "html", "saved": 1})

    def test_vet_bot_check_with_nothing_better_is_marked(self):
        u = "http://mf.com/?abc"
        CAPTURES[("9", u)] = (200, "text/html", self.CHALLENGE)
        CDX[u] = [("9", u, "200", "text/html")]
        st = {u: {"ts": "9"}}
        self.assertEqual(archive.vet(u, st, "download"), "blocked")
        self.assertEqual(st[u], {"ts": "9", "vetted": "blocked"})

    def test_vet_takes_duplicate_capture_but_follows_it_next_run(self):
        # archive.org stores a repeat of an identical file as a "revisit" with no status of its own
        u = "http://dl.mf.com/x/f.rar"
        CAPTURES[("1", u)] = (302, "", self.wb("1", "http://mf.com/expired"))
        CDX[u] = [("1", u, "302", "text/html"), ("4", u, "-", "warc/revisit")]
        st = {u: {"ts": "1"}}
        self.assertEqual(archive.vet(u, st, "download"), "replaced")
        self.assertEqual(st[u], {"ts": "4", "was": "1"})
        self.assertTrue(archive.vet_due(u, {u: ("download",)}, st))

    def test_cdx_urls_finds_duplicate_capture(self):
        u, v = "http://dl.mf.com/x/f.rar", "http://dl.mf.com/y/g.rar"
        CDX[u] = [("4", u, "-", "warc/revisit")]
        CDX[v] = [("2", v, "404", "text/html"), ("6", v, "200", "application/x-rar")]
        got = archive.cdx_urls([u, v])
        self.assertEqual(got[archive.norm(u)], ("4", u))
        self.assertEqual(got[archive.norm(v)], ("6", v))

    def test_vet_due(self):
        old = time.time() - 3 * 86400
        kinds = {"d": ("download", "p"), "p": ("page", None), "q": ("page", None), "r": ("page", None), "v": ("preview", "p")}
        st = {"d": {"ts": "1"}, "p": {"ts": "1", "saved": old}, "q": {"ts": "1", "saved": old, "u": "x"},
              "r": {"ts": "1"}, "v": {"ts": "1", "saved": time.time()}}
        self.assertTrue(archive.vet_due("d", kinds, st))
        self.assertTrue(archive.vet_due("p", kinds, st))
        self.assertFalse(archive.vet_due("q", kinds, st))  # already recorded under its final url
        self.assertFalse(archive.vet_due("r", kinds, st))  # not ours: an old capture CDX found
        self.assertFalse(archive.vet_due("v", kinds, st))  # ours, but too recent
        st["d"]["vetted"] = "file"
        self.assertFalse(archive.vet_due("d", kinds, st))
        self.assertFalse(archive.vet_due("x", {"x": ("download", None)}, {"x": {"ts": "2"}}))

    # merge(): a run's findings must survive being merged into the state on main
    def merged(self, ours, theirs):
        box = {}
        orig_load, orig_save = archive.load, archive.save
        archive.load = lambda name: json.loads(json.dumps(ours))
        archive.save = lambda name, obj: box.setdefault("s", obj)
        path = os.path.join(os.path.dirname(__file__), "_theirs.json")
        try:
            with open(path, "w") as f:
                json.dump(theirs, f)
            archive.merge(path)
        finally:
            archive.load, archive.save = orig_load, orig_save
            os.remove(path)
        return box["s"]

    def test_merge_keeps_check_results(self):
        ours = {"lost": {"ts": "1"}, "rep": {"ts": "1"}, "vet": {"ts": "1"}, "newer": {"ts": "9"}}
        theirs = {"lost": {"ts": None, "lost": "1"}, "rep": {"ts": "7", "was": "1", "vetted": "file"},
                  "vet": {"ts": "1", "vetted": "html"}, "newer": {"ts": None, "lost": "1"}}
        m = self.merged(ours, theirs)
        self.assertEqual(m["lost"], {"ts": None, "lost": "1"})
        self.assertEqual(m["rep"], {"ts": "7", "was": "1", "vetted": "file"})
        self.assertEqual(m["vet"], {"ts": "1", "vetted": "html"})
        self.assertEqual(m["newer"], {"ts": "9"})  # main moved on since: keep main

    # poll_jobs(): record the url archive.org filed the capture under
    def test_poll_jobs_records_final_url(self):
        rows = [{"job_id": "j1", "status": "success", "timestamp": "20261215000000", "original_url": "https://cdn.a.com/f.zip"},
                {"job_id": "j2", "status": "success", "timestamp": "20261215000001", "original_url": "http://a.com/p"},
                {"job_id": "j3", "status": "pending"}]
        orig = archive.post
        archive.post = lambda *a, **k: rows
        try:
            st = {"http://a.com/d": {"ts": None, "lost": "1", "job": "j1"}, "http://a.com/p": {"ts": "1", "vetted": "html", "u": "old"}}
            left = archive.poll_jobs({"j1": "http://a.com/d", "j2": "http://a.com/p", "j3": "http://a.com/q"}, st, "k")
        finally:
            archive.post = orig
        self.assertEqual(left, {"j3": "http://a.com/q"})
        self.assertEqual(st["http://a.com/d"]["u"], "https://cdn.a.com/f.zip")
        self.assertEqual(st["http://a.com/d"]["ts"], "20261215000000")
        self.assertNotIn("lost", st["http://a.com/d"])
        self.assertNotIn("u", st["http://a.com/p"])
        self.assertNotIn("vetted", st["http://a.com/p"])


if __name__ == "__main__":
    unittest.main()
