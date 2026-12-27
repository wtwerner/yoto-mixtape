"""The web page's API, over real HTTP. Run: python3 -m unittest discover -s tests"""
import base64, http.client, json, random, re, struct, time, unittest, urllib.parse, zlib
from unittest import mock

from fakes import BASE, Case, World, at, m, web
import pictures


class Web(Case):
    def setUp(self):
        super().setUp()
        web.HEARD.clear()
        self.server = web.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cookie = ""

    def http(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=20)
        c.request(method, path, body, {"Cookie": self.cookie, **{k.replace("_", "-"): v for k, v in headers.items()}})
        r = c.getresponse()
        r.body = r.read()
        c.close()
        return r

    def do(self, action, code=200, **body):
        r = self.http("POST", "/api/" + action, json.dumps(body), X_Mixtape="1")
        self.assertEqual(r.status, code, r.body)
        if r.getheader("Set-Cookie"):
            self.cookie = r.getheader("Set-Cookie").split(";")[0]
        return json.loads(r.body)

    def see(self): return json.loads(self.http("GET", "/api/state").body)
    def on(self): return self.see()["cards"][0]


class Check(Web):
    """An episode left out as unsure: someone listens, says what is an ad, and it goes on."""
    EP = {"card": "main", "id": "A|A7", "show": "A", "title": "A ep7"}

    def held(self, *spans, **more):
        self.fill()
        self.W.detail["A7"] = {"hasOriginalAudio": True, "pendingReviewMarkers": [{"start": a, "end": z, "reason": "x"} for a, z in spans], **more}
        self.edit(lambda p: p["queue"].append({k: self.EP[k] for k in ("id", "show", "title")}))
        m.work_queue()
        self.assertEqual([(e["id"], e["unsure"]) for e in self.on()["skipped"]], [("A|A7", True)])

    def decide(self, *pieces, code=200, to="queue"):
        return self.do("episode_decide", code, **self.EP, to=to, pieces=[{"start": a, "end": z, "ad": ad} for a, z, ad in pieces])

    def test_say_what_is_an_ad(self):
        self.held((10, 13), (40.5, 50))
        out = self.do("episode_check", **self.EP)
        self.assertEqual((out["what"], len(out["pieces"])), ("held", 2))
        self.assertEqual(out["pieces"][0], {"start": 10, "end": 13, "ad": None, "before": "w2 w3 w4 w5 w6 w7 w8 w9",
                                            "text": "w10 w11 w12", "after": "w13 w14 w15 w16 w17 w18 w19 w20"})
        self.assertIn("each part", self.decide((10, 13, True), (40.5, 50, None), code=400)["error"])
        self.assertIn("changed", self.decide((10, 13, True), code=400)["error"])
        self.assertIn("changed", self.decide((10, 13, True), (41, 50, True), code=400)["error"])
        self.assertEqual((self.W.said, self.W.redone, self.p()["queue"]), ([], [], []))
        self.decide((10, 13, True), (40.5, 50, False))
        self.assertEqual(self.W.said, [("A7", "confirm", 10, 13), ("A7", "reject", 40.5, 50)])
        self.assertEqual(self.W.redone, [("A7", "recut")])
        m.work_queue()
        self.assertEqual((self.p()["card"][0], self.on()["skipped"]), ("A|A7", []))

    def test_no_ads_needs_no_cut(self):
        self.held((10, 13))
        self.decide((10, 13, False), to="next")
        self.assertEqual((self.W.redone, [(q["id"], q["hand"]) for q in self.p()["next"] if q.get("hand")]), ([], [("A|A7", True)]))
        self.assertEqual(self.on()["skipped"], [])  # picked again, so it is in one list only
        self.do("episode_pass", card="main", id="A|A7")
        self.assertEqual(len(self.on()["skipped"]), 1)

    def test_an_ad_still_held_stays_off(self):
        """Whatever was said here, the file is judged by what MinusPod says of it afterwards."""
        self.held((10, 13))
        with mock.patch.object(m, "decide"):
            self.decide((10, 13, True))
        m.work_queue()
        self.assertNotIn("A|A7", self.p()["card"])
        self.assertEqual(len(self.on()["skipped"]), 1)

    def test_nothing_to_decide(self):
        self.held((10, 13))
        for more, what, redone in (({"status": "discovered", "pendingReviewMarkers": []}, "gone", []),
                                   ({"status": "processing", "pendingReviewMarkers": []}, "busy", []),
                                   ({"status": "completed", "pendingReviewMarkers": []}, "clear", []),
                                   ({"hasOriginalAudio": False}, "redo", [("A7", "reprocess")]),
                                   ({"partialDetection": {"x": 1}}, "redo", [("A7", "reprocess")])):
            with self.subTest(what):
                self.W.detail["A7"] = {"hasOriginalAudio": True, "pendingReviewMarkers": [{"start": 10, "end": 13}], **more}
                self.W.redone.clear()
                self.assertEqual(self.do("episode_check", **self.EP), {"what": what, "pieces": []})
                self.assertIn("changed", self.decide((10, 13, True), code=400)["error"])
                self.decide()
                self.assertEqual((self.W.redone, self.W.said, len(self.p()["queue"])), (redone, [], 1))

    def test_when_minuspod_refuses(self):
        self.held((10, 13), refuses=True)
        self.assertIn("didn't accept", self.decide((10, 13, True), code=400)["error"])
        self.assertEqual(self.p()["queue"], [])
        self.assertIn("isn't in the show's feed", self.do("episode_check", 400, card="main", show="A", id="A|none")["error"])

    def test_listen(self):
        self.held((10, 13))
        there = "/listen?id=" + urllib.parse.quote("A|A7")
        self.assertEqual(self.http("GET", there).status, 404)  # only what is being checked
        self.do("episode_check", **self.EP)
        r = self.http("GET", there, Range="bytes=0-")
        self.assertEqual((r.status, r.body, r.getheader("Content-Range"), r.getheader("Content-Type")), (206, b"sound", "bytes 0-4/5", "audio/mpeg"))
        self.assertEqual(self.http("GET", there, Range="lines=1").status, 200)
        self.assertEqual(self.W.ranges, ["bytes=0-", None])
        self.do("password_save", new="correct horse")
        self.cookie = ""
        self.assertEqual(self.http("GET", there).status, 401)


class Cards(Web):
    def test_what_the_page_sees_holds_no_secrets(self):
        self.fill()
        with m.editing("secrets") as k: k.update(healthcheck_url=BASE + "/ping?secret")
        self.do("password_save", new="correct horse")
        raw = self.http("GET", "/api/state").body.decode() + json.dumps(self.do("episode_list", card="main", show="A"))
        for secret in ("mp_ok", "r0", '"a"', "/discord", "secret", "key=K", "scrypt", m.keys()["session_key"], m.keys()["password"]):
            self.assertNotIn(secret, raw)
        c = self.on()
        self.assertEqual((len(c["card"]), c["title"], c["linked"]), (8, "Podcast Mixtape", True))
        self.assertEqual([e["leaving"] for e in c["card"]], [False] * 4 + [True] * 4)

    def test_order_remove_keep(self):
        t = self.fill()
        ids = [e["id"] for e in self.on()["card"]]
        self.do("card_order", card="main", ids=ids[::-1] + ["made up"])
        self.assertEqual(self.titles(), t[::-1])
        self.do("card_order", card="main", ids=ids[1:])  # one it didn't know about stays in front
        self.assertEqual(self.titles(), t)
        self.do("episode_keep", card="main", id=ids[7], on=True)
        self.do("episode_remove", card="main", id=ids[0])
        self.do("episode_remove", card="main", id=ids[1], block=True)
        self.assertEqual(self.titles(), t[2:])
        self.assertIn("already off", self.do("episode_remove", 400, card="main", id=ids[0])["error"])
        c = self.on()
        self.assertEqual([e["keep"] for e in c["card"]], [False] * 5 + [True])
        self.assertEqual([e["leaving"] for e in c["card"]], [False, False, False, True, True, False])  # two places are empty
        for i in ids[2:7]:
            self.do("episode_remove", card="main", id=i)
        self.assertIn("can't be empty", self.do("episode_remove", 400, card="main", id=ids[7])["error"])

    def test_when_yoto_fails_nothing_changes(self):
        t = self.fill()
        self.W.yoto_down = True
        self.do("episode_remove", 502, card="main", id=self.p()["card"][0])
        self.assertEqual((len(self.on()["card"]), self.titles()), (8, t))

    def test_add_an_episode(self):
        self.fill()
        eps = self.do("episode_list", card="main", show="A")["episodes"]
        self.assertEqual(len(eps), 32)
        self.assertNotIn("url", eps[0])
        notes = {e["title"]: (e["can"], e["note"]) for e in eps if e["note"]}
        self.assertTrue(notes["Trailer: new season"][0] and not notes["long"][0])
        e, other = [e for e in eps if not e["where"] and not e["note"]][:2]  # what is on the card differs each time
        for _ in range(2):
            self.do("episode_add", card="main", id=e["id"], show="A", title=e["title"])
        self.assertEqual([q["id"] for q in self.on()["queue"]], [e["id"]])
        kick = m.load()["kick"]
        m.work(at(2026, 12, 26, 13))
        self.assertEqual(self.titles()[0], "A: " + e["title"])
        self.assertGreater(kick, 0)
        self.do("episode_add", 400, card="main", id=e["id"], show="A", title="x")
        self.do("episode_block", card="main", id=other["id"], title="x", on=True)
        where = {e["id"]: e["where"] for e in self.do("episode_list", card="main", show="A")["episodes"]}
        self.assertEqual((where[e["id"]], where[other["id"]]), ("card", "blocked"))

    def test_next_up(self):
        self.fill()
        m.work(at(2026, 12, 26, 13))
        c = self.on()
        self.assertEqual((c["coming"], [(e["hand"], e["later"]) for e in c["next"]]), (4, [(False, False)] * 4))
        self.assertEqual(sum(e["leaving"] for e in c["card"]), 4)
        e = next(e for e in self.do("episode_list", card="main", show="A")["episodes"] if not e["where"] and not e["note"])
        self.do("episode_next", card="main", id=e["id"], show="A", title=e["title"])
        self.assertEqual((self.on()["next"][0]["id"], self.on()["next"][0]["hand"]), (e["id"], True))
        self.assertEqual({x["id"]: x["where"] for x in self.do("episode_list", card="main", show="A")["episodes"]}[e["id"]], "next")
        m.work(at(2026, 12, 26, 13))
        self.assertEqual((len(self.on()["next"]), self.on()["next"][0]["ready"]), (4, True))
        # Taken out: another is picked, and this one is left alone for a while.
        gone = self.on()["next"][3]["id"]
        self.do("episode_pass", card="main", id=gone)
        m.work(at(2026, 12, 26, 13))
        self.assertEqual((len(self.on()["next"]), gone in [x["id"] for x in self.on()["next"]]), (4, False))
        self.assertIn(gone, self.p()["passed"])
        self.do("episode_block", card="main", id=self.on()["next"][3]["id"], title="x", on=True)
        self.assertEqual(len(self.on()["next"]), 3)
        self.do("episode_next", 400, card="main", id=self.p()["card"][0], show="A", title="x")
        self.do("show_remove", card="main", show="A")
        self.assertNotIn("A", [x["show"] for x in self.on()["next"]])

    def test_swap_one_now(self):
        first = self.fill()
        m.work(at(2026, 12, 26, 13))
        ids, up = self.p()["card"], self.on()["next"]
        swap = lambda code, n, out: self.do("episode_add", code, card="main", id=up[n]["id"], show=up[n]["show"], title="x", out=out)
        swap(400, 0, "not there")
        self.do("episode_keep", card="main", id=ids[0], on=True)
        swap(400, 0, ids[0])
        swap(200, 0, ids[5])
        swap(400, 1, ids[5])
        self.assertEqual(([q["id"] for q in self.p()["queue"]], len(self.on()["next"])), ([up[0]["id"]], 3))
        m.work(at(2026, 12, 26, 13))
        self.assertEqual(self.p()["card"], ids[:5] + [up[0]["id"]] + ids[6:])
        self.assertEqual(len(self.titles()), len(first))
        self.assertEqual((len(self.on()["next"]), self.on()["coming"]), (4, 4))  # the scheduled swap still happens in full

    def test_changes_while_next_up_is_cleaned(self):
        self.fill()
        def during(f):
            self.edit(lambda p: p.update(planned=0))
            with mock.patch.object(m, "inspect", lambda ep: f(ep["id"])):
                m.work(at(2026, 12, 26, 13))
        seen = []
        def stop(i): seen.append(i); self.assertTrue(self.see()["now"]["ahead"]); self.do("card_stop", card="main")
        during(stop)  # Stop is about the card, not this
        self.assertEqual([q["id"] for q in self.p()["next"] if q.get("ready")], seen)
        def skip(i): seen.append(i); self.do("episode_skip", id=i)
        during(skip)
        self.assertNotIn(seen[1], [q["id"] for q in self.p()["next"]])
        def now(i): seen.append(i); self.do("episode_add", card="main", id=i, show=i[0], title="x")
        during(now)
        self.assertEqual([q["id"] for q in self.p()["queue"]], [seen[2]])
        m.work(at(2026, 12, 26, 13))
        self.assertEqual((self.p()["card"][0], self.p()["skipped"]), (seen[2], {}))

    def test_new_show_joins_next_up(self):
        self.fill()
        m.work(at(2026, 12, 26, 13))
        self.do("show_add", card="main", rss=f"{BASE}/rss/new", name="Zed")
        m.work(at(2026, 12, 26, 13))
        self.assertIn("Zed", [x["show"] for x in self.on()["next"]])

    def test_settings_of_a_card(self):
        self.fill()
        ok = dict(card="main", title="Podcast Mixtape", tracks=8, swap=4, day="sat", hour=1, new_days=21)
        for bad in ({"tracks": -1}, {"tracks": "8"}, {"tracks": True}, {"swap": 9}, {"day": "someday"}, {"hour": 24}, {"title": " "}, {"card": "x"}):
            self.do("card_save", 400, **{**ok, **bad})
        self.do("card_save", **{**ok, "title": "Car Trips"})
        self.assertEqual(self.card()["title"], "Car Trips")
        self.card()["title"] = "Renamed in the app"
        self.swap(1)
        self.assertEqual(self.on()["title"], "Renamed in the app")
        # A new day waits for its turn instead of swapping at once.
        yesterday = m.DAYS[(at.now().weekday() - 1) % 7]
        self.do("card_save", **{**ok, "title": "Renamed in the app", "day": yesterday, "hour": 0})
        n = len(self.W.hits)
        self.assertTrue(m.tick("main", at.now()))
        self.assertEqual(len(self.W.hits), n)
        # More episodes: the extra places are filled right away.
        self.do("card_save", **{**ok, "title": "Renamed in the app", "tracks": 10, "day": yesterday, "hour": 0})
        self.assertTrue(m.tick("main", at.now()))
        self.assertEqual(len(self.titles()), 10)
        # As many as fit: the rest of the card is filled too.
        self.do("card_save", **{**ok, "title": "Renamed in the app", "tracks": 0, "swap": 9, "day": yesterday, "hour": 0})
        self.assertEqual((self.on()["free"], self.on()["want"]), (1, 2))
        self.assertTrue(m.tick("main", at.now()))
        self.assertEqual((len(self.titles()), self.on()["want"], self.on()["free"]), (11, 0, 0))

    def test_fill_and_swap_buttons(self):
        m.write("state.json", {})
        self.do("card_fill", card="main", how="fill")
        self.assertEqual((self.on()["want"], self.on()["started"]), (8, True))
        m.tick("main", at.now())
        self.do("card_fill", card="main", how="swap")
        self.assertEqual(self.on()["want"], 4)
        self.do("card_stop", card="main")
        self.assertEqual(self.on()["want"], 0)
        self.conf("")
        self.do("card_fill", 400, card="main", how="fill")

    def test_more_cards(self):
        self.do("card_delete", 400, card="main")
        new = self.do("card_add", title="Bedtime")["id"]
        self.do("show_add", card=new, rss=f"{BASE}/rss/A")
        cards = self.see()["cards"]
        self.assertEqual([c["title"] for c in cards], ["Podcast Mixtape", "Bedtime"])
        self.assertEqual(cards[1]["shows"][0]["id"], "A")  # the same show, so the same MinusPod feed
        self.do("card_delete", card=new)
        self.assertEqual((len(self.see()["cards"]), list(m.load()["playlists"])), (1, ["main"]))


class Shows(Web):
    def test_search_and_preview(self):
        r = self.do("show_search", q="brains & on")["results"]
        self.assertEqual([(x["name"], x["explicit"]) for x in r], [("Found brains & on", True)])
        self.assertEqual(self.do("show_search", q=f"{BASE}/rss/Kids")["results"][0]["name"], "Kids <b>show")
        self.do("show_search", 400, q=f"{BASE}/rss/bad")
        self.do("show_search", 400, q="http://127.0.0.1:1/x")
        self.do("show_search", 400, q=f"{BASE}/rss/cut")
        with self.assertRaises(OSError) as e:  # an error never quotes the link, which may hold a key
            m.fetch_feed(f"{BASE}/rss/x y?key=SECRET")
        self.assertNotIn("SECRET", str(e.exception))

    def test_add_edit_remove(self):
        self.fill()
        self.do("show_add", card="main", rss=f"{BASE}/rss/new", name="Zed Show")
        x = m.playlist("main")["shows"][-1]
        self.assertEqual((x["id"], x["feed"], x["icon"]), ("Zed Show", "zed-show", "star"))
        self.assertIn("zed-show", self.W.feeds)
        self.assertIn("already", self.do("show_add", 400, card="main", rss=f"{BASE}/rss/new/")["error"])
        self.do("show_add", card="main", rss=f"{BASE}/rss/other", name="Zed Show")  # another podcast by that name
        self.assertEqual(m.playlist("main")["shows"][-1]["id"], "Zed Show 2")
        keys, icons = sorted(self.keys().values()), self.W.icons
        self.do("show_save", card="main", show="A", name="Alpha", icon="rocket", color="#00ff00")
        self.assertTrue(any(t.startswith("Alpha: ") for t in self.titles()))
        self.assertEqual((sorted(self.keys().values()), self.W.icons), (keys, icons + 1))  # same places, new look
        for bad in ({"icon": "é"}, {"icon": "ab"}, {"color": "red"}, {"name": ""}, {"show": "nope"}):
            self.do("show_save", 400, **{**dict(card="main", show="A", name="A", icon="A", color="#00ff00"), **bad})
        self.do("show_remove", card="main", show="A")
        self.assertNotIn("A", [x["id"] for x in self.on()["shows"]])
        self.swap(1)
        self.assertFalse(any(t.startswith("Alpha") for t in self.titles()))

    def test_change_a_link(self):
        self.fill()
        save = lambda code=200, **b: self.do("show_save", code, **{**dict(card="main", show="A", name="A", icon="A", color="#112233"), **b})
        before, keys, calls = m.playlist("main")["shows"][0], self.keys(), len(self.W.patches)
        for bad in (f"{BASE}/rss/bad", f"{BASE}/rss/B", f"{BASE}/rss/refused", "http://127.0.0.1:1/x"):  # no feed, taken, MinusPod won't, gone
            save(400, rss=bad, name="Other")
            self.assertEqual(m.playlist("main")["shows"][0], before)
        self.assertEqual(self.W.feeds["a"]["sourceUrl"], f"{BASE}/rss/A")
        save(rss=before["rss"])
        self.assertEqual(len(self.W.patches), calls + 1)  # only the refused one: the same link again is no change
        save(rss=f"{BASE}/rss/moved?key=SECRET")
        x = m.playlist("main")["shows"][0]
        self.assertEqual((x["id"], x["feed"], x["rss"]), ("A", "a", f"{BASE}/rss/moved?key=SECRET"))
        self.assertEqual(self.W.feeds["a"]["sourceUrl"], x["rss"])
        self.assertEqual(self.keys(), keys)  # same episodes, same places
        self.assertEqual(self.on()["shows"][0]["site"], "127.0.0.1")
        self.assertNotIn("SECRET", json.dumps(self.see()))
        save()
        self.assertEqual(m.playlist("main")["shows"][0]["rss"], x["rss"])  # left empty, it stays
        self.W.feeds["a"]["sourceUrl"] = f"{BASE}/rss/fixed"
        save(rss=f"{BASE}/rss/fixed")  # already changed in MinusPod

    def test_a_picture_of_its_own(self):
        self.fill()
        mine, icons = "own:" + "AbC_" * 256, self.W.icons
        save = lambda code, icon: self.do("show_save", code, card="main", show="A", name="A", icon=icon, color="#112233")
        save(200, mine)
        self.assertEqual((self.on()["shows"][0]["icon"], self.W.icons), (mine, icons + 1))
        for bad in ("own:", mine[:-1], mine + "A", mine[:-1] + "+", mine[:-1] + "\n"):
            save(400, bad)
        for dark, more in ((False, ""), (True, "&dark=1")):
            self.assertEqual(self.http("GET", f"/icon.png?g={mine}&c=112233{more}").body, pictures.picture(mine, "#112233", dark))

    def test_background(self):
        self.fill()
        mine = "own:" + "AbC_" * 256 + "A" * 342  # with see-through parts
        shown = lambda: json.loads(self.http("GET", "/api/state").body)["cards"][0]["shows"][0]["dark"]
        save = lambda code=200, **b: self.do("show_save", code, **{**dict(card="main", show="A", name="A", icon="A", color="#112233"), **b})
        self.assertFalse(shown())  # a plain picture needs its color
        save(icon=mine)
        self.assertTrue(shown())  # one like Yoto's is drawn for black
        icons = self.W.icons
        save(icon=mine, dark=False)
        self.assertEqual((shown(), self.W.icons), (False, icons + 1))  # and the player gets the new look
        save(icon="A", dark=True)
        self.assertTrue(shown())
        save(400, dark="yes")
        looks = [pictures.picture(x, "#e8772e", dark) for x in ("question", mine) for dark in (False, True)]
        self.assertEqual(len(set(looks)), 4)
        self.assertNotEqual(pictures.picture("question", "#e8772e", True), pictures.picture("question", "#2f7de1", True))  # still its color
        self.assertEqual(pictures.picture(mine, "#e8772e", True), pictures.picture(mine, "#2f7de1", True))

    def test_cover(self):
        get = lambda show="A": self.http("GET", "/cover?show=" + show)
        self.assertEqual(get().status, 404)
        self.W.cover = b"<svg onload=alert(1)>"
        self.assertEqual(get().status, 404)  # pictures only
        self.W.cover = b"\xff\xd8\xffjpeg"
        r = get()
        self.assertEqual((r.status, r.getheader("Content-Type"), r.body), (200, "image/jpeg", self.W.cover))
        self.assertEqual(get("nope").status, 404)
        with m.editing("secrets") as k: k.update(password="set")
        self.assertEqual(get().status, 401)

    def test_yotos_own_pictures(self):
        icon = lambda i: pictures.own(self.W.drawing(i))
        find = lambda q, **b: [x["icon"] for x in self.do("picture_search", q=q, **b)["results"]]
        self.assertEqual(find("Cats"), [icon("cat-2"), icon("cat-1")])  # the whole word first, and each picture once
        self.assertEqual((find("cat kitten"), find("animal cat"), find("dragon"), find("!?")), ([icon("cat-2")], [icon("cat-2")], [], []))
        self.assertEqual((find("odd"), find("file")), ([], []))  # pictures only, and never a file of this machine
        self.assertEqual(self.do("picture_search", q="dog")["results"], [{"icon": icon("dog"), "words": "dog animal"}])
        with mock.patch.dict(pictures.YOTO, {"paw": "dog", "owl": "cat-1"}, clear=True):
            self.assertEqual(find("", name="Wise Ones"), [icon("cat-1"), icon("dog")])  # what fits the name comes first
        self.assertEqual((self.W.hits["library"], self.W.hits["/icons/cat-2"]), (1, 1))
        with m.editing("secrets") as k: k["tokens"] = {}
        m.LIBRARY.update(t=0)
        self.assertIn("Not connected to Yoto", self.do("picture_search", 400, q="cat")["error"])
        with m.editing("secrets") as k: k.update(password="set")
        self.do("picture_search", 401, q="cat")

    def test_a_new_show_gets_one_of_yotos(self):
        with mock.patch.dict(pictures.YOTO, {"owl": "dog"}, clear=True):
            for name, want in (("Fresh", "star"), ("Owl Hour", pictures.own(self.W.drawing("dog"))),
                               ("Caterpillars", pictures.own(self.W.drawing("cat-1")))):
                self.do("show_add", card="main", rss=f"{BASE}/rss/{name.split()[0]}", name=name)
                self.assertEqual((name, self.on()["shows"][-1]["icon"]), (name, want))

    def test_uses_the_feed_minuspod_already_has(self):
        self.W.feeds["mine"] = {"slug": "mine", "sourceUrl": f"{BASE}/rss/dup", "feedUrl": "http://x/mine?key=K"}
        self.W.feeds["taken"] = {"slug": "taken", "sourceUrl": "http://elsewhere/x", "feedUrl": "http://x/taken?key=K"}
        self.do("show_add", card="main", rss=f"{BASE}/rss/dup", name="Whatever")
        self.do("show_add", card="main", rss=f"{BASE}/rss/fresh", name="Taken")
        self.assertEqual([x["feed"] for x in m.playlist("main")["shows"][-2:]], ["mine", "taken-2"])
        self.assertNotIn("holdForReview", self.W.feeds["taken"])  # someone else's podcast is left alone

    def test_only_web_links_are_read(self):
        for bad in ("file:///etc/passwd", "ftp://x/y", "http://", "http://a b/", "http://a/\x01"):
            self.do("show_add", 400, card="main", rss=bad)
        with self.assertRaises(ValueError):
            m.fetch_feed("file:///etc/passwd")


class Settings(Web):
    def test_connect_minuspod(self):
        self.assertIn("refused", self.do("minuspod_connect", 400, url=BASE, token="wrong")["error"])
        self.assertIn("Nothing answered", self.do("minuspod_connect", 400, url="http://127.0.0.1:1", token="x")["error"])
        # The saved token is never sent to a new address by itself.
        self.assertIn("again", self.do("minuspod_connect", 400, url=BASE.replace("127.0.0.1", "localhost"))["error"])
        self.do("minuspod_connect", url=BASE + "/", web="http://box:8000/")
        c = m.config()
        self.assertEqual((c["minuspod_url"], c["minuspod_web"], m.keys()["minuspod_token"]), (BASE, "http://box:8000", "mp_ok"))
        self.do("minuspod_connect", 400, url=BASE, web="javascript:alert(1)")

    def test_yoto_sign_in(self):
        with m.editing("secrets") as k: k.update(client_id="", tokens={})
        self.assertFalse(self.see()["ready"]["yoto"])
        def begin():
            return urllib.parse.parse_qs(urllib.parse.urlsplit(self.do("yoto_start", client_id="cid")["url"]).query)["state"][0]
        st = begin()
        self.do("yoto_finish", 400, address=m.REDIRECT + "?code=zz&state=wrong")
        self.do("yoto_finish", address=f" {m.REDIRECT}?code=zz&state={st} ")
        self.assertTrue(self.see()["ready"]["yoto"])
        self.assertEqual(m.keys()["client_id"], "cid")
        self.do("yoto_finish", 400, address=f"{m.REDIRECT}?code=zz&state={st}")  # once only
        # When the browser is on the same machine, Yoto sends it straight here.
        self.do("password_save", new="correct horse")
        st, self.cookie = begin(), ""
        self.assertEqual(self.http("GET", "/callback?code=zz&state=wrong").status, 400)
        r = self.http("GET", "/callback?code=zz&state=" + st)
        self.assertEqual((r.status, r.getheader("Location")), (303, "/#settings"))

    def test_alerts(self):
        self.do("alerts_save", discord="")
        self.assertFalse(self.see()["settings"]["discord"])
        self.do("alerts_test", 400)
        self.do("alerts_save", discord=BASE + "/discord", healthcheck=BASE + "/ping")
        self.do("alerts_test")
        self.assertEqual(len(self.W.discord), 1)
        self.do("ads_save", allow_unsure=True, max_wait=60)
        self.assertEqual((m.config()["allow_unsure"], m.config()["max_wait"], m.keys()["healthcheck_url"]), (True, 60, BASE + "/ping"))

    def test_password(self):
        self.do("password_save", 400, new="short")
        self.do("password_save", new="correct horse")
        self.assertEqual(self.http("GET", "/api/state").status, 200)  # whoever set it stays in
        mine, self.cookie = self.cookie, ""
        self.assertEqual(self.http("GET", "/api/state").status, 401)
        self.do("card_stop", 401, card="main")
        with mock.patch.object(web.time, "sleep"):
            self.do("login", 400, password="wrong")
        for forged in ("mixtape=99999999999." + "0" * 64, "mixtape=1." + mine.split(".")[1], mine[:-1] + "x"):
            self.cookie = forged
            self.assertEqual(self.http("GET", "/api/state").status, 401)
        self.do("login", password="correct horse")
        self.assertEqual(self.http("GET", "/api/state").status, 200)
        with mock.patch.object(web.time, "sleep"):
            self.do("password_save", 400, password="wrong", new="another one")
        self.do("password_save", password="correct horse", new="another one")
        self.cookie = mine
        self.assertEqual(self.http("GET", "/api/state").status, 401)  # changing it signs out the others
        m.reset_password()
        self.assertEqual(self.http("GET", "/api/state").status, 200)

    def test_other_sites_are_refused(self):
        post = lambda **h: self.http("POST", "/api/card_stop", '{"card":"main"}', **h).status
        self.assertEqual(post(), 403)  # a form on another site can't add the header
        self.assertEqual(post(X_Mixtape="1"), 200)
        for host, code in (("evil.example.com", 403), ("127.0.0.1.evil.com", 403), ("", 403), ("tower.local:8787", 200), ("tower", 200),
                           ("box.tail1234.ts.net:18787", 200), ("192.168.1.5:8787", 200), ("[::1]:8787", 200), ("cards.example.org", 200)):
            self.assertEqual((host, self.http("GET", "/api/state", Host=host).status), (host, code))
            self.assertEqual((host, post(X_Mixtape="1", Host=host)), (host, code))

    def test_summary_for_a_dashboard(self):
        self.fill()
        with m.editing("secrets") as k: k.update(password="set")
        look = lambda: json.loads(self.http("GET", "/api/summary").body)
        self.assertEqual({k: look()[k] for k in ("episodes", "status")}, {"episodes": 8, "status": "Up to date"})
        m.NOW["stage"] = "cleaning"
        self.assertEqual(look()["status"], "Removing ads")
        m.TROUBLE["problem"] = "x"
        self.assertEqual((look()["status"], set(look())), ("Retrying", {"episodes", "hours", "next", "status"}))  # no names
        m.TROUBLE["you"] = True
        self.assertEqual(look()["status"], "Needs you")
        with m.editing("secrets") as k: k["tokens"] = {}
        self.assertEqual(look()["status"], "Signed out")
        self.assertRegex(look()["next"], r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun) [A-Z][a-z]{2} \d{1,2}$")
        with m.editing("config") as conf: conf["playlists"][0]["day"] = "never"
        self.assertEqual(look()["next"], "By hand")

    def test_odd_requests(self):
        for path in ("/../mixtape.py", "/app.js/../../mixtape.py", "/data/secrets.json", "/nope"):
            self.assertEqual(self.http("GET", path).status, 404)
        self.assertEqual(self.http("GET", "/healthz", Host="anything.example").status, 200)
        r = self.http("GET", "/")
        self.assertIn("default-src 'none'", r.getheader("Content-Security-Policy"))
        for q in ("g=B&c=e8772e", "g=&c=zzz", "", "g=%F0%9F%8E%A7&c=123456", "g=rocket&c=123456"):
            self.assertTrue(self.http("GET", "/icon.png?" + q).body.startswith(b"\x89PNG"))
        for path in ("/logo.png", "/touch.png"):
            self.assertTrue(self.http("GET", path).body.startswith(b"\x89PNG"))
        for body, code in (("[1]", 400), ("{", 400), ("x" * 200_001, 413)):
            self.assertEqual(self.http("POST", "/api/card_stop", body, X_Mixtape="1").status, code)
        self.assertEqual(self.http("POST", "/api/serve", "{}", X_Mixtape="1").status, 404)

class Pictures(unittest.TestCase):
    def test_every_picture_fits_and_differs(self):
        for name, rows in pictures.PICTURES.items():
            self.assertTrue(len(rows) <= 14 and {len(r) for r in rows} == {len(rows[0])} and len(rows[0]) <= 14, name)
            self.assertLessEqual(set("".join(rows)), set("#o."), name)
        drawn = {pictures.picture(x, "#2f7de1") for x in [*pictures.PICTURES, *pictures.LETTERS]}
        self.assertEqual(len(drawn), len(pictures.PICTURES) + len(pictures.LETTERS))

    def test_a_new_show_gets_one_that_fits_and_is_free(self):
        for name, taken, want in (("But Why: A Podcast for Curious Kids", [], "question"), ("Story Pirates", [], "ship"),
                                  ("Brains On!", [], "brain"), ("Brains On!", ["brain"], "star"), ("Zed", ["star"], "mic"),
                                  ("Zed", list(pictures.PICTURES), "star")):
            self.assertEqual((name, pictures.suggest(name, taken)), (name, want))
        yoto = {pictures.YOTO["owl"]: "own:owl", pictures.YOTO["star"]: "own:star"}
        for name, taken, want in (("Owl Hour", [], "own:owl"), ("Owl Hour", ["own:owl"], "own:near"), ("Owl Hour", ["owl"], "own:near"),
                                  ("But Why", [], "question"), ("Zed", ["own:near"], "own:star"), ("Zed", ["own:near", "star"], "mic")):
            self.assertEqual((name, taken, pictures.suggest(name, taken, yoto, ["own:near"])), (name, taken, want))

    def test_reads_every_kind_of_row(self):
        px, rows, up = random.Random(1).randbytes(1024), b"", bytes(64)
        for y in range(16):
            row, kind = px[y * 64:y * 64 + 64], y % 5
            left, corner = bytes(4) + row, bytes(4) + up
            near = lambda a, b, c: min((a, b, c), key=lambda v: abs(a + b - c - v))
            rows += bytes([kind]) + bytes((v - (0, a, b, (a + b) // 2, near(a, b, c))[kind]) & 255 for v, a, b, c in zip(row, left, up, corner))
            up = row
        part = lambda t, d: struct.pack(">I", len(d)) + t + d + bytes(4)
        image = lambda rows, size=16, kind=6: (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, kind, 0, 0, 0))
                                               + part(b"IDAT", zlib.compress(rows)[:9]) + part(b"IDAT", zlib.compress(rows)[9:]) + part(b"IEND", b""))
        mine = pictures.own(image(rows))
        self.assertTrue(pictures.known(mine))
        self.assertEqual(base64.urlsafe_b64decode(mine[4:] + "=="), px)
        for bad in (b"", b"GIF89a", image(rows, 17), image(rows, kind=2), image(rows[:-1]), image(b"\x05" + rows[1:]), image(rows)[:60]):
            self.assertRaises(ValueError, pictures.own, bad)

    def test_the_color_shows_through(self):
        line = pictures.own(World().drawing("abc"))
        red, blue = (pictures.own(pictures.picture(line, c)) for c in ("#ff0000", "#0000ff"))
        dots = lambda x: base64.urlsafe_b64decode(x[4:] + "==")
        self.assertEqual((dots(red)[:4], dots(blue)[:4]), (b"\xff\0\0\xff", b"\0\0\xff\xff"))
        self.assertEqual(dots(red)[12:16], dots(blue)[12:16])



if __name__ == "__main__":
    unittest.main(warnings="ignore")
