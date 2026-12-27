"""The web page behind Yoto Mixtape: a small JSON API and three static files.

GET  /api/state       everything the page shows
GET  /api/summary     a few numbers for a dashboard such as Homepage
POST /api/<action>    one function below per action, JSON in and out

Keys and sign-ins go in but never come back out; the page only learns whether they are set.
Feed links hold a key too, so episodes are sent without them.
"""
import datetime as dt, hashlib, hmac, http.server, ipaddress, json, os, re, secrets, threading, time
import urllib.error, urllib.parse, urllib.request, xml.etree.ElementTree as ET

import mixtape as m, pictures

HOST = m.env("HOST", "127.0.0.1")
PORT = int(m.env("PORT", "8787"))    # 8787 lets the Yoto sign-in finish by itself when the browser is on this machine
ALLOWED = [h.strip().lower() for h in m.env("ALLOWED_HOSTS", "").split(",") if h.strip()]
UI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")
FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/app.css": ("app.css", "text/css; charset=utf-8"), "/title.woff2": ("title.woff2", "font/woff2")}
SESSION = 90 * 86400
QUICK = {"tries": 2, "timeout": 30}  # someone is waiting, so give up sooner than the refresh does


class Bad(Exception):
    """The request can't be done, with a reason fit to show."""


# ----------------------------------------------------------------- helpers

def text(b, name, longest=300, need=True):
    v = b.get(name)
    v = v.strip() if isinstance(v, str) else ""
    if need and not v:
        raise Bad("Fill in the empty field first.")
    if len(v) > longest:
        raise Bad("That is too long.")
    return v


def number(b, name, low, high):
    v = b.get(name)
    if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= high:
        raise Bad(f"Choose a number from {low} to {high}.")
    return v


def link(b, name, need=True):
    v = text(b, name, 2000, need)
    if not v:
        return ""
    if not re.match(r"https?://", v, re.I):
        v = "http://" + v
    try:
        u = urllib.parse.urlsplit(v)
        u.port
    except ValueError:
        u = None
    if not u or u.scheme.lower() not in ("http", "https") or not u.hostname or re.search(r"[\x00-\x20\x7f]", v):
        raise Bad("That isn't a web address. It should look like http://192.168.1.10:8000")
    return v


def find(conf, pid):
    pl = next((p for p in conf["playlists"] if p["id"] == pid), None)
    if not pl:
        raise Bad("That card isn't here any more. Reload the page.")
    return pl


def show_of(pl, sid):
    x = next((x for x in pl["shows"] if x["id"] == sid), None)
    if not x:
        raise Bad("That show isn't on this card's list any more. Reload the page.")
    return x


def change(pid, edit, republish=True):
    """Edit one playlist's state and send the result to Yoto. If Yoto can't be reached, nothing changes."""
    with m.editing("state") as s:
        pl = find(m.config(), pid)
        p = m.on(s, pid)
        edit(p)
        p.update(planned=0, misses=0)  # what comes next may depend on it
        s["kick"] += 1
        if republish and p["card"]:
            m.publish(s, pl, tries=2)


def without(p, name, i):
    p[name] = [q for q in p[name] if q["id"] != i]


def give_up(pid, i):
    """Stop cleaning an episode, if that is the one being cleaned."""
    if m.NOW.get("id") == i and m.NOW.get("playlist") == pid:
        m.cancel.set()


# ------------------------------------------------------------------- state

def job(now):
    work = dict(now)
    finish, total = work.pop("finish", None), work.pop("total", None)
    if work.get("stage") == "cleaning":  # seconds left and share done; for one that waits, how long it will take
        left = None if finish is None else max(finish - time.time(), 0)
        work.update(left=left, done=None if left is None else max(1 - left / total, 0), takes=total)
    return work


def state(_=None):
    now, conf, s, k = dt.datetime.now(), m.config(), m.load(), m.keys()
    cards = []
    for pl in conf["playlists"]:
        p = m.on(s, pl["id"])
        going, coming, names = m.going(pl, p), m.coming(pl, p), {x["id"]: x["name"] for x in pl["shows"]}
        episode = lambda i, e: {"id": i, "show": e["show"], "name": e.get("name", e["show"]), "title": e["title"]}
        cards.append({
            **pl, "title": p["title"], "linked": bool(p["card_id"]), "started": p["started"], "want": p["want"],
            "next_at": m.next_due(pl, now) if p["started"] else "",
            "shows": [{**{a: x[a] for a in ("id", "name", "icon", "color")}, "dark": pictures.dark(x), "site": urllib.parse.urlsplit(x["rss"]).hostname or ""}
                      for x in pl["shows"]],  # only the site: the link itself may hold a key
            "card": [{**episode(i, p["library"][i]), "duration": p["library"][i]["duration"],
                      "added": p["library"][i].get("added", 0), "keep": i in p["keep"], "leaving": i in going}
                     for i in p["card"]],
            "queue": p["queue"], "coming": coming, "free": m.places(pl, p),
            "next": [{"id": q["id"], "show": q["show"], "name": names.get(q["show"], q["show"]), "title": q["title"],
                      "length": q.get("length", 0), "hand": bool(q.get("hand")), "ready": bool(q.get("ready")), "later": n >= coming}
                     for n, q in enumerate(p["next"])],
            "skipped": sorted(({**episode(i, x), "why": x["why"], "t": x["t"], "unsure": x["unsure"]}
                               for i, x in p["skipped"].items() if x["t"] > time.time() - m.FORGIVE
                               and all(q["id"] != i for q in p["queue"] + p["next"])),  # picked again: no longer left out
                              key=lambda x: -x["t"])[:20]})
    work = job(m.NOW)
    return {"cards": cards, "now": work, "beside": job(m.BESIDE) if m.BESIDE.get("id") != work.get("id") else {}, "problem": m.TROUBLE["problem"], "max_card": m.MAX_CARD,
            "colors": m.COLORS, "pictures": list(pictures.PICTURES), "time": now.isoformat(timespec="minutes"),
            "ready": {"minuspod": bool(k["minuspod_token"]), "yoto": bool(k["tokens"].get("refresh_token"))},
            "settings": {"minuspod_url": conf["minuspod_url"], "minuspod_web": conf["minuspod_web"],
                         "allow_unsure": conf["allow_unsure"], "max_wait": conf["max_wait"],
                         "client_id": k["client_id"], "redirect": m.REDIRECT, "discord": bool(k["discord_webhook"]),
                         "healthcheck": bool(k["healthcheck_url"]), "password": bool(k["password"])},
            "log": list(m.LOG)[-80:]}


def summary():
    now, conf, s, k = dt.datetime.now(), m.config(), m.load(), m.keys()
    on = [(pl, m.on(s, pl["id"])) for pl in conf["playlists"]]
    due = min((d for pl, p in on if p["started"] and (d := m.next_due(pl, now))), default="")
    day = dt.datetime.fromisoformat(due) if due else None
    seconds = sum(p["library"][i]["duration"] for _, p in on for i in p["card"])
    stage = m.NOW.get("stage")
    return {"episodes": sum(len(p["card"]) for _, p in on), "hours": round(seconds / 3600, 1),
            "next": f"{day:%a %b} {day.day}" if day else "By hand" if any(p["started"] for _, p in on) else "Not set",
            "status": "Signed out" if not k["tokens"].get("refresh_token")
            else "Needs you" if not k["minuspod_token"] or m.TROUBLE["problem"] and m.TROUBLE["you"]
            else "Retrying" if m.TROUBLE["problem"] else "Removing ads" if stage == "cleaning" else "Sending" if stage else "Up to date"}


# ------------------------------------------------------------------- cards

def card_add(b):
    title = text(b, "title", 100)
    with m.editing("config") as conf:
        pid = "p" + secrets.token_hex(4)
        conf["playlists"].append(m.new_playlist(pid))
    with m.editing("state") as s:
        m.on(s, pid)["title"] = title
    return {"id": pid}


def card_delete(b):
    with m.editing("config") as conf:
        if len(conf["playlists"]) < 2:
            raise Bad("This is the only card, so it has to stay.")
        conf["playlists"].remove(find(conf, b.get("card")))
    if m.NOW.get("playlist") == b["card"]:
        m.cancel.set()
    with m.editing("state") as s:
        s["playlists"].pop(b["card"], None)


def card_save(b):
    pid, title, day = b.get("card"), text(b, "title", 100), b.get("day")
    tracks, swap = number(b, "tracks", 0, 30), number(b, "swap", 0, 30)
    hour, new_days = number(b, "hour", 0, 23), number(b, "new_days", 0, 365)
    if day not in m.DAYS + ["daily", "never"]:
        raise Bad("Choose a day.")
    if tracks and swap > tracks:
        raise Bad("The number that changes can't be more than the number on the card.")
    with m.editing("config") as conf:
        pl = find(conf, pid)
        more, moved = (tracks or 999) > (pl["tracks"] or 999), (day, hour) != (pl["day"], pl["hour"])
        pl.update(tracks=tracks, swap=swap, day=day, hour=hour, new_days=new_days)
    named = m.on(m.load(), pid)["title"] != title

    def edit(p):
        now = dt.datetime.now()
        if p["started"] and moved:
            p["due"] = m.last_due(pl, now) or p["due"]  # the new day counts from its next turn, not at once
        if p["started"] and more and day != "never" and (p["fill"] or not p["want"]):
            m.begin(pl, p, now, fill=True)
    change(pid, edit, republish=False)
    if named:
        change(pid, lambda p: p.update(title=title, rename=True))


def card_fill(b):
    """Start a refresh now. how: fill the empty places, or swap the usual number."""
    pl = find(m.config(), b.get("card"))
    if not pl["shows"]:
        raise Bad("Add a show first.")
    change(pl["id"], lambda p: m.begin(pl, p, dt.datetime.now(), fill=b.get("how") != "swap"), republish=False)


def card_stop(b):
    change(b.get("card"), lambda p: p.update(want=0, fill=False), republish=False)
    queued = {q["id"] for q in m.on(m.load(), b["card"])["queue"]}
    if m.NOW.get("playlist") == b["card"] and m.NOW.get("id") not in queued and not m.NOW.get("ahead"):
        m.cancel.set()


def card_order(b):
    ids = b.get("ids")
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise Bad("That order can't be used.")

    def edit(p):
        want = [i for i in dict.fromkeys(ids) if i in p["card"]]
        p["card"] = [i for i in p["card"] if i not in want] + want  # anything that arrived meanwhile stays in front
    change(b.get("card"), edit)


# ---------------------------------------------------------------- episodes

def episode_list(b):
    pl = find(m.config(), b.get("card"))
    x = show_of(pl, b.get("show"))
    try:
        found = m.episodes(x["id"], m.feeds([x], must=True, **QUICK)[x["id"]], every=True)
    except (ET.ParseError, ValueError):
        raise Bad("MinusPod's feed for this show can't be read. Check the show in MinusPod.")
    p = m.on(m.load(), pl["id"])
    queued, planned = {q["id"] for q in p["queue"]}, {q["id"] for q in p["next"]}

    def where(e):
        i = e["id"]
        return ("card" if i in p["card"] else "queue" if i in queued else "next" if i in planned else "blocked" if i in p["blocked"] else
                "played" if i in p["used"] else "")
    return {"episodes": [{"id": e["id"], "title": e["title"], "pub": e["pub"], "length": e["length"], "note": e["note"],
                          "can": e["can"], "where": where(e), "used": p["used"].get(e["id"], {}).get("t", 0)}
                         for e in sorted(found, key=lambda e: -e["pub"])]}


def picked(b, name, extra):
    """Put an episode in "queue" (goes on now) or "next" (goes on at the next refresh)."""
    i, show, title = text(b, "id", 2000), text(b, "show", 300), text(b, "title", 1000)
    pl = find(m.config(), b.get("card"))
    show_of(pl, show)

    def edit(p):
        if i in p["card"]:
            raise Bad("That episode is already on the card.")
        if extra.get("out") and extra["out"] not in p["card"]:
            raise Bad("The episode it replaces is already off the card.")
        if extra.get("out") in p["keep"]:
            raise Bad("The episode it replaces is a kept one. Stop keeping it first.")
        if extra.get("out") and any(q.get("out") == extra["out"] and q["id"] != i for q in p["queue"]):
            raise Bad("Another episode is already taking that one's place.")
        old = next((q for q in p["queue"] + p["next"] if q["id"] == i), {})
        without(p, "queue", i)
        without(p, "next", i)
        if len(p[name]) >= 50:
            raise Bad("There are already 50 episodes waiting.")
        p["blocked"].pop(i, None)
        p["passed"].pop(i, None)
        p[name].append({"id": i, "show": show, "title": title, **extra, **({"ready": True} if old.get("ready") else {})})
        p["next"].sort(key=lambda q: not q.get("hand"))  # those picked by hand go first
    change(pl["id"], edit, republish=False)


def episode_add(b):
    """Put it on now. out: the episode whose place it takes; without one, the oldest leaves if the card is full."""
    out = text(b, "out", 2000, need=False)
    picked(b, "queue", {"out": out} if out else {})


HEARD = {}  # episodes being checked, and where MinusPod has them. /listen plays these and nothing else.


def checked(b):
    """An episode that was left out as unsure, with its details as MinusPod has them now."""
    pl = find(m.config(), b.get("card"))
    q = {"id": text(b, "id", 2000), "show": show_of(pl, text(b, "show"))["id"]}
    try:
        ep = m.look_up(pl, q, **QUICK)
    except (m.Skip, ET.ParseError, ValueError):
        raise Bad("That episode isn't in the show's feed any more.")
    if not m.address(ep):
        raise Bad("MinusPod doesn't have that episode.")
    return ep, m.details(ep, **QUICK)


def episode_check(b):
    """What to decide about an episode: each piece that may be an ad, with the words in it and around it."""
    ep, d = checked(b)
    what = m.standing(d)
    if what != "held":
        return {"what": what, "pieces": []}
    HEARD.pop(ep["id"], None)
    HEARD[ep["id"]] = m.address(ep)
    while len(HEARD) > 20:
        HEARD.pop(next(iter(HEARD)), None)
    said = m.words(ep, **QUICK)
    part = lambda a, z: " ".join(w for t, w in said if a <= t < z)
    return {"what": what, "pieces": [{
        "start": x["start"], "end": x["end"], "ad": True if x.get("approved") else None,
        "before": part(x["start"] - 8, x["start"]), "text": part(x["start"], x["end"]), "after": part(x["end"], x["end"] + 8),
    } for x in d["pendingReviewMarkers"]]}


def episode_decide(b):
    """Have the pieces called an ad cut, then put the episode on. It is checked again like any other before it goes on."""
    to, given = b.get("to"), b.get("pieces")
    if to not in ("queue", "next") or not isinstance(given, list):
        raise Bad("That request can't be read.")
    ep, d = checked(b)
    what = m.standing(d)
    held = d["pendingReviewMarkers"] if what == "held" else []
    said = {(x.get("start"), x.get("end")): x.get("ad") for x in given if isinstance(x, dict)}
    if set(said) != {(x["start"], x["end"]) for x in held}:
        raise Bad("This episode has changed in MinusPod. Check it again.")
    ads = [said[x["start"], x["end"]] for x in held]
    if not all(isinstance(ad, bool) for ad in ads):
        raise Bad("Choose for each part first.")
    once = {"tries": 1, "timeout": 90}
    try:
        if what == "redo":
            m.redo(ep, **once)
        m.decide(ep, held, ads, **once)
    except urllib.error.HTTPError as e:
        m.log(f"MinusPod said {e.code} {e.detail}")
        raise Bad("MinusPod didn't accept that. Try again, or open the episode in MinusPod.")
    picked(b, to, {"hand": True} if to == "next" else {})


def episode_next(b):
    picked(b, "next", {"hand": True})


def episode_pass(b):
    """Take an episode out of "Next up". Another is picked instead, and not this one again for a while."""
    i = text(b, "id", 2000)

    def edit(p):
        without(p, "next", i)
        p["passed"][i] = time.time()
    change(b.get("card"), edit, republish=False)
    if m.NOW.get("ahead"):
        give_up(b["card"], i)


def episode_unqueue(b):
    i = text(b, "id", 2000)
    change(b.get("card"), lambda p: without(p, "queue", i), republish=False)
    give_up(b["card"], i)


def episode_skip(b):
    """Give up on the episode being cleaned."""
    pid, i = m.NOW.get("playlist"), text(b, "id", 2000)
    if not pid or m.NOW.get("id") != i:
        return

    def edit(p):
        if all(q["id"] != i for q in p["queue"]):  # an automatic pick: don't pick it again straight away
            without(p, "next", i)
            p["passed"][i] = time.time()
    change(pid, edit, republish=False)
    give_up(pid, i)


def episode_remove(b):
    i = text(b, "id", 2000)

    def edit(p):
        if i not in p["card"]:
            raise Bad("That episode is already off the card.")
        if len(p["card"]) == 1:
            raise Bad("A Yoto playlist can't be empty. Add another episode before removing this one.")
        p["card"].remove(i)
        if b.get("block"):
            p["blocked"][i] = p["library"][i]["title"]
    change(b.get("card"), edit)


def episode_keep(b):
    i = text(b, "id", 2000)

    def edit(p):
        p["keep"] = [k for k in p["keep"] if k != i] + ([i] if b.get("on") and i in p["card"] else [])
    change(b.get("card"), edit, republish=False)


def episode_block(b):
    i = text(b, "id", 2000)

    def edit(p):
        p["blocked"].pop(i, None)
        if b.get("on"):
            p["blocked"][i] = text(b, "title", 1000)
            without(p, "next", i)
    change(b.get("card"), edit, republish=False)


# ------------------------------------------------------------------- shows

def same_link(a, b):
    tidy = lambda u: re.sub(r"^https?://", "", (u or "").strip(), flags=re.I).rstrip("/")
    return bool(a) and tidy(a) == tidy(b)


def look(url):
    try:
        root = m.fetch_feed(url, 30)
    except (OSError, ValueError, ET.ParseError):
        raise Bad("No podcast feed was found at that address. It has to be the show's RSS link.")
    lengths = sorted(filter(None, (m.seconds(t.text) for t in root.iter(m.ITUNES + "duration"))))
    count = sum(1 for i in root.iter("item") if i.find("enclosure") is not None)
    ch = root.find("channel")
    title = " ".join((ch.findtext("title") or "").split()) if ch is not None else ""
    if not count or not title:
        raise Bad("That feed has no episodes in it.")
    return {"name": title[:100], "rss": url, "by": (ch.findtext(m.ITUNES + "author") or "").strip()[:200], "count": count,
            "minutes": lengths[len(lengths) // 2] // 60 if lengths else 0,
            "explicit": (ch.findtext(m.ITUNES + "explicit") or "").strip().lower() in ("yes", "true", "explicit")}


def show_search(b):
    q = text(b, "q", 2000)
    if re.match(r"https?://", q, re.I):
        return {"results": [look(q)]}
    try:
        r = m.request("GET", m.SEARCH + "?" + urllib.parse.urlencode({"media": "podcast", "limit": 12, "term": q}),
                      dict, tries=2, timeout=15)
    except (OSError, ValueError):
        raise Bad("The podcast search isn't answering. Try again, or paste the show's RSS link.")
    return {"results": [{"name": x.get("collectionName") or "", "by": x.get("artistName") or "", "rss": x["feedUrl"],
                         "count": x.get("trackCount") or 0, "art": x.get("artworkUrl100") or "", "minutes": 0,
                         "explicit": x.get("collectionExplicitness") == "explicit"}
                        for x in r.get("results", []) if x.get("feedUrl")]}


def show_add(b):
    found = look(link(b, "rss"))
    name = text(b, "name", 100, need=False) or found["name"]
    have = m.minuspod("GET", "/feeds", **QUICK)["feeds"]
    try:
        near = m.library_near(name)[:8]
        yoto = m.library_dots([*pictures.YOTO.values(), *near])
    except (OSError, ValueError, m.Stop):  # it's only for looks
        near, yoto = [], {}
    with m.editing("config") as conf:
        pl = find(conf, b.get("card"))
        if any(same_link(x["rss"], found["rss"]) for x in pl["shows"]):
            raise Bad("That show is already on the list.")
        every = [x for p in conf["playlists"] for x in p["shows"]]
        twin = next((x for x in every if same_link(x["rss"], found["rss"])), None)
        if twin:
            show = dict(twin)  # the same show on two cards shares its name, look and MinusPod feed
        else:
            # The id is part of every episode's identity, so it never changes, even if the show is renamed.
            sid, n = name, 1
            while any(sid == x["id"] or m.slug(sid) == x["feed"] for x in every):
                n += 1
                sid = f"{name} {n}"
            there = next((f["slug"] for f in have if same_link(f.get("sourceUrl"), found["rss"])), None)
            feed, n = m.slug(sid), 1
            while not there and any(f["slug"] == feed for f in have):  # MinusPod uses that name for another podcast
                n += 1
                feed = f"{m.slug(sid)}-{n}"
            taken = [x["color"] for x in pl["shows"]]
            show = {"id": sid, "name": name, "feed": there or feed, "rss": found["rss"],
                    "icon": pictures.suggest(name, [x["icon"] for x in pl["shows"]], yoto, [yoto[i] for i in near if i in yoto]),
                    "color": min(m.COLORS, key=taken.count)}
        m.feeds([show], must=True, tries=2, timeout=90)  # MinusPod reads the whole feed first, so give it time
        pl["shows"].append(show)
    # Pick again what comes next, so the new show can be part of it.
    change(b["card"], lambda p: p.update(next=[q for q in p["next"] if q.get("hand")]), republish=False)
    return {"id": show["id"]}


def show_save(b):
    name, glyph, color = text(b, "name", 100), text(b, "icon", 1500), text(b, "color", 7).lower()
    if not pictures.known(glyph):
        raise Bad("Choose a picture.")
    if not re.fullmatch(r"#[0-9a-f]{6}", color):
        raise Bad("Choose a color.")
    dark = b.get("dark", pictures.dark({"icon": glyph}))
    if not isinstance(dark, bool):
        raise Bad("Choose a background.")
    sid, rss, conf = b.get("show"), link(b, "rss", need=False), m.config()
    x = show_of(find(conf, b.get("card")), sid)
    if rss and rss != x["rss"]:
        if any(y["id"] != sid and same_link(y["rss"], rss) for pl in conf["playlists"] for y in pl["shows"]):
            raise Bad("Another show already uses that link.")
        look(rss)
        m.move_feed(x, rss)
    with m.editing("config") as conf:
        show_of(find(conf, b.get("card")), sid)
        cards = [pl["id"] for pl in conf["playlists"] for x in pl["shows"] if x["id"] == sid]
        for pl in conf["playlists"]:
            for x in pl["shows"]:
                if x["id"] == sid:
                    x.update(name=name, icon=glyph, color=color, dark=dark, rss=rss or x["rss"])
    s = m.load()
    for pid in cards:
        p = m.on(s, pid)
        if any(p["library"][i]["show"] == sid for i in p["card"]):
            change(pid, lambda p: None)
        elif rss:
            change(pid, lambda p: None, republish=False)  # look for new episodes


def picture_search(b):
    """Yoto's own pictures. With no words to look for: those that fit the show's name, then one of each kind."""
    q, name = text(b, "q", 100, need=False), text(b, "name", 100, need=False)
    ids = m.library_find(q) if q else [*(pictures.YOTO.get(x) for x in pictures.fits(name)), *m.library_near(name)[:8], *pictures.YOTO.values()]
    return {"results": [{"icon": dots, "words": " ".join(m.library()[i]["words"])} for i, dots in m.library_dots(ids).items()]}


def show_remove(b):
    sid = b.get("show")
    with m.editing("config") as conf:
        pl = find(conf, b.get("card"))
        pl["shows"].remove(show_of(pl, sid))
    if m.NOW.get("show") == sid and m.NOW.get("playlist") == b["card"]:
        m.cancel.set()
    change(b["card"], lambda p: p.update({k: [q for q in p[k] if q["show"] != sid] for k in ("queue", "next")}), republish=False)


# ---------------------------------------------------------------- settings

def minuspod_connect(b):
    url, web, tok = link(b, "url").rstrip("/"), link(b, "web", need=False).rstrip("/"), text(b, "token", 500, need=False)
    k = m.keys()
    if not tok and url != m.config()["minuspod_url"] and k["minuspod_token"]:
        raise Bad("Paste the API token again, because the address changed.")  # never send it somewhere new unasked
    tok = tok or k["minuspod_token"]
    if not tok:
        raise Bad("Paste an API token from MinusPod.")
    try:
        r = m.request("GET", url + "/api/v1/feeds", lambda: {"Authorization": "Bearer " + tok}, tries=1, timeout=15)
        r["feeds"]
    except urllib.error.HTTPError as e:
        raise Bad("MinusPod refused that API token." if e.code in (401, 403) else f"That address answered, but not like MinusPod ({e.code}).")
    except (KeyError, TypeError, ValueError):
        raise Bad("Something answered at that address, but it isn't MinusPod.")
    except OSError:
        raise Bad("Nothing answered at that address. If both run in Docker, use the container's name, like http://minuspod:8000")
    with m.editing("config") as conf:
        conf.update(minuspod_url=url, minuspod_web=web)
    with m.editing("secrets") as k:
        k["minuspod_token"] = tok
    m.kick()


def yoto_start(b):
    return {"url": m.yoto_link(text(b, "client_id", 200))}


def yoto_finish(b):
    m.yoto_finish(text(b, "address", 5000))


def ads_save(b):
    with m.editing("config") as conf:
        conf.update(allow_unsure=bool(b.get("allow_unsure")), max_wait=number(b, "max_wait", 10, 1440))
    m.kick()


def alerts_save(b):
    """Each of discord and healthcheck: a new link, "" to turn it off, or missing to leave it."""
    new = {field: link(b, name, need=False) for name, field in
           (("discord", "discord_webhook"), ("healthcheck", "healthcheck_url")) if name in b}
    with m.editing("secrets") as k:
        k.update(new)


def alerts_test(_):
    if not m.notify("🎧 Yoto Mixtape can post here."):
        raise Bad("Discord didn't accept the message. Check the webhook link.")


# ---------------------------------------------------------------- password

def hashed(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()


def right(password):
    salt, _, want = m.keys()["password"].partition("$")
    return bool(want) and hmac.compare_digest(hashed(password, salt), want)


def seal(k, until):
    return hmac.new((k["session_key"] + k["password"]).encode(), str(until).encode(), "sha256").hexdigest()


def cookie():
    k, until = m.keys(), int(time.time()) + SESSION
    return f"mixtape={until}.{seal(k, until)}; Path=/; Max-Age={SESSION}; HttpOnly; SameSite=Strict"


def signed_in(header):
    k = m.keys()
    if not k["password"]:
        return True
    got = re.search(r"(?:^|;\s*)mixtape=(\d{1,12})\.([0-9a-f]{64})", header or "")
    return bool(got) and int(got[1]) > time.time() and hmac.compare_digest(seal(k, int(got[1])), got[2])


guess = threading.Lock()


def check_password(b):
    with guess:  # one guess at a time, and a wrong one costs a second
        if not right(text(b, "password", 200)):
            time.sleep(1)
            raise Bad("That isn't the password.")


def login(b):
    check_password(b)
    return {"cookie": cookie()}


def password_save(b):
    new = text(b, "new", 200, need=False)
    if m.keys()["password"]:
        check_password(b)
    if new and len(new) < 8:
        raise Bad("Use at least 8 characters.")
    salt = secrets.token_hex(16)
    with m.editing("secrets") as k:
        k["session_key"] = secrets.token_hex(32)  # signs out every browser
        k["password"] = salt + "$" + hashed(new, salt) if new else ""
    return {"cookie": cookie()} if new else {}


ACTIONS = {f.__name__: f for f in (
    card_add, card_delete, card_save, card_fill, card_stop, card_order, episode_list, episode_add, episode_next, episode_check, episode_decide,
    episode_pass, episode_unqueue, episode_skip, episode_remove, episode_keep, episode_block, show_search, show_add, show_save, show_remove,
    picture_search, minuspod_connect, yoto_start, yoto_finish, ads_save, alerts_save, alerts_test, password_save, login)}


# ------------------------------------------------------------------ server

def host_ok(header):
    """Only answer to local names, so a website can't point its own name at this page (DNS rebinding)."""
    h = (urllib.parse.urlsplit("//" + (header or "")).hostname or "").lower().rstrip(".")
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        return bool(h) and ("." not in h or h in ALLOWED or
                            h.endswith((".local", ".localhost", ".lan", ".home", ".internal", ".home.arpa", ".ts.net")))


class Handler(http.server.BaseHTTPRequestHandler):
    timeout = 60
    server_version, sys_version = "Mixtape", ""

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json", **headers):
        body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        for k, v in {"Content-Type": ctype, "Content-Length": str(len(body)), "Cache-Control": "no-store",
                     "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                     "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
                     "connect-src 'self'; media-src 'self'; img-src 'self' https:; form-action 'none'; base-uri 'none'; frame-ancestors 'none'",
                     **{k.replace("_", "-"): v for k, v in headers.items()}}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/healthz":
            return self.send(200, {"ok": True})
        if not host_ok(self.headers.get("Host")):
            return self.send(403, b"Add this name to ALLOWED_HOSTS to use it.", "text/plain")
        if path in FILES:
            with open(os.path.join(UI, FILES[path][0]), "rb") as f:
                return self.send(200, f.read(), FILES[path][1])
        if path == "/icon.png":  # the picture the player shows, drawn by the same code
            q = dict(urllib.parse.parse_qsl(query))
            c = "#" + q.get("c", "")
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", c):
                c = "#888888"
            return self.send(200, pictures.picture(q.get("g", "?"), c, q.get("dark") == "1"), "image/png", Cache_Control="max-age=86400")
        if path in ("/logo.png", "/touch.png"):  # for the browser tab and Docker, and for a phone's home screen
            return self.send(200, pictures.logo("#1f2547" if path == "/touch.png" else None), "image/png", Cache_Control="max-age=86400")
        if path == "/api/summary":  # for a dashboard, which can't sign in: numbers only, no names
            return self.send(200, summary())
        if path == "/cover":  # from here rather than MinusPod, as a page may only read the pixels of its own pictures
            if not signed_in(self.headers.get("Cookie")):
                return self.send(401, {"error": "Enter the password.", "login": True})
            sid = dict(urllib.parse.parse_qsl(query)).get("show")
            x = next((x for pl in m.config()["playlists"] for x in pl["shows"] if x["id"] == sid), None)
            try:
                data, kind = m.cover(x) if x else (b"", None)
            except OSError:
                kind = None
            return self.send(200, data, kind) if kind else self.send(404, {"error": "This show has no cover."})
        if path == "/listen":
            return self.listen(dict(urllib.parse.parse_qsl(query)).get("id"))
        if path == "/callback":  # Yoto's sign-in lands here when the browser is on this machine; its state code proves it's ours
            try:
                m.yoto_finish(self.path)
            except m.Stop as e:
                return self.send(400, str(e).encode(), "text/plain; charset=utf-8")
            return self.send(303, b"", Location="/#settings")
        if path == "/api/state":
            if not signed_in(self.headers.get("Cookie")):
                return self.send(401, {"error": "Enter the password.", "login": True})
            return self.send(200, state())
        self.send(404, {"error": "Not found."})

    def listen(self, i):
        """Pass on the part of an episode the browser asks for, so its player can jump to the piece in doubt."""
        if not signed_in(self.headers.get("Cookie")):
            return self.send(401, {"error": "Enter the password.", "login": True})
        part = self.headers.get("Range") or ""
        try:
            r = m.original(HEARD[i], part if re.fullmatch(r"bytes=\d*-\d*", part) else "")
        except (KeyError, OSError):
            return self.send(404, {"error": "MinusPod doesn't have this episode's audio."})
        with r:
            self.send_response(r.status)
            for k in ("Content-Length", "Content-Range"):
                if r.headers.get(k):
                    self.send_header(k, r.headers[k])
            for k, v in (("Content-Type", "audio/mpeg"), ("Accept-Ranges", "bytes"), ("Cache-Control", "no-store"),
                         ("X-Content-Type-Options", "nosniff")):
                self.send_header(k, v)
            self.end_headers()
            while chunk := r.read(65536):
                self.wfile.write(chunk)

    def do_POST(self):
        action = ACTIONS.get(self.path.removeprefix("/api/"))
        # A page on another site can't add this header without permission, which is never given.
        if not host_ok(self.headers.get("Host")) or self.headers.get("X-Mixtape") != "1":
            return self.send(403, {"error": "Refused."})
        if not action:
            return self.send(404, {"error": "Not found."})
        if action is not login and not signed_in(self.headers.get("Cookie")):
            return self.send(401, {"error": "Enter the password.", "login": True})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 <= size <= 200_000:
                raise Bad("That is too much at once.")
            b = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(b, dict):
                raise ValueError
        except Bad as e:
            return self.send(413, {"error": str(e)})
        except ValueError:
            return self.send(400, {"error": "That request can't be read."})
        try:
            out = action(b) or {}
        except (Bad, m.Stop) as e:
            return self.send(400, {"error": str(e)})
        except OSError as e:  # includes everything urllib raises
            m.log(f"{action.__name__}: {type(e).__name__}: {e} {getattr(e, 'detail', '')}")
            return self.send(502, {"error": "Yoto or MinusPod didn't answer properly, so the card was left as it was. Try again in a minute."})
        except Exception as e:
            m.log(f"{action.__name__} failed: {type(e).__name__}: {e}")
            return self.send(500, {"error": f"Something went wrong ({type(e).__name__}). The log under Settings has the details."})
        set_cookie = out.pop("cookie", None)
        self.send(200, out, **({"Set_Cookie": set_cookie} if set_cookie else {}))


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, *a):
        pass  # a browser hung up


def start():
    server = Server((HOST, PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    m.log(f"Web page on http://{'localhost' if HOST in ('127.0.0.1', '0.0.0.0', '::') else HOST}:{server.server_port}")
    return server
