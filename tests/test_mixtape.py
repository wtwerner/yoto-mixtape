"""Filling, swapping, refusing ads, and recovering. Run: python3 -m unittest discover -s tests"""
import collections, os, threading, time, unittest
from unittest import mock


from fakes import BASE, Case, at, m, web


class Rotation(Case):
    def test_first_fill(self):
        self.W.expires = 1  # every call has to renew the sign-in, so any slip there shows up
        t = self.fill()
        self.assertEqual((len(t), len(self.W.cards)), (8, 1))
        self.assertLessEqual(max(collections.Counter(x[0] for x in t).values()), 3)
        self.assertEqual({x[0] for x in t[4:]}, set("ABCD"))  # one new release from each show went on first
        self.assertEqual(self.W.icons, 4)
        self.assertIn("Link it", self.W.discord[0])
        self.assertEqual(sorted(self.W.patches), list("abcd"))
        self.assertTrue(all(f["holdForReview"] and f["audioReplacementSoundOverride"] is False for f in self.W.feeds.values()))
        self.assertGreater(self.W.renewals, 20)

    def test_nothing_happens_before_someone_starts_it(self):
        m.write("state.json", {})
        self.assertTrue(m.tick("main", at(2026, 12, 26, 12)))
        self.assertEqual((self.W.cards, self.W.hits), ({}, {}))

    def test_weekly_swap_catches_up_and_keeps_places(self):
        first, k0 = self.fill(), self.keys()
        self.assertTrue(m.tick("main", at(2027, 1, 1, 12)))
        self.assertEqual(self.titles(), first)          # Friday: nothing
        m.tick("main", at(2027, 1, 3, 9))               # Saturday was missed
        second, k1 = self.titles(), self.keys()
        self.assertEqual((len(second), second[4:]), (8, first[:4]))
        self.assertTrue(all(k0[t] == k1[t] for t in first[:4]))
        self.assertEqual(len(set(k1.values())), 8)
        m.tick("main", at(2027, 1, 3, 10))
        self.assertEqual(self.titles(), second)

    def test_interrupted_swap_finishes_the_rest(self):
        first = self.fill()
        self.edit(lambda p: p.update(due="2027-01-02", want=1))
        m.tick("main", at(2027, 1, 2, 2))
        self.assertEqual(len(set(self.titles()) - set(first)), 1)

    def test_empty_places_are_filled_by_the_next_swap(self):
        self.fill()
        self.edit(lambda p: [p["card"].pop() for _ in range(6)])
        m.tick("main", at(2027, 1, 2, 2))
        self.assertEqual(len(self.titles()), 8)

    def test_length_limit(self):
        self.W.dur = 3000
        self.fill()
        p = self.p()
        self.assertLessEqual(sum(e["duration"] for e in p["library"].values()), m.MAX_CARD)
        self.assertEqual((set(p["library"]), p["want"]), (set(p["card"]), 0))

    def test_shows_and_keep(self):
        kept = self.fill()[-1]
        self.edit(lambda p: p.update(keep=[p["card"][-1]]))
        for _ in range(3): self.swap(4)
        self.assertIn(kept, self.titles())
        self.conf("AB"); self.swap(1)
        self.assertLessEqual({t[0] for t in self.titles() if t != kept}, set("AB"))
        self.assertIn(kept, self.titles())  # kept although its show may be gone, icon and all
        self.conf("ABE"); self.swap(1)
        self.assertEqual(self.titles()[0][0], "E")
        self.edit(lambda p: p.update(keep=[]))
        self.swap(1)
        self.assertLessEqual({t[0] for t in self.titles()}, set("ABE"))

    def test_everything_kept_means_nothing_new(self):
        first = self.fill()
        self.edit(lambda p: p.update(keep=list(p["card"])))
        self.assertTrue(self.swap(2))
        self.assertEqual((self.titles(), self.p()["want"], len(self.p()["library"])), (first, 0, 8))

    def test_age_decides_what_leaves_not_position(self):
        self.fill()
        self.edit(lambda p: p["card"].reverse())  # reordered by hand: the newest is now last
        ids = self.p()["card"]
        self.swap(1)
        self.assertEqual(self.p()["card"][1:], ids[1:])

    def test_encore_is_not_new(self):
        self.W.titles = {"A0": "Same story - Encore", "A5": "Same Story"}
        self.fill()
        p, pl = self.p(), m.playlist("main")
        pool = m.episodes("A", self.W.feeds["a"]["feedUrl"])
        for _ in range(15):  # well short of running out, when repeats are fine
            e = m.pick(pl, p, pool, set())
            self.assertNotEqual(e["title"], "Same Story")
            p["used"][e["id"]] = {"t": 1, "same": e["same"]}

    def test_blocked_episodes_are_never_picked(self):
        self.edit(lambda p: p.update(blocked={f"{n}|{n}{k}": "x" for n in "ABCD" for k in range(1, 30)}))
        self.fill_some = m.tick("main", at(2026, 12, 26, 12))
        self.assertEqual({t[2:] for t in self.titles()}, {" A ep0", " B ep0", " C ep0", " D ep0"})

    def test_schedule(self):
        pl = {**m.new_playlist("x")}
        self.assertEqual(m.last_due(pl, at(2026, 12, 26, 0, 30)), "2026-12-19")
        self.assertEqual(m.last_due(pl, at(2026, 12, 26, 1, 0)), "2026-12-26")
        self.assertEqual(m.next_due(pl, at(2026, 12, 26, 1, 0)), "2027-01-02T01:00")
        pl["day"] = "daily"
        self.assertEqual(m.last_due(pl, at(2026, 12, 30, 0, 5)), "2026-12-29")
        self.assertEqual(m.next_due(pl, at(2026, 12, 30, 0, 5)), "2026-12-30T01:00")
        pl["day"] = "never"
        self.assertEqual((m.last_due(pl, at(2026, 12, 30)), m.next_due(pl, at(2026, 12, 30))), ("", ""))

    def test_two_cards(self):
        self.conf("AE", pid="two", tracks=3)
        self.edit(lambda p: p.update(title="Second"), "two")
        self.start("two")
        self.assertTrue(m.work(at(2026, 12, 26, 12)))
        self.assertEqual((len(self.titles()), len(self.titles("two")), len(self.W.cards)), (8, 3, 2))
        self.assertLessEqual({t[0] for t in self.titles("two")}, set("AE"))
        self.assertEqual(self.card("two")["title"], "Second")

    def test_one_broken_card_does_not_stop_the_other(self):
        self.conf("AE", pid="two", tracks=3)
        self.start("two")
        real = m.feeds
        with mock.patch.object(m, "feeds", lambda shows, **k: real([x for x in shows if len(shows) == 2], **k)):
            with self.assertRaisesRegex(RuntimeError, "no feed"):
                m.work(at(2026, 12, 26, 12))
        self.assertEqual(len(self.titles("two")), 3)


class NoAds(Case):
    def test_original_audio_is_refused(self):
        self.W.mode = {"A0": "redirect", "B0": "gone"}
        t = self.fill()
        self.assertEqual(len(t), 8)
        self.assertFalse(self.W.ads_served or {"A: A ep0", "B: B ep0"} & set(t))
        self.assertEqual(self.p()["skipped"]["B|B0"]["n"], 3)  # MinusPod gave up, so don't ask again soon

    def test_possible_ads_left_in(self):
        self.W.detail = {"A0": {"pendingReviewMarkers": [{}]}, "B0": {"partialDetection": {"reason": "x"}},
                         "C0": {"incompleteCoverage": {"detection": {"failed": 1}}}, "D0": {"processedMode": "passthrough"}}
        t = self.fill()
        self.assertEqual(len(t), 8)
        self.assertFalse({f"{n}: {n} ep0" for n in "ABCD"} & set(t))
        self.assertEqual({i for i, x in self.p()["skipped"].items() if x["unsure"]}, {"A|A0", "B|B0", "C|C0"})
        self.W.detail = {}  # reviewed; a week later it is picked up
        self.edit(lambda p: [x.update(t=time.time() - 7 * 86400) for x in p["skipped"].values() if x["unsure"]])
        self.swap(3)
        self.assertEqual({x[0] for x in self.titles()[:3]}, set("ABC"))

    def test_picking_by_hand_does_not_let_ads_through(self):
        self.edit(lambda p: p.update(want=0, queue=[{"id": f"{n}|{n}0", "show": n, "title": n} for n in "ABCD"]))
        self.W.mode = {"A0": "redirect"}
        self.W.detail = {"B0": {"pendingReviewMarkers": [{}]}, "C0": {"processedMode": "passthrough"}}
        m.work(at(2026, 12, 26, 12))
        self.assertEqual(self.titles(), ["D: D ep0"])
        self.assertFalse(self.W.ads_served or self.p()["queue"])
        self.assertEqual(set(self.p()["skipped"]), {"A|A0", "B|B0", "C|C0"})


class ByHand(Case):
    def setUp(self):
        super().setUp()
        self.edit(lambda p: p.update(blocked={"A|A20": "x", "B|B20": "x"}))  # so the random pick can't get there first

    def queue(self, *ids):
        self.edit(lambda p: p["queue"].extend({"id": i, "show": i[0], "title": i} for i in ids))

    def test_goes_on_top_and_swaps_out_the_oldest(self):
        first = self.fill()
        self.queue("A|A20")
        self.assertTrue(m.work(at(2026, 12, 26, 13)))
        self.assertEqual(self.titles(), ["A: A ep20"] + first[:-1])
        self.assertIn("A|A20", self.W.discord[-1])

    def test_goes_before_the_automatic_ones(self):
        self.queue("B|B20")
        self.fill()
        self.assertEqual((self.titles()[-1], len(self.titles())), ("B: B ep20", 8))

    def test_no_room_when_all_are_kept(self):
        first = self.fill()
        self.edit(lambda p: p.update(keep=list(p["card"])))
        self.queue("A|A20")
        m.work(at(2026, 12, 26, 13))
        self.assertEqual((self.titles(), self.p()["queue"]), (first, []))
        self.assertIn("no room", self.p()["skipped"]["A|A20"]["why"])

    def test_gone_from_the_feed_or_show_removed(self):
        self.queue("A|nope", "Z|Z1")
        self.fill()
        self.assertEqual((len(self.titles()), self.p()["queue"]), (8, []))
        self.assertEqual(set(self.p()["skipped"]), {"A|nope", "Z|Z1"})

    def held(self, during):
        """Run a pass; when MinusPod is asked for the first episode, do `during` before it answers."""
        self.W.gate = (threading.Event(), threading.Event())
        t = threading.Thread(target=lambda: m.work(at(2026, 12, 26, 13)))
        t.start()
        self.assertTrue(self.W.gate[0].wait(10))
        try:
            during()
        finally:
            gate, self.W.gate = self.W.gate, None
            gate[1].set()
            t.join(20)
        self.assertFalse(t.is_alive())

    def test_card_can_be_edited_while_an_episode_is_cleaned(self):
        first = self.fill()
        self.queue("A|A20")
        self.held(lambda: web.change("main", lambda p: p["card"].pop(0)))
        self.assertEqual(self.titles(), ["A: A ep20"] + first[1:])

    def test_taken_back_while_being_cleaned(self):
        first = self.fill()
        self.queue("A|A20")
        self.held(lambda: web.episode_unqueue({"card": "main", "id": "A|A20"}))
        self.assertEqual((self.titles(), self.p()["skipped"], m.NOW), (first, {}, {}))

    def test_skip_and_stop(self):
        self.fill()
        self.edit(lambda p: p.update(want=2))
        self.held(lambda: web.episode_skip({"id": m.NOW["id"]}))
        self.assertEqual((self.p()["want"], self.p()["skipped"]), (0, {}))
        now = self.titles()
        self.edit(lambda p: p.update(want=2))
        self.held(lambda: web.card_stop({"card": "main"}))
        self.assertEqual((self.titles(), self.p()["want"]), (now, 0))





class Trouble(Case):
    def test_nothing_works_then_recovers(self):
        self.W.mode = {"*": "gone"}
        with self.assertRaisesRegex(m.Stop, "No episode made it"):
            self.fill()
        self.assertEqual(self.W.cards, {})
        self.W.mode = {}
        self.assertEqual(len(self.fill()), 8)

    def test_one_refused_upload_does_not_block_the_rest(self):
        self.W.upload_fail = {"x"}
        self.assertEqual(len(self.fill()), 8)
        self.assertEqual(len(self.p()["skipped"]), 1)

    def test_not_ready_conversion_and_no_icons(self):
        self.W.poll_404 = self.W.icon_fail = True
        self.assertEqual(len(self.fill()), 8)

    def test_app_settings_survive(self):
        self.fill()
        c = self.card()
        c["title"], c["metadata"]["cover"], c["content"]["config"] = "Her Card", {"imageL": "pic"}, {"fromApp": 1}
        self.swap(1)
        c = self.card()
        self.assertEqual((c["title"], c["metadata"]["cover"], c["content"]["config"], self.p()["title"]),
                         ("Her Card", {"imageL": "pic"}, {"fromApp": 1}, "Her Card"))

    def test_deleted_playlist_is_remade(self):
        self.fill()
        self.W.cards.clear(); self.W.discord.clear()
        self.swap(1)
        self.assertEqual(len(self.titles()), 8)
        self.assertIn("Link it", self.W.discord[0])

    def test_sign_in_renews_once(self):
        threads = [threading.Thread(target=m.token) for _ in range(8)]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual((self.W.renewals, m.keys()["tokens"]["refresh_token"]), (1, "r0x"))
        self.assertEqual(oct(os.stat(m.DATA + "/secrets.json").st_mode)[-3:], "600")
        with m.editing("secrets") as k: k["tokens"]["expires"] = 0
        self.W.auth_fail = True
        with self.assertRaisesRegex(m.Stop, "expired"):
            m.token()

    def test_one_copy_at_a_time(self):
        with m.lock("running"), self.assertRaisesRegex(m.Stop, "already running"):
            m.serve()

    def test_failed_edit_saves_nothing(self):
        with self.assertRaises(ZeroDivisionError):
            with m.editing("state") as s:
                s["kick"] = 99
                1 / 0
        self.assertEqual(m.load()["kick"], 0)

    def loop(self, *steps):
        """Run the main loop, doing one step each time it goes to wait, then stop it. Returns the waits."""
        steps, waits = list(steps), []
        def idle(pause, seen):
            waits.append(pause)
            if not steps: raise KeyboardInterrupt
            steps.pop(0)()
        with mock.patch.object(m, "idle", idle), self.assertRaises(KeyboardInterrupt):
            m.forever()
        return waits

    def test_recovery_and_heartbeat(self):
        with m.editing("secrets") as k: k.update(healthcheck_url=BASE + "/ping", minuspod_token="mp_bad")
        def fixed():
            self.assertEqual(self.W.pings, 0)
            self.assertIn("refused the API token", m.TROUBLE["problem"])
            with m.editing("secrets") as k: k["minuspod_token"] = "mp_ok"
        self.loop(fixed, lambda: None)
        self.assertEqual((self.W.pings, m.TROUBLE["problem"]), (2, ""))
        self.assertIn("needs you", self.W.discord[0])
        self.assertEqual([x for x in self.W.discord if "working again" in x], [self.W.discord[-1]])

    def test_no_heartbeat_or_server_is_harmless(self):
        m.ping()
        with m.editing("secrets") as k: k["healthcheck_url"] = "http://127.0.0.1:1/x"
        m.ping()

    def test_loop_reports_a_problem_once(self):
        with m.editing("secrets") as k: k["minuspod_token"] = "mp_bad"
        waits = self.loop(lambda: None, lambda: None)
        self.assertEqual((len(self.W.discord), waits), (1, [900] * 3))

    def test_waiting_ends_when_something_is_asked_for(self):
        seen, t0 = m.load()["kick"], time.monotonic()
        with mock.patch.object(m.time, "sleep", lambda n: m.kick()):
            m.idle(500, seen)
        self.assertLess(time.monotonic() - t0, 5)

    def test_message_lists_new_off_and_skipped(self):
        old = self.fill()
        self.assertNotIn("Off the card", self.W.discord[-1])
        with mock.patch.object(m, "pick", self.first_gone(m.pick)):
            self.swap(2)
        msg, now = self.W.discord[-1], self.titles()
        self.assertEqual({t for t in old if t in msg.split("Off the card:")[1]}, set(old) - set(now))
        self.assertIn("Skipped:", msg); self.assertIn("MinusPod gave up on it", msg)
        self.assertNotIn("still missing", msg)

    def first_gone(self, real):
        """The first pick is an episode MinusPod can't process."""
        seen = []
        def pick(*a):
            ep = real(*a)
            if ep and not seen:
                seen.append(1); self.W.mode["*"] = "gone"
            else:
                self.W.mode = {}
            return ep
        return pick

    def test_message_says_when_some_are_missing(self):
        real, n = m.fetch, []
        def fetch(pl, ep):
            n.append(1)
            if len(n) > 3: raise m.Skip("nope")
            return real(pl, ep)
        with mock.patch.object(m, "fetch", fetch):
            self.assertFalse(m.tick("main", at(2026, 12, 26, 12)))
        self.assertIn("5 still missing", self.W.discord[-1])

    def test_run_and_check(self):
        first = self.fill()
        m.run()
        self.assertTrue(m.tick("main", at.now()))
        self.assertEqual(self.titles()[4:], first[:4])
        m.check()
        self.assertIn("A: 30 usable episodes", self.log.getvalue())
        self.assertNotIn("mp_ok", self.log.getvalue())


if __name__ == "__main__":
    unittest.main(warnings="ignore")
