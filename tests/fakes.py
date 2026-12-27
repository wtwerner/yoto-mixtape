"""Fake Yoto, MinusPod and podcast servers, and the setup every test shares."""
import contextlib, datetime, email.utils, io, json, os, sys, tempfile, threading, time, unittest, urllib.parse, warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NOW = time.time()
warnings.simplefilter("ignore", ResourceWarning)


class World:
    """What the fake servers know, and what they saw."""
    def __init__(self):
        self.cards, self.hits, self.uploads, self.feeds = {}, {}, {}, {}
        self.mode, self.detail, self.discord, self.patches = {}, {}, [], []
        self.pings, self.cover = 0, b""
        self.refresh, self.icons, self.renewals = "r0", 0, 0
        self.yoto_down, self.gate = False, None
        self.expires, self.dur, self.auth_fail, self.icon_fail, self.upload_fail = 3600, 1500, False, False, set()
        self.poll_404, self.titles, self.ads_served = False, {}, False
        self.status, self.history, self.daily = {}, [], ""
        self.said, self.redone, self.version, self.ranges = [], [], "", []


    def drawing(self, i):
        """A picture in Yoto's library: a see-through one with a line in it, different for each ID."""
        import pictures
        return pictures.png([[bytes([*i.encode()[-3:], 255]) if x == 3 else bytes(4) for x in range(16)] for _ in range(16)])


W = World()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def out(self, code, body=b"", **h):
        self.send_response(code)
        for k, v in h.items():
            self.send_header(k.replace("_", "-"), v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def js(self, o, code=200): self.out(code, json.dumps(o).encode())
    def body(self): return self.rfile.read(int(self.headers.get("Content-Length", 0)))
    def do_PUT(self): self.body(); self.out(200)

    def do_PATCH(self):
        slug = self.path.split("/")[-1]
        W.patches.append(slug)
        o = json.loads(self.body())
        if "refused" in o.get("sourceUrl", "") or o == {"sourceUrl": W.feeds[slug]["sourceUrl"]}:
            return self.js({"error": "no"}, 400)
        W.feeds[slug].update(o)
        self.js({})

    def do_POST(self):
        b, p = self.body(), self.path.split("?")[0]
        if W.yoto_down and p == "/content":
            return self.js({}, 400)
        if p == "/oauth/token":
            q = dict(urllib.parse.parse_qsl(b.decode()))
            if q["grant_type"] == "refresh_token":
                time.sleep(0.02)
                if q["refresh_token"] != W.refresh or W.auth_fail:
                    return self.js({"e": 1}, 403)
                W.refresh += "x"
                W.renewals += 1
            return self.js({"access_token": "a", "refresh_token": W.refresh, "expires_in": W.expires})
        if p == "/discord":
            W.discord.append(json.loads(b)["content"])
            return self.out(204)
        if p == "/api/v1/feeds":
            if self.headers["Authorization"] != "Bearer mp_ok":
                return self.js({}, 401)
            o = json.loads(b)
            assert o["autoProcessOverride"] is False
            W.feeds[o["slug"]] = {"slug": o["slug"], "sourceUrl": o["sourceUrl"], "feedUrl": f"http://wrong.host:1/{o['slug']}?key=K"}
            return self.js(W.feeds[o["slug"]], 201)
        if p.startswith("/api/v1/episodes/"):  # what someone said about a held piece, or an order to cut again
            if self.headers["Authorization"] != "Bearer mp_ok":
                return self.js({}, 401)
            ep, what, o = p.split("/")[-2], p.split("/")[-1], json.loads(b)
            d = W.detail.setdefault(ep, {})
            if d.get("refuses"):
                return self.js({"error": "no"}, 409)
            if what == "corrections":
                W.said.append((ep, o["type"], o["original_ad"]["start"], o["original_ad"]["end"]))
                for x in list(d["pendingReviewMarkers"]):
                    if x["start"] == o["original_ad"]["start"]:
                        x["approved"] = True
                        if o["type"] == "reject":
                            d["pendingReviewMarkers"].remove(x)
                return self.js({"message": "ok"})
            W.redone.append((ep, o["mode"]))
            d.update(status="completed", pendingReviewMarkers=[], partialDetection=None)
            return self.js({}, 202)
        if "displayIcons" in p:
            assert b[:8] == b"\x89PNG\r\n\x1a\n"
            if W.icon_fail:
                return self.js({}, 400)
            W.icons += 1
            return self.js({"displayIcon": {"mediaId": f"ic{W.icons}"}})
        if p == "/content":
            o = json.loads(b)
            for c in o["content"]["chapters"]:
                assert "icon16x16" in c["display"] and "icon16x16" in c["tracks"][0]["display"]  # Yoto requires these
            i = o.get("cardId") or f"card{len(W.cards) + 1}"
            W.cards[i] = o
            return self.js({"card": {"cardId": i}})

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        p, q = u.path, dict(urllib.parse.parse_qsl(u.query))
        if p == "/search":
            return self.js({"results": [{"collectionName": "Found " + q["term"], "artistName": "Someone", "trackCount": 9,
                                         "feedUrl": f"{BASE}/rss/found", "collectionExplicitness": "explicit"}, {"no": "feed"}]})
        if p == "/rss/cut":  # hangs up half way
            self.send_response(200); self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
            self.wfile.write(b"ffff\r\n<rss>")
            return
        if p == "/rss/bad":
            return self.out(200, b"<html>not a feed")
        if p.startswith("/rss/"):
            return self.out(200, ("<rss xmlns:itunes='http://www.itunes.com/dtds/podcast-1.0.dtd'><channel>"
                                  f"<title>{p[5:]} &lt;b&gt;show</title><item><title>x</title><enclosure url='http://x/x.mp3'/>"
                                  "<itunes:duration>20:00</itunes:duration></item></channel></rss>").encode())
        if p == "/ping":
            W.pings += 1
            return self.out(200)
        if p == "/media/displayIcons/user/yoto":
            assert self.headers["Authorization"] == "Bearer a"
            W.hits["library"] = W.hits.get("library", 0) + 1
            return self.js({"displayIcons": [{"mediaId": i, "title": t, "publicTags": tags, "url": url or f"{BASE}/icons/{i}"} for i, t, tags, url in (
                ("cat-1", "Caterpillar, insect", ["px"], ""), ("cat-2", None, ["animal", "cat"], ""), ("cat-2", "Kitten_test", ["cat"], ""),
                ("dog", "Dog, animal", ["animal", "dog"], ""), ("odd", "Odd", [], ""), ("file", "Cat file", [], "file:///etc/hosts"))]})
        if p.startswith("/icons/"):
            W.hits[p] = W.hits.get(p, 0) + 1
            return self.out(200, b"<svg>") if p.endswith("odd") else self.out(200, W.drawing(p[7:]))
        if p.endswith("/artwork"):  # needs no token
            return self.out(200, W.cover) if W.cover else self.js({}, 404)
        if p.startswith("/api/v1/"):
            if self.headers["Authorization"] != "Bearer mp_ok":
                return self.js({}, 401)
            if p == "/api/v1/feeds":
                return self.js({"feeds": list(W.feeds.values())})
            if p == "/api/v1/status":
                return self.js(W.status) if W.status is not None else self.js({}, 500)
            if p == "/api/v1/history":
                return self.js({"history": W.history})
            if p.endswith("/original-segments"):
                return self.js({"segments": [{"start": t, "end": t + 1, "text": f"w{t}", "words": [{"word": f" w{t}", "start": t, "end": t + 1}]}
                                             for t in range(60)]})
            if p.endswith("/original.mp3"):
                W.ranges.append(self.headers["Range"])
                return self.out(206, b"sound", Content_Range="bytes 0-4/5") if self.headers["Range"] else self.out(200, b"sound")
            ep = p.split("/")[-1]
            return self.js({"status": "processed", "processedMode": "standard", "pendingReviewMarkers": [],
                            "partialDetection": None, "incompleteCoverage": None, **W.detail.get(ep, {})})
        if p.strip("/") in W.feeds:
            assert q["key"] == "K"
            n, it = p.strip("/").upper(), ""
            for k in range(30):
                age = k / 2 if n in W.daily else 2 if k == 0 else 60 + k * 7
                it += (f"<item><title>{W.titles.get(f'{n}{k}', f'{n} ep{k}')}</title><guid>{n}{k}</guid>"
                       f"<pubDate>{email.utils.formatdate(NOW - age * 86400)}</pubDate>"
                       f"<itunes:duration>25:00</itunes:duration>"
                       f"<enclosure url='http://wrong.host:1/episodes/{n}/{n}{k}{W.version}.mp3?key=K'/></item>")
            it += ("<item><title>Trailer: new season</title><enclosure url='http://x/episodes/x/tr.mp3'/></item>"
                   "<item><title>long</title><itunes:duration>1:30:00</itunes:duration>"
                   "<enclosure url='http://x/episodes/x/l.mp3'/></item>")
            return self.out(200, ("<rss xmlns:itunes='http://www.itunes.com/dtds/podcast-1.0.dtd'><channel>"
                                  f"{it}</channel></rss>").encode())
        if p.startswith("/episodes/"):
            assert q.get("key") == "K"
            ep = p.split("/")[-1][:-4]
            W.hits[ep] = W.hits.get(ep, 0) + 1
            if W.gate:  # hold the episode until the test says so
                W.gate[0].set()
                W.gate[1].wait(10)
            m = W.mode.get(ep, W.mode.get("*"))
            if m == "redirect":
                return self.out(302, Location="/original-with-ads")
            if m == "gone":
                return self.out(410)
            if m == "busy":
                return self.out(503, b"processing", Retry_After="30")
            if W.hits[ep] < 3:
                return self.out(503, b"processing", Retry_After="30")
            return self.out(200, (p * 4000).encode())
        if p == "/original-with-ads":
            W.ads_served = True
            return self.out(200, b"x" * 99999)
        if p.endswith("uploadUrl"):
            if W.upload_fail and len(W.upload_fail) < 2:  # refuse the first file offered, every time
                W.upload_fail.add(q["sha256"])
            if q["sha256"] in W.upload_fail:
                return self.js({"why": "bad"}, 400)
            return self.js({"upload": {"uploadId": q["sha256"], "uploadUrl": f"{BASE}/put"}})
        if p.startswith("/media/upload/"):
            i = p.split("/")[3]
            W.uploads[i] = W.uploads.get(i, 0) + 1
            if W.uploads[i] < 2:
                return self.js({}, 404) if W.poll_404 else self.js({"transcode": {}})
            return self.js({"transcode": {"transcodedSha256": "T" + i, "transcodedInfo": {
                "duration": W.dur, "fileSize": 2e7, "channels": "stereo", "format": "opus"}}})
        if p == "/content/mine":
            return self.js({"cards": []})
        if p.startswith("/content/"):
            return self.js({"card": W.cards[p[9:]]}) if p[9:] in W.cards else self.js({}, 404)
        self.out(404)


SERVER = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
BASE = f"http://127.0.0.1:{SERVER.server_port}"
threading.Thread(target=SERVER.serve_forever, daemon=True).start()
os.environ.update(YOTO_API=BASE, YOTO_LOGIN=BASE, MINUSPOD_URL=BASE, PODCAST_SEARCH=BASE + "/search", POLL_SECONDS="0.005",
                  DATA_DIR="/nonexistent", PORT="0", HOST="127.0.0.1", ALLOWED_HOSTS="cards.example.org")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))
sys.dont_write_bytecode = True
import mixtape as m
import web
at = datetime.datetime


class Case(unittest.TestCase):
    def setUp(self):
        global W
        self.W = W = World()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        m.DATA = tmp.name
        m.NOW.clear(); m.LOG.clear(); m.SIGNING_IN.clear(); m.cancel.clear(); m.TROUBLE.update(problem="", you=False); m.LIBRARY.update(t=0, icons={}, dots={})
        self.conf(minuspod_url=BASE, tracks=8)
        m.BESIDE.clear()
        self.beside = m.beside
        m.beside = lambda i: None  # a head start would make the counts here depend on timing; its own tests turn it on
        self.addCleanup(setattr, m, "beside", self.beside)
        m.write("secrets.json", {"client_id": "c", "minuspod_token": "mp_ok", "tokens": {"refresh_token": "r0"},
                                 "discord_webhook": BASE + "/discord"})
        self.start()
        out = contextlib.redirect_stdout(io.StringIO())
        self.log = out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)

    def show(self, n):
        return {"id": n, "name": n, "feed": n.lower(), "icon": n[0], "color": "#112233", "rss": f"{BASE}/rss/{n}"}

    def conf(self, names="ABCD", pid="main", **more):
        """Change one playlist's shows and settings; anything not a playlist setting is a general one."""
        with m.editing("config") as c:
            pl = next((p for p in c["playlists"] if p["id"] == pid), None)
            if not pl:
                c["playlists"].append(pl := m.new_playlist(pid))
            pl["shows"] = [self.show(n) for n in names]
            for k, v in more.items():
                (pl if k in pl else c)[k] = v

    def start(self, pid="main"):
        """What pressing "Fill the card" does, on a Saturday."""
        self.edit(lambda p: m.begin(m.playlist(pid), p, at(2026, 12, 26, 12), fill=True), pid)

    def edit(self, change, pid="main"):
        with m.editing("state") as s:
            change(m.on(s, pid))

    def p(self, pid="main"): return m.on(m.load(), pid)
    def card(self, pid="main"): return W.cards[self.p(pid)["card_id"]]
    def titles(self, pid="main"): return [c["title"] for c in self.card(pid)["content"]["chapters"]]
    def keys(self): return {c["title"]: (c["key"], c["tracks"][0]["key"]) for c in self.card()["content"]["chapters"]}

    def fill(self, pid="main"):
        self.assertTrue(m.tick(pid, at(2026, 12, 26, 12)))
        return self.titles(pid)

    def swap(self, n, pid="main"):
        """Swap n episodes now."""
        self.edit(lambda p: p.update(want=n, fill=False), pid)
        return m.refresh(pid)
