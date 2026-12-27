"""Filling, swapping, refusing ads, and recovering. Run: python3 -m unittest discover -s tests"""
import collections, os, re, threading, time, unittest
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
    def test_a_file_about_to_be_cut_again_is_not_used(self):
        """While MinusPod works it reports nothing held, though the file it still has may hold an ad."""
        self.fill()
        self.W.detail["A7"] = {"status": "processing"}
        self.edit(lambda p: p["queue"].append({"id": "A|A7", "show": "A", "title": "A ep7"}))
        seen, real = [], m.nap
        def nap(pause, ep, w):
            seen.append((pause, len(self.W.uploads)))
            if pause == 15:
                self.W.detail["A7"] = {"pendingReviewMarkers": [{"start": 1, "end": 2}]}
            real(pause, ep, w)
        before = len(self.W.uploads)
        with mock.patch.object(m, "nap", nap):
            m.work_queue()
        self.assertIn((15, before), seen)
        self.assertEqual((len(self.W.uploads), self.p()["skipped"]["A|A7"]["why"]), (before, "1 possible ad left in"))

    def test_the_newest_cut_is_asked_for(self):
        self.W.version = "-v1"  # by this name MinusPod would send the older cut, if it still has it
        pl = m.playlist("main")
        eps = m.episodes("A", m.feeds(pl["shows"])["A"])
        self.assertTrue(eps[0]["url"].endswith("/episodes/A/A0.mp3?key=K"), eps[0]["url"])

    def test_episodes_are_kept_long_enough(self):
        shows = m.playlist("main")["shows"]
        m.feeds(shows)
        self.assertEqual({f["retentionDaysOverride"] for f in self.W.feeds.values()}, {30})
        for slug, days in zip("abcd", (7, 0, 60, None)):
            self.W.feeds[slug]["retentionDaysOverride"] = days
        m.feeds(shows)
        self.assertEqual([self.W.feeds[n]["retentionDaysOverride"] for n in "abcd"], [30, 0, 60, 30])
        self.W.patches.clear()
        m.feeds(shows)
        self.assertEqual(self.W.patches, [])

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
        self.swap(8)
        self.assertLessEqual({"A: A ep0", "B: B ep0", "C: C ep0"}, set(self.titles()))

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

    def test_swap_takes_the_place_of_the_one_it_replaces(self):
        first, ids = self.fill(), self.p()["card"]
        self.edit(lambda p: p["queue"].append({"id": "A|A20", "show": "A", "title": "x", "out": ids[2]}))
        m.work(at(2026, 12, 26, 13))
        self.assertEqual(self.titles(), first[:2] + ["A: A ep20"] + first[3:])
        self.edit(lambda p: (p["keep"].append(ids[4]),  # kept after it was asked for, so the oldest goes instead
                             p["queue"].append({"id": "B|B20", "show": "B", "title": "x", "out": ids[4]})))
        m.work(at(2026, 12, 26, 13))
        self.assertIn(first[4], self.titles())
        self.assertEqual((self.titles()[0], len(self.titles())), ("B: B ep20", 8))

    def test_nothing_changes_when_a_swap_does_not_fit(self):
        first, ids = self.fill(), self.p()["card"]
        self.edit(lambda p: (p.update(keep=ids[1:]), p["queue"].append({"id": "A|A20", "show": "A", "title": "x", "out": ids[0]})))
        self.W.dur = 3500  # with the kept ones, over Yoto's limit
        with mock.patch.object(m, "MAX_CARD", 7 * 1500 + 3000):
            m.work(at(2026, 12, 26, 13))
        self.assertEqual((self.p()["card"], self.titles()), (ids, first))


class NextUp(Case):
    def setUp(self):
        super().setUp()
        self.edit(lambda p: p.update(blocked={"A|A20": "x", "B|B20": "x"}))  # so the first fill can't pick them

    def work(self, times=1, when=at(2026, 12, 26, 13)):
        for _ in range(times): m.work(when)

    def next(self): return [q["id"] for q in self.p()["next"]]
    def hand(self, *ids): self.edit(lambda p: p.update(planned=0, blocked={}, next=[{"id": i, "show": i[0], "title": i, "hand": True} for i in ids]))

    def test_shown_ahead_and_used_on_the_day(self):
        first = self.fill()
        self.work()
        plan = self.next()
        self.assertEqual((len(plan), {i[0] for i in plan}), (4, set("ABCD")))  # as balanced as picking one by one
        self.assertFalse(set(plan) & set(self.p()["card"]))
        self.assertEqual([q.get("ready", False) for q in self.p()["next"]], [True, False, False, False])  # one each pass
        kick = m.load()["kick"]
        self.work(3)
        self.assertEqual((self.next(), all(q["ready"] for q in self.p()["next"]), m.load()["kick"]), (plan, True, kick + 3))
        self.work()
        self.assertEqual((m.load()["kick"], self.titles()), (kick + 3, first))  # nothing left to do, card untouched
        self.assertTrue(m.tick("main", at(2027, 1, 2, 2)))
        self.assertEqual((self.p()["card"][:4][::-1], self.titles()[4:]), (plan, first[:4]))
        self.work(when=at(2027, 1, 2, 3))
        self.assertEqual((len(self.next()), set(self.next()) & set(plan)), (4, set()))

    def test_nothing_is_planned_before_someone_starts_it(self):
        m.write("state.json", {})
        self.work()
        self.assertEqual((self.p()["next"], self.W.hits), ([], {}))

    def test_nothing_is_planned_without_a_schedule_but_picks_are_cleaned(self):
        self.fill()
        self.conf(day="never")
        self.hand("A|A20")
        self.work(2)
        self.assertEqual([(q["id"], q["ready"]) for q in self.p()["next"]], [("A|A20", True)])

    def test_own_picks_go_first_and_extra_ones_wait(self):
        self.fill()
        ids = [f"{n}|{n}{k}" for k in (20, 21) for n in "ABC"]
        ids = [i for i in ids if i not in self.p()["card"]][:5]
        self.hand(ids[0])
        self.work()
        self.assertEqual((self.next()[0], len(self.next())), (ids[0], 4))
        self.hand(*ids)
        self.work()
        self.assertEqual(self.next(), ids)
        m.tick("main", at(2027, 1, 2, 2))
        self.assertEqual((set(self.p()["card"][:4]), self.next()), (set(ids[:4]), ids[4:]))

    def test_a_trailer_picked_by_hand_is_used(self):
        self.W.titles = {"A20": "Trailer: picked anyway"}
        self.fill()
        self.hand("A|A20")
        m.tick("main", at(2027, 1, 2, 2))
        self.assertIn("A|A20", self.p()["card"])

    def test_new_release_takes_the_place_of_an_older_one(self):
        self.edit(lambda p: p.update(blocked={"A|A0": "x"}))
        self.fill()
        self.work()
        plan = self.next()
        self.edit(lambda p: p.update(blocked={}))  # as if it came out now
        self.work()
        self.assertEqual(self.next(), plan)  # looked at only now and then
        self.edit(lambda p: p.update(planned=time.time() - m.REPLAN - 1))
        self.work()
        better = ["A|A0"] + [i for i in plan if i[0] != "A"]  # its own show's older one gives way
        self.assertEqual(self.next(), better)
        self.edit(lambda p: p.update(planned=0))
        self.work()
        self.assertEqual(self.next(), better)

    def test_a_daily_show_does_not_take_over(self):
        self.W.daily = "A"
        t = self.fill()
        self.assertEqual(collections.Counter(x[0] for x in t), dict.fromkeys("ABCD", 2))
        self.work()
        self.assertEqual({i[0] for i in self.next()}, set("ABCD"))
        plan = [{"id": f"A|A{k}", "show": "A", "title": "x", "ready": True} for k in range(9) if f"A|A{k}" not in self.p()["card"]]
        self.edit(lambda p: p.update(planned=0, next=plan[:4]))  # left by a version that took every new release
        self.work()
        self.assertEqual({i[0] for i in self.next()}, set("ABCD"))

    def test_possible_ads_are_found_early_and_replaced(self):
        self.fill()
        self.hand("A|A20")
        self.W.detail = {"A20": {"pendingReviewMarkers": [{}]}}
        self.work()
        self.assertEqual(self.p()["skipped"]["A|A20"]["unsure"], True)
        self.assertIn("Taken out of Next up", self.W.discord[-1])
        self.work()
        self.assertEqual((len(self.next()), "A|A20" in self.next()), (4, False))

    def test_cleaned_early_is_still_checked_on_the_day(self):
        self.fill()
        self.hand("A|A20")
        self.work()
        self.assertTrue(self.p()["next"][0]["ready"])
        self.W.mode = {"A20": "redirect"}
        m.tick("main", at(2027, 1, 2, 2))
        self.assertFalse("A|A20" in self.p()["card"] or self.W.ads_served)
        self.assertEqual(len(self.titles()), 8)

    def test_a_swap_does_not_wait_for_next_up(self):
        self.fill()
        self.hand("A|A20", "B|B20")
        self.edit(lambda p: p["next"][1].update(ready=True))
        out = self.p()["card"][3]
        for ask in (lambda: web.episode_add({"card": "main", "id": "B|B20", "show": "B", "title": "x", "out": out}),
                    lambda: web.card_fill({"card": "main", "how": "swap"})):
            self.W.mode = {"A20": "busy"}  # MinusPod is still at it
            self.edit(lambda p: p["next"][0].pop("ready", None))
            t = threading.Thread(target=self.work)
            t.start()
            end = time.monotonic() + 10
            while m.NOW.get("id") != "A|A20" and time.monotonic() < end: time.sleep(0.002)
            self.assertEqual((m.NOW.get("id"), m.NOW.get("ahead")), ("A|A20", True))
            ask()
            t.join(10)
            self.assertFalse(t.is_alive())
            self.assertIn("A|A20", self.next())  # still planned, and not held against it
            self.assertEqual((self.p()["misses"], self.p()["skipped"]), (0, {}))
            self.W.mode = {}
            self.work()
        self.assertIn("B|B20", self.p()["card"])
        self.assertNotIn(out, self.p()["card"])

    def test_gives_up_after_a_few_failures(self):
        self.fill()
        self.W.mode = {"*": "gone"}
        self.work(m.MISSES + 3)
        self.assertEqual((self.p()["misses"], len(self.p()["skipped"]), len(self.next())), (m.MISSES, m.MISSES, 4))

    def test_minuspod_away_is_no_alarm(self):
        self.fill()
        with mock.patch.object(m, "feeds", side_effect=ConnectionError("x")):
            self.assertTrue(m.work(at(2026, 12, 26, 13)))
        self.assertEqual((self.next(), self.p()["planned"]), ([], 0))
        self.work()
        self.assertEqual(len(self.next()), 4)

    def test_all_kept_plans_nothing(self):
        self.fill()
        self.edit(lambda p: p.update(keep=list(p["card"])))
        self.work()
        self.assertEqual(self.next(), [])

    def test_gone_from_the_feed(self):
        self.fill()
        self.hand("A|nope")
        m.tick("main", at(2027, 1, 2, 2))
        self.assertIn("not in the show's feed", self.p()["skipped"]["A|nope"]["why"])
        self.assertEqual((len(self.titles()), self.next()), (8, []))


class AsManyAsFit(Case):
    def setUp(self):
        super().setUp()
        self.conf(tracks=0)
        self.start()

    def seconds(self): return sum(self.p()["library"][i]["duration"] for i in self.p()["card"])
    def work(self): m.work(at(2026, 12, 26, 13))

    def test_the_card_is_filled_by_length(self):
        self.W.dur = 1200  # shorter than the feed says, because the ads are gone
        t = self.fill()
        self.assertEqual((len(t), self.p()["want"]), (14, 0))
        self.assertGreater(self.seconds() + 1500, m.MAX_CARD)
        self.assertLessEqual(max(collections.Counter(x[0] for x in t).values()), 4)
        hits = len(self.W.hits)
        self.start()
        self.assertTrue(m.tick("main", at(2026, 12, 26, 12)))  # nothing more fits, and that is fine
        self.assertEqual((self.titles(), len(self.W.hits), self.p()["want"]), (t, hits, 0))

    def test_a_swap_takes_off_the_oldest_and_fills_what_they_leave(self):
        first = self.fill()
        self.assertEqual(len(first), 11)
        self.work()
        c = web.state()["cards"][0]
        self.assertEqual(([e["leaving"] for e in c["card"]], [e["later"] for e in c["next"]]), ([False] * 7 + [True] * 4, [False] * 4))
        self.assertEqual({e["length"] for e in c["next"]}, {1500})
        self.assertTrue(m.tick("main", at(2027, 1, 2, 2)))
        self.assertEqual((set(self.p()["card"][:4]), self.titles()[4:]), ({e["id"] for e in c["next"]}, first[:7]))
        self.assertEqual((self.p()["want"], self.p()["off"]), (0, []))
        self.assertLessEqual(self.seconds(), m.MAX_CARD)

    def test_short_ones_leave_and_as_many_short_ones_fit(self):
        self.fill()
        self.edit(lambda p: [p["library"][i].update(duration=3000) for i in p["card"][-2:]] + [p["card"].pop(0), p["card"].pop(0)])
        self.conf(swap=2)  # two long ones go, and more than two come
        self.work()
        self.assertEqual(len(self.p()["next"]), 4)
        m.tick("main", at(2027, 1, 2, 2))
        self.assertEqual(len(self.titles()), 11)

    def test_kept_ones_stay_and_own_picks_that_do_not_fit_wait(self):
        self.fill()
        old = self.p()["card"][-1]
        ids = [f"{n}|{n}{k}" for k in range(20, 30) for n in "ABCD"]
        ids = [i for i in ids if i not in self.p()["card"]][:6]
        self.edit(lambda p: p.update(keep=[old], next=[{"id": i, "show": i[0], "title": i, "hand": True} for i in ids]))
        self.work()
        self.assertEqual([e["later"] for e in web.state()["cards"][0]["next"]], [False] * 4 + [True] * 2)
        m.tick("main", at(2027, 1, 2, 2))
        self.assertEqual((old in self.p()["card"], set(self.p()["card"][:4])), (True, set(ids[:4])))
        self.assertEqual([q["id"] for q in self.p()["next"]], ids[4:])

    def test_stop_during_an_upload_holds(self):
        real = m.upload
        def upload(*a):
            web.card_stop({"card": "main"})
            return real(*a)
        with mock.patch.object(m, "upload", upload):
            self.fill()
        self.assertEqual((len(self.titles()), self.p()["want"]), (1, 0))

    def test_interrupted_swap_finishes(self):
        self.fill()
        self.W.mode = {"*": "gone"}
        self.assertRaises(m.Stop, m.tick, "main", at(2027, 1, 2, 2))
        self.assertEqual((len(self.titles()), len(self.p()["off"])), (11, 4))
        self.W.mode = {}
        self.assertTrue(m.tick("main", at(2027, 1, 2, 8)))
        self.assertEqual((len(self.titles()), self.p()["off"]), (11, []))


class HeadStart(Case):
    def test_the_next_one_is_cleaned_while_one_is_sent(self):
        self.edit(lambda p: p.update(want=0, queue=[{"id": f"{n}|{n}20", "show": n, "title": n} for n in "AB"]))
        m.beside, seen, real = self.beside, [], m.upload
        def upload(*a):
            self.W.status = {"jobs": [{"episodeId": "B20", "title": "B", "stage": "pass1:detecting", "elapsed": 50}]}
            end = time.monotonic() + 5
            while not seen and time.monotonic() < end:
                s = web.state()
                if s["beside"].get("step"): seen.append((s["now"]["stage"], s["now"]["id"], s["beside"]["id"], s["beside"]["step"], self.W.hits.get("B20")))
                time.sleep(0.002)
            return real(*a)
        with mock.patch.object(m, "upload", upload):
            m.work(at(2026, 12, 26, 13))
        self.assertEqual(seen, [("uploading", "A|A20", "B|B20", "find", 1)])
        self.assertEqual(self.titles(), ["B: B ep20", "A: A ep20"])
        self.settled()

    def settled(self):
        end = time.monotonic() + 5
        while m.BESIDE and time.monotonic() < end: time.sleep(0.002)
        self.assertEqual(m.BESIDE, {})

    def test_what_comes_next(self):
        self.edit(lambda p: p.update(queue=[{"id": "a"}, {"id": "b", "ready": True}], next=[{"id": "c", "ready": True}, {"id": "d"}]))
        ids = lambda i: (m.following(i)[1] or {}).get("id")
        self.assertEqual((ids("x"), ids("a")), ("a", "d"))
        self.edit(lambda p: p.update(misses=m.MISSES))
        self.assertEqual(ids("a"), None)

    def test_trouble_stays_out_of_the_way(self):
        self.edit(lambda p: p.update(queue=[{"id": "A|nope", "show": "A", "title": "x"}]))
        self.beside("x")  # gone from the feed
        self.assertEqual((m.BESIDE, len(self.p()["queue"])), ({}, 1))
        self.edit(lambda p: p.update(queue=[{"id": "A|A20", "show": "A", "title": "x"}]))
        self.W.mode = {"A20": "redirect"}
        with mock.patch.object(m, "watch", lambda *a: self.edit(lambda p: p.update(queue=[]))):
            m.NOW.update(id="x", stage="uploading")
            self.beside("x")  # taken back meanwhile
        self.assertEqual((m.BESIDE, self.W.ads_served), ({}, False))


class HowLong(Case):
    """What the page is told while MinusPod works. The times are from real runs."""
    ep = {"url": "http://x/episodes/a/abc.mp3?key=K", "length": 1000}

    def seen(self, status, w=None):
        self.W.history = [{"processingDurationSeconds": n, "downloadedDuration": 1000} for n in (250, 260, 900)] + [{"x": 1}]
        self.W.status = status
        m.NOW.update(playlist="main", id="A|A1", stage="cleaning", since=time.time(), ahead=False)
        m.watch(self.ep, {} if w is None else w)
        return web.state()["now"]

    def job(self, stage, took, **more): return {"episodeId": "abc", "title": "x", "stage": stage, "elapsed": took, **more}

    def test_time_left(self):
        def left(*a, **k): return self.seen({"jobs": [self.job(*a, **k)]})
        half = {"processed": 500, "total": 1000, "unit": "seconds"}
        n = left("pass1:transcribing", 60, stageDetail=half)  # on pace: 23% done, 260 s in all
        self.assertEqual(n["step"], "listen")
        self.assertAlmostEqual(n["left"], 200, delta=2)
        n = left("pass2:transcribing", 198, progress=85, stageDetail=half)
        self.assertEqual((n["step"], round(n["done"], 2)), ("check", .76))
        self.assertAlmostEqual(n["left"], 62, delta=2)
        self.assertGreater(left("pass2:transcribing", 400, stageDetail=half)["left"], 100)  # a slow day
        self.assertLess(left("pass2:reviewing", 5000)["left"], 60)  # never stuck on a long time at the end
        self.assertEqual([left(x, 130)["step"] for x in ("pass1:detecting:1/3", "pass1:processing", "new thing")], ["find", "cut", "listen"])

    def test_without_past_runs_the_pace_alone_decides(self):
        self.assertEqual(m.estimate(self.job("downloading", 3), 0), ("listen", None, None))
        step, left, total = m.estimate(self.job("pass1:transcribing", 100, stageDetail={"processed": 1, "total": 1}), 0)
        self.assertAlmostEqual(total, 222, delta=1)

    def test_waiting_paused_and_finished(self):
        other = {"jobs": [{**self.job("pass1:transcribing", 9), "episodeId": "abcd", "title": "Other"}]}
        w = {}
        n = self.seen(other, w)
        self.assertEqual((n["step"], n["behind"], n["left"], n["takes"]), ("wait", "Other", None, 260))
        self.assertEqual(self.seen({**other, "processingPaused": True})["step"], "paused")
        w.pop("at")
        self.seen({"jobs": [self.job("pass2:reviewing", 250)]}, w)
        w.pop("at")
        n = self.seen(other, w)  # done, and MinusPod went on to the next
        self.assertEqual((n["step"], n["left"], n["done"]), ("check", 0, 1))
        w.pop("at")
        self.assertEqual(self.seen({**other, "queuedEpisodes": [{"episodeId": "abc"}]}, w)["step"], "wait")  # it has to start over

    def test_no_answer_changes_nothing(self):
        for bad in (None, {"jobs": [{}]}, {"jobs": 5}, []):
            n = self.seen(bad)
            self.assertEqual((n["step"], n["left"], n["done"]), ("", None, None))
        m.NOW.clear()
        self.W.status = None
        self.assertEqual(len(self.fill()), 8)
        self.assertEqual(web.state()["now"], {})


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
        self.assertEqual({t for t in old if re.search(re.escape(t) + r"(?!\d)", msg.split("Off the card:")[1])}, set(old) - set(now))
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
