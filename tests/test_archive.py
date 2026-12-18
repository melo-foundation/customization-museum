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
# a site's own pages, by path: (status, content type, body or redirect target url)
PAGES = {}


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
        # /web/<ts>id_/<url>, or a site's own page
        if path in PAGES:
            hit = PAGES[path]
        elif path.startswith("/web/"):
            rest = path[len("/web/"):]
            ts, url = rest.split("id_/", 1)
            hit = CAPTURES.get((ts, url))
        else:
            hit = None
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
        PAGES.clear()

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

    # check(): downloads on a host that has since let guests download are asked for again
    def test_requeue_opened(self):
        page = "https://www.wincustomize.com/explore/x/1/"
        old, ours, fresh, placeholder = (f"https://www.wincustomize.com/explore/x/{i}/download" for i in (1, 2, 3, 4))
        kinds = {page: ("page", None), old: ("download", page), ours: ("download", page), fresh: ("download", page), placeholder: ("download", page),
                 "http://a.com/old.zip": ("download", None)}
        st = {page: {"ts": "2015"}, old: {"ts": "20150415073216"}, ours: {"ts": "2015", "saved": 1}, fresh: {"ts": "20261218140539"},
              placeholder: {"ts": "2"}, "http://a.com/old.zip": {"ts": "2015"}}
        self.assertEqual(archive.requeue_opened(list(kinds), kinds, st), 1)
        self.assertEqual(st[old], {"ts": None, "lost": "20150415073216"})  # the sign-in era: back in the save queue
        self.assertEqual(st[ours], {"ts": "2015", "saved": 1})  # our own: vet() decides
        self.assertEqual(st[fresh], {"ts": "20261218140539"})  # since the host opened up
        self.assertEqual(st[placeholder], {"ts": "2"})
        self.assertEqual(st["http://a.com/old.zip"], {"ts": "2015"})  # another host
        self.assertEqual(st[page], {"ts": "2015"})  # a page, not a download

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

    # MediaFire: the file's link sits in the page's Download button and expires, so it is fetched and saved at once
    MF_PAGE = (b'<html><head><title>a</title></head><body><div class="download_link"><a class="input popsok" '
               b'aria-label="Download file" href="https://download1078.mediafire.com/TOK/qkey1/a%20b.zip" id="downloadButton" '
               b'rel="nofollow">Download</a></div></body></html>')

    def test_mf_link(self):
        # attribute order differs between MediaFire's page versions; a Wayback copy rewrites the host but keeps the path
        self.assertEqual(archive.mf_link(self.MF_PAGE), "https://download1078.mediafire.com/TOK/qkey1/a%20b.zip")
        self.assertEqual(archive.mf_link(b"<a id=\"downloadButton\" class='x' href='http://download940.mediafire.com/dk/qk/f.zip&amp;x=1'></a>"),
                         "http://download940.mediafire.com/dk/qk/f.zip&x=1")
        self.assertIsNone(archive.mf_link(b"<a href=\"http://x/\" id=\"downloadButton2\"><a class=\"dl\" href=\"http://y/\">"))
        self.assertIsNone(archive.mf_link(self.CHALLENGE.encode()))

    def test_mf_resolve(self):
        WB = archive.WB
        PAGES["/?abc"] = (301, "", f"{WB}/file/abc/a.zip/file")
        PAGES["/file/abc/a.zip/file"] = (200, "text/html", self.MF_PAGE)
        PAGES["/error.php"] = (404, "text/html", "<html>Invalid or Deleted File</html>")
        PAGES["/?del"] = (302, "", f"{WB}/error.php")
        PAGES["/file/bad/b.zip/file"] = (200, "text/html", b'<div class="MalwareAdvisory">File Access Blocked</div>')
        PAGES["/file/cf/c.zip/file"] = (200, "text/html", self.CHALLENGE)
        PAGES["/file/odd/d.zip/file"] = (200, "text/html", "<html><title>d</title></html>")
        PAGES["/file/cf403/e.zip/file"] = (403, "text/html", self.CHALLENGE)
        PAGES["/file/forbid/f.zip/file"] = (403, "text/html", "<html>no</html>")
        self.assertEqual(archive.mf_resolve(f"{WB}/?abc"), ("https://download1078.mediafire.com/TOK/qkey1/a%20b.zip", None))  # follows to the page
        self.assertEqual(archive.mf_resolve(f"{WB}/?del"), (None, "gone"))
        self.assertEqual(archive.mf_resolve(f"{WB}/file/bad/b.zip/file"), (None, "blocked"))
        self.assertEqual(archive.mf_resolve(f"{WB}/file/cf/c.zip/file"), (None, "bot check"))
        self.assertEqual(archive.mf_resolve(f"{WB}/file/odd/d.zip/file"), (None, "no download button"))
        self.assertEqual(archive.mf_resolve(f"{WB}/nothing"), (None, "gone"))  # 404
        self.assertEqual(archive.mf_resolve(f"{WB}/file/cf403/e.zip/file"), (None, "bot check"))  # a 403 that is the challenge
        self.assertEqual(archive.mf_resolve(f"{WB}/file/forbid/f.zip/file"), (None, "http 403"))

    def test_mf_page(self):
        # the legacy ?KEY link, which MediaFire's firewall refuses to datacenter addresses, asked for in the modern form
        for u in ("http://www.mediafire.com/?vr5ph8hxlyao5oc", "https://www.mediafire.com/?bwhz2iumxb41f8u", "http://www.mediafire.com/?xgjzdgexhe3g3hm#x"):
            self.assertEqual(archive.mf_page(u), f"https://www.mediafire.com/file/{u.split('?')[1].split('#')[0]}/x/file", u)
        for u in ("http://www.mediafire.com/download/lt1t3bwb97ts8r1/16547-548.zip", "https://www.mediafire.com/file/xtdpv4wfauhk3mp/corona.wmz/file",
                  "http://www.mediafire.com/file/bwhz2iumxb41f8u/ResidentEvil.zip", "http://a.com/?x", "http://www.mediafire.com/", "http://www.mediafire.com/error.php?errno=320"):
            self.assertEqual(archive.mf_page(u), u, u)

    def test_mf_due(self):
        page, link = "http://www.mediafire.com/?abc", "https://download1078.mediafire.com/TOK/abc/f.zip"
        now, old = time.time(), time.time() - 2 * 86400
        st = {page: {"ts": "2013"}}
        self.assertTrue(archive.mf_due(page, {}, st, now, "e"))  # nothing resolved yet
        self.assertFalse(archive.mf_due(page, {"e": link}, {page: {"ts": "2013"}, link: {"ts": "9"}}, now, "e"))  # not vetted yet: check() will
        self.assertFalse(archive.mf_due(page, {"e": link}, {page: {}, link: {"ts": "9", "vetted": "file"}}, now, "e"))
        self.assertFalse(archive.mf_due(page, {"e": link}, {page: {}, link: {"ts": None, "sent": now}}, now, "e"))  # just submitted
        self.assertTrue(archive.mf_due(page, {"e": link}, {page: {}, link: {"ts": None, "sent": old}}, now, "e"))  # came to nothing
        self.assertTrue(archive.mf_due(page, {"e": link}, {page: {}, link: {"ts": "9", "vetted": "html", "sent": old}}, now, "e"))  # an "expired" page
        self.assertFalse(archive.mf_due(page, {"e": link}, {page: {"gone": "404"}}, now, "e"))
        self.assertFalse(archive.mf_due(page, {"e": link}, {page: {"tries": archive.MF_TRIES}}, now, "e"))

    def test_expiring_links_are_left_to_mediafire(self):
        self.assertTrue(archive.EXPIRING.match("download1078.mediafire.com"))
        self.assertFalse(archive.EXPIRING.match("www.mediafire.com") or archive.EXPIRING.match("mediafire.com"))

    def test_mediafire_run(self):
        from unittest import mock
        WB = archive.WB
        link = lambda k: f"http://download{len(k)}.mediafire.com/TOK/{k}/{k}.zip"
        page_for = lambda k: self.MF_PAGE.replace(b"https://download1078.mediafire.com/TOK/qkey1/a%20b.zip", link(k).encode())
        PAGES["/?ok"] = (301, "", f"{WB}/file/ok/a.zip/file")
        PAGES["/file/ok/a.zip/file"] = (200, "text/html", page_for("ok"))
        PAGES["/?busy"] = (200, "text/html", page_for("busy"))
        PAGES["/?slow"] = (200, "text/html", page_for("slow"))
        PAGES["/?gone"] = (404, "text/html", "gone")
        PAGES["/?bad"] = (200, "text/html", b'<div class="MalwareAdvisory"></div>')
        entries = [{"id": f"mf-{k}", "download": f"{WB}/?{k}"} for k in ("ok", "busy", "slow", "gone", "bad", "done")]
        data = os.path.join(os.path.dirname(__file__), "_mf_data.json")
        with open(data, "w") as f:
            json.dump(entries, f)
        done_link = "https://download1.mediafire.com/TOK/done/done.zip"
        st = {f"{WB}/?done": {"ts": "1"}, done_link: {"ts": "1", "vetted": "file"}}
        found = {"mf-done": done_link}
        box = {}
        rows = [{"job_id": "j1", "status": "success", "timestamp": "20261218000000", "original_url": link("ok")},
                {"job_id": "j2", "status": "success", "timestamp": "20261218000001", "original_url": link("slow")}]
        orig = archive.glob, archive.load, archive.save, archive.resolved, archive.save_resolved, archive.keys, archive.spn2, archive.post, archive.GAP_START, archive.GAP_MIN, archive.MEDIAFIRE
        archive.glob = type("g", (), {"glob": staticmethod(lambda pattern: [data])})
        archive.MEDIAFIRE = re.compile(r"^http://127\.0\.0\.1:")  # the fake server stands in for MediaFire
        archive.load = lambda name: json.loads(json.dumps(st))
        archive.save = lambda name, obj: box.setdefault("state", obj)
        archive.resolved = lambda: dict(found)
        archive.save_resolved = lambda obj: box.setdefault("resolved", obj)
        archive.keys = lambda: "k"
        calls = []

        def spn2(u, auth, file=False, timeout=20):
            calls.append(u)
            if "ok" in u:
                return "j1", None
            if "slow" in u:  # archive.org doesn't answer the first time
                return ("j2", None) if calls.count(u) > 1 else (None, "URLError timed out")
            return None, "refused error:too-many-requests"
        archive.spn2 = spn2
        archive.post = lambda *a, **k: rows
        archive.GAP_START = archive.GAP_MIN = 0
        try:
            with mock.patch("time.sleep"):
                archive.mediafire()
        finally:
            archive.glob, archive.load, archive.save, archive.resolved, archive.save_resolved, archive.keys, archive.spn2, archive.post, archive.GAP_START, archive.GAP_MIN, archive.MEDIAFIRE = orig
            os.remove(data)
        s, r = box["state"], box["resolved"]
        self.assertEqual(r["mf-ok"], link("ok"))  # build.py and check() take the file's link from here
        self.assertEqual(s[link("ok")]["ts"], "20261218000000")  # the save was polled and recorded
        self.assertNotIn("job", s[link("ok")])
        self.assertEqual(s[f"{WB}/?ok"]["tries"], 1)
        self.assertEqual(calls.count(link("slow")), 2)  # a timed-out submit is tried once more with the same link
        self.assertEqual(s[link("slow")]["ts"], "20261218000001")
        self.assertEqual(s[f"{WB}/?slow"]["tries"], 1)
        self.assertEqual(s[f"{WB}/?gone"]["gone"], "gone")
        self.assertEqual(s[f"{WB}/?bad"]["gone"], "blocked")
        self.assertNotIn("gone", s[f"{WB}/?done"])  # saved already: not fetched
        self.assertNotIn("tries", s[f"{WB}/?busy"])  # throttled: not counted against the file
        self.assertEqual(s[link("busy")]["err"], "refused error:too-many-requests")
        self.assertNotIn("fails", s[link("busy")])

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

    def test_merge_carries_mediafire_verdicts(self):
        page = {"ts": "1"}
        m = self.merged({"p": dict(page), "q": dict(page), "r": dict(page), "t": {"ts": "1", "tries": 2}},
                        {"p": {"ts": "1", "gone": "404"}, "q": {"ts": "1", "tries": 1}, "r": {"ts": "1", "tries": 1, "gone": "blocked"},
                         "t": {"ts": "1", "tries": 1}})
        self.assertEqual(m["p"], {"ts": "1", "gone": "404"})
        self.assertEqual(m["q"], {"ts": "1", "tries": 1})
        self.assertEqual(m["r"], {"ts": "1", "tries": 1, "gone": "blocked"})  # both at once
        self.assertEqual(m["t"]["tries"], 2)  # main saw more attempts: keep main's count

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
