#!/usr/bin/env python3
"""Yoto Mixtape: keeps Make Your Own cards stocked with ad-free podcast episodes.

MinusPod removes the ads. This program picks episodes, waits for the clean audio,
checks nothing doubtful was left in, uploads it to your Yoto library and updates
the same playlist in place, so a card you linked once keeps changing on its own.
You manage it in the browser (web.py). Python standard library only.

  mixtape.py                  run: web page and scheduled refreshes
  mixtape.py run              ask the running copy for a refresh now
  mixtape.py check            show what is on each card and test the connections
  mixtape.py reset-password   remove the web page's password
"""
import base64, collections, concurrent.futures, contextlib, datetime as dt, email.utils, fcntl, hashlib, http.client, json, os, random, re
import secrets, signal, statistics, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET

import pictures

env = os.environ.get
DATA = env("DATA_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"))
API = env("YOTO_API", "https://api.yotoplay.com")
LOGIN = env("YOTO_LOGIN", "https://login.yotoplay.com")
SEARCH = env("PODCAST_SEARCH", "https://itunes.apple.com/search")
MINUSPOD = env("MINUSPOD_URL", "http://minuspod:8000").rstrip("/")  # only until one is saved in Settings
REDIRECT = "http://127.0.0.1:8787/callback"   # the address registered with Yoto
POLL = float(env("POLL_SECONDS", "0"))        # 0 = do what MinusPod asks
MAX_CARD = int(4.95 * 3600)                   # Yoto allows 5 h per card
MAX_CARD_BYTES = 480_000_000                  # and 500 MB
MAX_TRACK, MIN_TRACK = 60 * 60, 4 * 60
MAX_BYTES = 100_000_000
GAP, USUAL = 10 * 60, 25 * 60                # less room than this counts as full; a guess when a length is unknown
MAX_FEED = 40_000_000
MAX_COVER = 20_000_000
LIBRARY = {"t": 0, "icons": {}, "dots": {}}           # Yoto's own pictures
FORGIVE = 14 * 86400                          # a failed episode gets another chance after this
KEEP_DAYS = 30                                 # MinusPod keeps an episode this long, to be checked or put on later
REPLAN = 6 * 3600                             # how often to look for new releases to put in "Next up"
MISSES = 6                                    # planned episodes that may fail before the rest wait for their turn
SKIP = re.compile(r"\b(trailer|promo|coming soon|introducing|sneak peek|announcement)\b", re.I)
RERUN = re.compile(r"\W*\b(encore|rerun|re-?release|re-?broadcast)\b\W*", re.I)
UA = "YotoMixtape/2.0"
ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
COLORS = ["#e8772e", "#2f7de1", "#2fa35a", "#8a4fd0", "#d13b52", "#0d8f8f", "#b0681a", "#c2378f", "#5a6b1e", "#4a55c7"]


GONE = "it is not in the show's feed any more"


class Skip(Exception):
    """This episode can't be used. Three strikes rest it for two weeks."""
    def __init__(self, msg, strikes=1):
        super().__init__(msg)
        self.strikes = strikes


class Unsure(Exception):
    """MinusPod thinks an ad may still be in there. Not the episode's fault; look again in a few days."""


class Busy(Exception):
    """MinusPod has started on the episode again, so what it has now is about to change."""


class Canceled(Exception):
    """Someone pressed Skip."""


class Later(Exception):
    """Something was asked for while an episode was cleaned ahead of time, so that goes first."""


class Stop(Exception):
    """Needs a person to fix something."""


# What the web page shows about the work in progress. Memory only: a restart starts afresh.
NOW = {}                                 # the episode being worked on
BESIDE = {}                              # the one MinusPod works on while that one is sent to Yoto
TROUBLE = {"problem": "", "retry": 0, "you": False}  # you: it takes a person, trying again won't help
LOG = collections.deque(maxlen=200)
cancel = threading.Event()


def log(msg):
    line = f"{dt.datetime.now():%Y-%m-%d %H:%M} {msg}"
    LOG.append(line)
    print(line, flush=True)


# ------------------------------------------------------------------- files
# config.json: what you chose. state.json: what is on the cards. secrets.json: keys and sign-ins.
# Every change is a short read-change-write under a lock. Nothing holds one while MinusPod
# works, which can take hours, so a card can be edited during a refresh.

def read(name, defaults):
    try:
        with open(os.path.join(DATA, name)) as f:
            d = json.load(f)
    except FileNotFoundError:
        d = {}
    for k, v in defaults.items():
        d.setdefault(k, v)
    return d


def write(name, d):
    os.makedirs(DATA, exist_ok=True)
    path = os.path.join(DATA, name)
    fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(d, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".tmp", path)


@contextlib.contextmanager
def lock(name, wait=True):
    """One holder at a time, across threads and processes. Not re-entrant."""
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, name + ".lock"), "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            raise Stop("Yoto Mixtape is already running with this data folder.")
        yield


@contextlib.contextmanager
def editing(name):
    """Change config, state or secrets. If the block raises, nothing is saved."""
    with lock(name):
        d = {"config": config, "state": load, "secrets": keys}[name]()
        yield d
        write(name + ".json", d)


def new_playlist(pid):
    # tracks: how many episodes, or 0 for as many as fit
    return {"id": pid, "tracks": 0, "swap": 4, "day": "sat", "hour": 1, "new_days": 21, "shows": []}


def config():
    return read("config.json", {"minuspod_url": MINUSPOD, "minuspod_web": "", "allow_unsure": False,
                                "max_wait": 240, "playlists": [new_playlist("main")]})


def playlist(pid):
    return next((p for p in config()["playlists"] if p["id"] == pid), None)


def load():
    # kick: raised whenever there is something new to do, so the main loop wakes up
    return read("state.json", {"playlists": {}, "icons": {}, "kick": 0})


def on(s, pid):
    """One playlist's part of the state."""
    p = s["playlists"].setdefault(pid, {})
    for k, v in {"card_id": "", "title": "Podcast Mixtape", "rename": False, "card": [], "library": {}, "used": {},
                 "skipped": {}, "blocked": {}, "keep": [],
                 "queue": [],                # going on now, picked by hand; "out" is the one it replaces
                 "next": [],                 # going on at the next refresh; "hand": picked by hand, "ready": ads are cut
                 "passed": {},               # taken out of "next" by hand, so not picked for a while
                 "planned": 0, "misses": 0,  # when "next" was last worked out, and how many in it failed since
                 "started": False,           # nothing is automatic until someone starts it
                 "due": "", "want": 0,       # the last refresh begun, and episodes it still has to add
                 "fill": False,              # filling empty places, rather than swapping
                 "off": []}.items():         # with no set number of episodes: those that make room in this swap
        p.setdefault(k, v)
    return p


def keys():
    return read("secrets.json", {"client_id": "", "minuspod_token": "", "tokens": {}, "discord_webhook": "",
                                 "healthcheck_url": "", "password": "", "session_key": ""})


def kick():
    with editing("state") as s:
        s["kick"] += 1


# -------------------------------------------------------------------- http

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


plain = urllib.request.build_opener()
strict = urllib.request.build_opener(NoRedirect)


def request(method, url, headers, body=None, raw=None, ctype="application/json", timeout=120, tries=6):
    """JSON request that rides out rate limits and blips. `headers` is called on each attempt."""
    data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
    for attempt in range(tries):
        req = urllib.request.Request(url, data, method=method, headers={
            "Accept": "application/json", "Content-Type": ctype, "User-Agent": UA, **headers()})
        pause = 2 ** attempt
        try:
            with plain.open(req, timeout=timeout) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            e.detail = e.read()[:300].decode("utf-8", "replace")
            if e.code != 429 and e.code < 500 or attempt == tries - 1:
                raise
            if (e.headers.get("Retry-After") or "").isdigit():
                pause = min(max(pause, int(e.headers["Retry-After"])), 90)
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == tries - 1:
                raise
        time.sleep(POLL or pause)


def form(url, **data):
    req = urllib.request.Request(url, urllib.parse.urlencode(data).encode(), {"User-Agent": UA})
    with plain.open(req, timeout=30) as r:
        return json.load(r)


def token():
    # Yoto's refresh tokens work once, so only one process may renew, and it saves the new one straight away.
    with lock("secrets"):
        k = keys()
        t = k["tokens"]
        if not t.get("refresh_token"):
            raise Stop("Not connected to Yoto yet. Sign in under Settings.")
        if t.get("expires", 0) > time.time() + 120:
            return t["access_token"]
        try:
            r = form(LOGIN + "/oauth/token", grant_type="refresh_token", client_id=k["client_id"],
                     refresh_token=t["refresh_token"])
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403):
                raise Stop("The Yoto sign-in expired. Sign in again under Settings.")
            raise
        keep_tokens(k, r)
        write("secrets.json", k)
        return k["tokens"]["access_token"]


def keep_tokens(k, r):
    k["tokens"] = {"access_token": r["access_token"],
                   "refresh_token": r.get("refresh_token") or k["tokens"].get("refresh_token"),
                   "expires": time.time() + int(r.get("expires_in", 3600))}


def api(method, path, body=None, **kw):
    return request(method, API + path, lambda: {"Authorization": "Bearer " + token()}, body, **kw)


def minuspod(method, path, body=None, **kw):
    t = keys()["minuspod_token"]
    if not t:
        raise Stop("Not connected to MinusPod yet. Connect it under Settings.")
    try:
        return request(method, config()["minuspod_url"] + "/api/v1" + path,
                       lambda: {"Authorization": "Bearer " + t}, body, **kw)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise Stop("MinusPod refused the API token. Make a new one and paste it under Settings.")
        raise


def notify(msg):
    """Post to Discord if a webhook is set. Never gets in the way. True if it was sent."""
    url = keys()["discord_webhook"]
    if not url:
        return False
    try:
        body = {"content": msg[:1900], "allowed_mentions": {"parse": []}}  # titles come from feeds
        plain.open(urllib.request.Request(url, json.dumps(body).encode(), {
            "Content-Type": "application/json", "User-Agent": UA}), timeout=20).close()
        return True
    except Exception as e:  # don't log the URL: it is a secret
        log(f"Discord message not sent ({type(e).__name__})")
        return False


def ping():
    """Tell a healthchecks.io-style monitor the cards are up to date. It alerts when these stop."""
    url = keys()["healthcheck_url"]
    try:
        if url:
            plain.open(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=10).close()
    except (OSError, ValueError):
        pass  # a network blip; a run of misses is what raises the alert


# ----------------------------------------------------------------- sign-in

SIGNING_IN = {}  # the Yoto sign-in under way; it is over in a minute, so memory will do


def yoto_link(client_id):
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
    verifier, st = b64(secrets.token_bytes(48)), b64(secrets.token_bytes(16))
    SIGNING_IN.clear()
    SIGNING_IN.update(state=st, verifier=verifier, client_id=client_id)
    return LOGIN + "/authorize?" + urllib.parse.urlencode({
        "audience": "https://api.yotoplay.com", "response_type": "code", "client_id": client_id,
        "scope": "offline_access user:content:view user:content:manage user:icons:manage",
        "redirect_uri": REDIRECT, "state": st, "code_challenge_method": "S256",
        "code_challenge": b64(hashlib.sha256(verifier.encode()).digest())})


def yoto_finish(address):
    """`address` is where the browser ended up after signing in."""
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(address.strip()).query)
    if not SIGNING_IN or q.get("state") != [SIGNING_IN["state"]]:
        raise Stop("That address isn't from this sign-in. Start again with Sign in to Yoto.")
    if "error" in q:
        raise Stop("Yoto said: " + q.get("error_description", q["error"])[0][:300])
    if "code" not in q:
        raise Stop("That address has no sign-in code in it. Copy the whole address.")
    go = dict(SIGNING_IN)
    SIGNING_IN.clear()
    try:
        r = form(LOGIN + "/oauth/token", grant_type="authorization_code", client_id=go["client_id"],
                 code_verifier=go["verifier"], code=q["code"][0], redirect_uri=REDIRECT)
    except urllib.error.HTTPError as e:
        raise Stop(f"Yoto didn't accept that ({e.code}). Check the client ID, then sign in again.")
    with editing("secrets") as k:
        k["client_id"] = go["client_id"]
        keep_tokens(k, r)
    kick()


# ------------------------------------------------------------------- feeds

def seconds(text):
    try:
        n = 0
        for part in (text or "").strip().split(":"):
            n = n * 60 + int(float(part))
        return n
    except ValueError:
        return 0


def slug(name):
    return (re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            or "show-" + hashlib.sha256(name.encode()).hexdigest()[:8])


def feeds(shows, must=False, **kw):
    """MinusPod's feed link for each show, adding any it doesn't have yet."""
    have = {f["slug"]: f for f in minuspod("GET", "/feeds", **kw)["feeds"]}
    # No sound where an ad was, and flag doubtful ads: by default MinusPod leaves those in without a word.
    want = {"audioReplacementSoundOverride": False, "holdForReview": True}
    out = {}
    for x in shows:
        name = x["feed"]
        f = have.get(name)
        try:
            if not f:
                log(f"Adding {x['name']} to MinusPod")
                # Auto-process off: only the episodes picked for a card cost anything.
                f = minuspod("POST", "/feeds", {"sourceUrl": x["rss"], "slug": name, "maxEpisodes": 500,
                                                "autoProcessOverride": False, "onlyExposeProcessedEpisodes": False}, **kw)
            fix = {k: v for k, v in want.items() if f.get(k) is not v}
            # Kept for a day, say, an episode is gone before its turn comes or anyone has checked it. 0 is for ever.
            days = f.get("retentionDaysOverride")
            if days is None or 0 < days < KEEP_DAYS:
                fix["retentionDaysOverride"] = KEEP_DAYS
            if fix:
                minuspod("PATCH", "/feeds/" + name, fix, **kw)
        except urllib.error.HTTPError as e:
            log(f"{x['name']}: MinusPod said {e.code} {e.detail}")
            if must:
                raise Stop(f"MinusPod could not add this show ({e.code}). Its log or feed list may say why.")
            continue  # leave the show out rather than risk its ads
        out[x["id"]] = f["feedUrl"]
    return out


def move_feed(show, rss):
    """Have MinusPod read a show from another address. Its episodes, and what was cut from them, stay."""
    f = next((f for f in minuspod("GET", "/feeds", tries=2, timeout=30)["feeds"] if f["slug"] == show["feed"]), None)
    if f and f.get("sourceUrl") != rss:  # it refuses a change that changes nothing
        try:
            minuspod("PATCH", "/feeds/" + show["feed"], {"sourceUrl": rss}, tries=1, timeout=90)  # it reads the feed first
        except urllib.error.HTTPError as e:
            if e.code != 400:
                raise
            raise Stop("MinusPod can't read that feed, so the link was not changed.")


def cover(show):
    """The podcast's own cover, as MinusPod keeps it, with its type. Nothing but a picture gets through."""
    with plain.open(urllib.request.Request(f"{config()['minuspod_url']}/api/v1/feeds/{show['feed']}/artwork",
                                           headers={"User-Agent": UA}), timeout=20) as r:
        data = r.read(MAX_COVER)
    kinds = ((b"\x89PNG\r\n", "png"), (b"\xff\xd8\xff", "jpeg"), (b"GIF8", "gif"), (b"RIFF", "webp"))
    return data, next(("image/" + kind for start, kind in kinds if data.startswith(start)), None)


def library():
    """Yoto's own pictures, which every account may use, by their ID: where each is, and words for it. Kept for a day."""
    if time.time() - LIBRARY["t"] > 86400:
        found = {}
        for x in api("GET", "/media/displayIcons/user/yoto", tries=2, timeout=20).get("displayIcons") or []:
            if re.match(r"https?://", x.get("url") or ""):  # urllib would open file: links too
                said = re.findall(r"[^\W_]+", " ".join([x.get("title") or "", *(x.get("publicTags") or [])]).lower())
                have = found.setdefault(x["mediaId"], {"url": x["url"], "words": []})  # some are listed twice
                have["words"] = list(dict.fromkeys(have["words"] + said))
        LIBRARY.update(t=time.time(), icons=found)
    return LIBRARY["icons"]


def library_find(q, most=40):
    """The IDs of those that have every word, whole or its start, and whole words first."""
    asked, hits = [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[^\W_]+", q.lower())], []
    for i, x in library().items():
        if asked and all(any(w.startswith(a) for w in x["words"]) for a in asked):
            hits.append((sum(a not in x["words"] and a + "s" not in x["words"] for a in asked), i))
    return [i for _, i in sorted(hits, key=lambda h: h[0])[:most]]


def library_near(name):
    """The IDs of those whose title starts with a word of this name."""
    said = {w for w in pictures.spoken(name) if len(w) > 2} - {"the", "with", "little", "yoto"}
    return [i for i, x in library().items() if x["words"] and x["words"][0] in said]


def library_dots(ids):
    """These pictures as a show keeps them, by ID. One that can't be had or read is left out."""
    kept, all_of = LIBRARY["dots"], library()  # an ID stands for the picture's looks, so one is fetched only once

    def get(i):
        try:
            if i not in kept:
                with plain.open(urllib.request.Request(all_of[i]["url"], headers={"User-Agent": UA}), timeout=15) as r:
                    kept[i] = pictures.own(r.read(100_000))
        except (OSError, ValueError, http.client.HTTPException) as e:
            log(f"  Yoto's picture {i[:8]} left out: {type(e).__name__}")
    ids = [i for i in dict.fromkeys(ids) if i in all_of]
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(get, ids))
    return {i: kept[i] for i in ids if i in kept}


def local(url):
    """Reach MinusPod at the address that works from here, whatever its links say."""
    home = urllib.parse.urlsplit(config()["minuspod_url"])
    return urllib.parse.urlsplit(url)._replace(scheme=home.scheme, netloc=home.netloc).geturl()


def fetch_feed(url, timeout=90):
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):  # urllib would open file: links too
        raise ValueError("not a web address")
    try:
        with plain.open(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=timeout) as r:
            data = r.read(MAX_FEED + 1)
    except http.client.HTTPException as e:  # its message can quote the link, which may hold a key
        raise ConnectionError(type(e).__name__) from None
    if len(data) > MAX_FEED:
        raise ValueError("the feed is too large")
    return ET.fromstring(data)


def episodes(show_id, feed, every=False):
    """Episodes fit for the automatic pick, or with `every` all of them, each with a note on why it isn't."""
    out = []
    for it in fetch_feed(local(feed)).iter("item"):
        enc, title = it.find("enclosure"), (it.findtext("title") or "").strip()
        if enc is None or not enc.get("url") or not title:
            continue
        length, note, can = seconds(it.findtext(ITUNES + "duration")), "", True
        if SKIP.search(title) or (it.findtext(ITUNES + "episodeType") or "full").strip().lower() == "trailer":
            note = "Trailer"
        elif length > MAX_TRACK:
            note, can = "Over 60 min, too long for Yoto", False
        elif length and length < MIN_TRACK:
            note = "Under 4 min"
        if note and not every:
            continue
        try:
            pub = email.utils.parsedate_to_datetime(it.findtext("pubDate")).timestamp()
        except (TypeError, ValueError):
            pub = 0
        # Without the version in its name, MinusPod sends the newest cut. With it, an older one, its ads perhaps still in.
        url = re.sub(r"-v\d+(?=\.mp3(\?|$))", "", local(enc.get("url")))
        out.append({"id": show_id + "|" + (it.findtext("guid") or title).strip(), "show": show_id, "title": title,
                    "same": show_id + "|" + RERUN.sub(" ", title).strip().lower(),  # an encore is the same episode
                    "url": url, "pub": pub, "length": length, "note": note, "can": can})
    return out


def choices(pl, p, pool, tried):
    """What may be picked: new releases, everything not heard yet, and everything."""
    now = time.time()
    resting = {i for i, x in p["skipped"].items()
               if x["t"] > now - (6 * 86400 if x["unsure"] else FORGIVE) and (x["unsure"] or x["n"] >= 3)}
    passed = {i for i, t in p["passed"].items() if t > now - FORGIVE}
    out = resting | passed | set(p["blocked"]) | set(p["card"]) | {q["id"] for q in p["queue"] + p["next"]} | tried
    free = [e for e in pool if e["id"] not in out]
    heard = {u["same"] for u in p["used"].values()}
    unused = [e for e in free if e["id"] not in p["used"] and e["same"] not in heard]
    return [e for e in unused if e["pub"] > now - pl["new_days"] * 86400], unused, free


def pick(pl, p, pool, tried, on_card=None):
    """An episode of the show that is least on the card: its new release, or else one from its back catalog.

    A new release only decides between equals, or a show that has one every day would take over.
    """
    new, unused, free = choices(pl, p, pool, tried)
    if not free:
        return None
    if on_card is None:
        on_card = [p["library"][i]["show"] for i in p["card"]]
    recent = on_card[0] if on_card else ""
    group = unused or free
    names, fresh = {e["show"] for e in group}, {e["show"] for e in new}
    show = min(names, key=lambda n: (on_card.count(n), n not in fresh, n == recent, random.random()))
    if show in fresh:
        return max((e for e in new if e["show"] == show), key=lambda e: e["pub"])
    group = [e for e in group if e["show"] == show]
    return random.choice(group) if unused else min(group, key=lambda e: p["used"].get(e["id"], {"t": 0})["t"])


def address(ep):
    """Where MinusPod's API has an episode: (feed, episode), or None for a link that isn't MinusPod's."""
    m = re.search(r"/episodes/([^/]+)/([^/]+?)(?:-v\d+)?\.mp3$", urllib.parse.urlsplit(ep["url"]).path)
    return m and (m[1], m[2])


def details(ep, **kw):
    a = address(ep)
    return minuspod("GET", "/feeds/%s/episodes/%s" % a, **kw) if a else {}


WORKING = ("pending", "processing")


def inspect(ep):
    """MinusPod publishes an episode even when it left a possible ad in for someone to review. Catch those."""
    d, allow = details(ep), config()["allow_unsure"]
    if d.get("status") in WORKING:  # until it is done it reports nothing held, whatever is in the file
        raise Busy()
    if d.get("processedMode") not in (None, "standard"):
        raise Skip(f"ads not removed (MinusPod mode: {d['processedMode']})")
    held = len(d.get("pendingReviewMarkers") or [])
    if held and not allow:
        raise Unsure(f"{held} possible ad{'s' * (held > 1)} left in")
    if (d.get("partialDetection") or d.get("incompleteCoverage")) and not allow:
        raise Unsure("not fully checked for ads")


def standing(d):
    """What an episode left out as unsure needs now, from its details in MinusPod:

    busy: nothing yet, MinusPod is on it. gone: the ads removed again, as MinusPod no longer has it.
    redo: the same, as the first time was incomplete. held: someone to say what is an ad. clear: nothing.
    """
    if d.get("status") in WORKING:
        return "busy"
    if d.get("status") not in ("completed", "processed"):
        return "gone"
    held = d.get("pendingReviewMarkers")
    if d.get("partialDetection") or d.get("incompleteCoverage") or held and not d.get("hasOriginalAudio"):
        return "redo"
    return "held" if held else "clear"


def words(ep, **kw):
    """Every word of an episode, before anything was cut: [(second, word)]. Empty if MinusPod has none."""
    try:
        found = minuspod("GET", "/feeds/%s/episodes/%s/original-segments" % address(ep), **kw)["segments"]
    except urllib.error.HTTPError:
        return []
    return [(w["start"], w["word"].strip()) for s in found for w in s.get("words") or [{"start": s["start"], "word": s["text"]}]]


def decide(ep, held, ads, **kw):
    """Tell MinusPod which held pieces are ads, and have it cut those. It learns from the answers."""
    path = "/episodes/%s/%s" % address(ep)
    for x, ad in zip(held, ads):
        about = {k: x[k] for k in ("start", "end", "pattern_id", "confidence", "reason", "sponsor") if x.get(k) is not None}
        minuspod("POST", path + "/corrections", {"type": "confirm" if ad else "reject", "original_ad": about}, **kw)
    if any(ads):  # only cuts, which takes seconds: nothing is transcribed or looked for again
        minuspod("POST", path + "/reprocess", {"mode": "recut"}, **kw)


def redo(ep, **kw):
    minuspod("POST", "/episodes/%s/%s/reprocess" % address(ep), {"mode": "reprocess"}, **kw)


def original(where, part, timeout=30):
    """An episode as it was before the cuts, or the part of it a player asks for. Never follows a redirect: it sends the token."""
    return strict.open(urllib.request.Request(
        "%s/api/v1/feeds/%s/episodes/%s/original.mp3" % (config()["minuspod_url"], *where),
        headers={"Authorization": "Bearer " + keys()["minuspod_token"], "User-Agent": UA, **({"Range": part} if part else {})}),
        timeout=timeout)


# MinusPod's stages: what the page calls them, and where each starts and ends as a share of the whole run.
# Measured on 2.105.8, where they barely vary. Its own percentage says 85 when the second listen starts, half way.
STAGES = [("pass1:transcribing", "listen", .01, .45), ("pass1:processing", "cut", .52, .55), ("pass1:", "find", .45, .52),
          ("pass2:transcribing", "check", .55, .97), ("pass2:", "check", .97, .99), ("recut:", "check", .97, .99),
          ("", "listen", 0, .01)]


def estimate(job, guess):
    """(step, seconds left, seconds in all) for a running MinusPod job. `guess`: how long it should take, or 0.

    The guess counts most at the start, and the real pace more and more as the work gets on.
    """
    stage, took, d = job.get("stage") or "", job.get("elapsed") or 0, job.get("stageDetail") or {}
    step, low, high = next(x[1:] for x in STAGES if stage.startswith(x[0]))
    if stage.endswith(":transcribing") and d.get("total"):
        low = high = low + (high - low) * min(d.get("processed", 0) / d["total"], 1)
    done = min(max(took / guess, low), high) if guess else low
    if not guess and done < .05:
        return step, None, None  # too early to tell
    total = guess * (1 - done) + took if guess else took / done
    return step, total * (1 - done), total


def watch(ep, w, show=NOW):
    """Tell the page how far MinusPod is. `w` is this episode's notebook. Only for show, so it may never get in the way."""
    if time.monotonic() - w.get("at", -99) < 5:
        return
    w["at"] = time.monotonic()
    out = {"step": "", "finish": None, "total": None, "behind": ""}
    try:
        ask = lambda path: minuspod("GET", path, timeout=4, tries=1)
        if "rate" not in w:
            past = [x["processingDurationSeconds"] / x["downloadedDuration"] for x in ask("/history?status=completed&limit=20")
                    .get("history", []) if x.get("processingDurationSeconds") and x.get("downloadedDuration")]
            w["rate"] = statistics.median(past) if past else 0
        s, i = ask("/status"), ep["url"].split("?")[0].rsplit("/", 1)[-1]
        jobs, mine = s.get("jobs") or [], lambda x: re.fullmatch(re.escape(x["episodeId"]) + r"(-v\d+)?\.mp3", i)
        guess = w["rate"] * ep["length"]
        if job := next(filter(mine, jobs), None):
            w["seen"] = True
            out["step"], left, out["total"] = estimate(job, guess)
            out["finish"] = left and time.time() + left
        elif w.get("seen") and not any(map(mine, s.get("queuedEpisodes") or [])):
            out.update(step="check" if show is NOW else "done", finish=time.time(), total=1)  # the next look finds the file
        elif s.get("processingPaused") or (s.get("hold") or {}).get("queuePaused"):
            out["step"] = "paused"
        elif jobs:
            out.update(step="wait", behind=str(jobs[0].get("title") or ""), total=guess or None)
    except Exception:
        pass  # the page then says how long it has been, as it does for a MinusPod without this
    show.update(out)


def nap(seconds_, ep, w):
    """Wait for MinusPod. It carries on by itself, so work done ahead of time can be left and picked up again."""
    end = time.monotonic() + (POLL or seconds_)
    while (left := end - time.monotonic()) > 0:
        watch(ep, w)
        if cancel.wait(min(left, 2)):
            raise Canceled()
        if NOW.get("ahead"):
            s = load()
            if any(on(s, pl["id"])["queue"] or on(s, pl["id"])["want"] for pl in config()["playlists"]):
                raise Later()


def download(ep, path):
    """Fetch the ad-free file, waiting while MinusPod works on it, and check that it is one.

    A redirect means MinusPod is handing over the original, ads included, so it is refused. The check comes as the
    file is opened, not after: by then a new cut may be there, and its clean record would vouch for the old file.
    """
    deadline, said, w = time.time() + config()["max_wait"] * 60, False, {}
    while True:
        pause = 60
        try:
            with strict.open(urllib.request.Request(ep["url"], headers={"User-Agent": UA}), timeout=300) as r:
                inspect(ep)
                sha, size = hashlib.sha256(), 0
                with open(path, "wb") as f:
                    while chunk := r.read(262144):
                        size += len(chunk)
                        if size > MAX_BYTES:
                            raise Skip("larger than Yoto's 100 MB limit", 3)
                        sha.update(chunk)
                        f.write(chunk)
                want = r.headers.get("Content-Length")
                if size < 10000 or want and int(want) != size:
                    raise Skip("incomplete download")
                return sha.hexdigest()
        except Busy:
            pause = 15
        except urllib.error.HTTPError as e:
            body = e.read()[:300].decode("utf-8", "replace")
            if e.code == 401:
                raise Skip("MinusPod refused the feed key")
            if "cannot start episode processing" in body:
                raise Stop("Turn on Authenticated feeds in MinusPod (Settings > Data and security > Security).")
            if 300 <= e.code < 400:
                raise Skip("ads not removed")
            if e.code == 410:
                raise Skip("MinusPod gave up on it: " + str(details(ep).get("error") or "no reason given")[:200], 3)
            if e.code not in (429, 502, 503, 504):
                raise Skip(f"MinusPod answered {e.code}")
            if (e.headers.get("Retry-After") or "").isdigit():
                pause = min(max(int(e.headers["Retry-After"]), 15), 300)
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException):
            pass  # MinusPod is restarting or busy; the deadline still applies
        if time.time() + pause > deadline:
            raise Skip("took too long")
        if not said:
            log("  waiting for MinusPod to clean it")
            said = True
        nap(pause, ep, w)


# -------------------------------------------------------------------- yoto

def put(url, path):
    for attempt in range(4):
        try:
            with open(path, "rb") as f:
                req = urllib.request.Request(url, f, method="PUT", headers={
                    "Content-Type": "audio/mpeg", "Content-Length": str(os.path.getsize(path))})
                return plain.open(req, timeout=900).close()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt == 3:
                raise Skip(f"upload to Yoto failed ({e})")
            time.sleep(POLL or 10 * (attempt + 1))


def upload(path, sha, length):
    q = urllib.parse.urlencode({"sha256": sha, "filename": sha[:16] + ".mp3"})
    try:
        up = api("GET", "/media/transcode/audio/uploadUrl?" + q)["upload"]
    except urllib.error.HTTPError as e:
        raise Skip(f"Yoto refused the upload ({e.code} {e.detail})")
    if up.get("uploadUrl"):  # missing when Yoto already has this file
        put(up["uploadUrl"], path)
    for _ in range(300):
        try:
            # loudnorm evens out volume, so one show isn't louder than the next.
            t = api("GET", f"/media/upload/{up['uploadId']}/transcoded?loudnorm=true").get("transcode") or {}
        except urllib.error.HTTPError as e:
            if e.code not in (404, 409, 425):  # not ready yet
                raise Skip(f"Yoto could not convert it ({e.code} {e.detail})")
            t = {}
        if t.get("transcodedSha256"):
            info = t.get("transcodedInfo") or {}
            return {"sha": t["transcodedSha256"], "duration": int(info.get("duration") or length),
                    "size": int(info.get("fileSize") or os.path.getsize(path)), "channels": info.get("channels"),
                    "format": info.get("format") or "opus"}
        time.sleep(POLL or 3)
    raise Skip("Yoto did not finish converting it")


def icon(s, show, tries=6):
    image = pictures.picture(show["icon"], show["color"], pictures.dark(show))
    key = hashlib.sha256(image).hexdigest()[:16]  # by its looks, so a redrawn picture is sent again
    if key not in s["icons"]:
        try:
            r = api("POST", "/media/displayIcons/user/me/upload?autoConvert=true&filename=" + slug(show["id"]),
                    raw=image, ctype="image/png", tries=tries)
            s["icons"][key] = "yoto:#" + r.get("displayIcon", r)["mediaId"]
        except (urllib.error.URLError, KeyError, ValueError) as e:
            log(f"  icon for {show['name']} not added: {e}")
            return None
    return s["icons"][key]


def chapter_key(i):
    """A player's saved place follows this key, so an episode keeps the same one all its life."""
    return hashlib.sha256(i.encode()).hexdigest()[:12]


def publish(s, pl, tries=6):
    """Make the Yoto playlist match the state. The caller holds the state and saves it."""
    p = on(s, pl["id"])
    shows = {x["id"]: x for x in pl["shows"]}
    used_shows = {p["library"][i]["show"] for i in p["card"]}
    icons = {n: icon(s, x, tries) for n, x in shows.items() if n in used_shows}
    chapters = []
    for n, i in enumerate(p["card"], 1):
        e = p["library"][i]
        if icons.get(e["show"]):
            e["icon"] = icons[e["show"]]  # remembered for a kept episode whose show is later removed
        e["name"] = shows[e["show"]]["name"] if e["show"] in shows else e.get("name", e["show"])
        label = f"{e['name']}: {e['title']}"[:200]
        key, display = chapter_key(i), {"icon16x16": e.get("icon")}
        track = {"key": key, "title": label, "overlayLabel": str(n), "trackUrl": "yoto:#" + e["sha"],
                 "type": "audio", "format": e["format"], "duration": e["duration"], "fileSize": e["size"],
                 "display": display}
        if e.get("channels") in ("stereo", "mono"):
            track["channels"] = e["channels"]
        chapters.append({"key": key, "title": label, "overlayLabel": str(n), "tracks": [track],
                         "duration": e["duration"], "fileSize": e["size"], "display": display})
    size = sum(c["fileSize"] for c in chapters)
    body = {"title": p["title"], "metadata": {"description": "Restocked automatically.", "category": "stories"},
            "content": {"chapters": chapters, "playbackType": "linear", "config": {"resumeTimeout": 2592000}}}
    if p["card_id"]:
        try:
            old = api("GET", "/content/" + p["card_id"], tries=tries)
            old = old.get("card", old)
            # Saving replaces the whole playlist, so carry over what was set in the Yoto app:
            # its name (unless renamed here), cover picture and playback options.
            if not p["rename"]:
                p["title"] = body["title"] = old.get("title") or p["title"]
            body["metadata"] = old.get("metadata") or body["metadata"]
            for k in ("config", "playbackType"):
                if (old.get("content") or {}).get(k):
                    body["content"][k] = old["content"][k]
            body["cardId"] = p["card_id"]
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            p["card_id"] = ""
            log("NEEDS YOU: the playlist was deleted from Yoto, so a new one is being made.")
    body["metadata"]["media"] = {"duration": sum(c["duration"] for c in chapters), "fileSize": size,
                                 "readableFileSize": round(size / 1048576, 1)}
    r = api("POST", "/content", body, tries=tries)
    p["rename"] = False
    if not p["card_id"]:
        p["card_id"] = r.get("card", r)["cardId"]
        msg = f'The playlist "{p["title"]}" is ready. Link it to a Make Your Own card in the Yoto app.'
        log("NEEDS YOU: " + msg)
        notify("🎧 " + msg)
    p["library"] = {i: p["library"][i] for i in p["card"]}
    p["keep"] = [i for i in p["keep"] if i in p["card"]]


# --------------------------------------------------------------------- run

def following(i):
    """The episode MinusPod is needed for after this one, with its playlist: asked for first, then "Next up"."""
    s = load()
    each = [(pl, on(s, pl["id"])) for pl in config()["playlists"]]
    return next(((pl, q) for name in ("queue", "next") for pl, p in each for q in p[name]
                 if q["id"] != i and not q.get("ready") and (name == "queue" or p["misses"] < MISSES)), (None, None))


def beside(i):
    """While episode `i` is sent to Yoto, have MinusPod start on the next one, and tell the page about it.

    Only a head start: when its turn comes it is fetched and checked like any other. So nothing here may raise.
    """
    q = None
    try:
        pl, q = following(i)
        if not q or BESIDE.get("id") == q["id"]:
            q = None  # nothing to do, or it is being followed already
            return
        BESIDE.clear()
        BESIDE.update(playlist=pl["id"], id=q["id"], show=q["show"], title=q["title"], stage="cleaning", since=time.time())
        ep, w, quiet = look_up(pl, q), {}, 0
        try:
            strict.open(urllib.request.Request(ep["url"], headers={"User-Agent": UA}), timeout=60).close()  # asking starts it
        except urllib.error.HTTPError as e:
            e.close()  # "not ready yet", as a rule
        while BESIDE.get("id") == q["id"] and NOW.get("id") != q["id"] and quiet < 3:
            p = on(load(), pl["id"])
            if all(x["id"] != q["id"] for x in p["queue"] + p["next"]):
                break  # taken back
            watch(ep, w, BESIDE)
            quiet = 0 if NOW else quiet + 1
            time.sleep(POLL or 5)
    except Exception as e:
        log(f"  no head start for the next one ({type(e).__name__})")
    finally:
        if q and BESIDE.get("id") == q["id"]:
            BESIDE.clear()


def fetch(pl, ep, ahead=False):
    """Clean, check and upload one episode. Slow, so it runs without holding any lock.

    `ahead`: only have MinusPod clean it, and check the result. MinusPod keeps the file, so when its
    turn comes this goes quickly, and it is checked again then.
    """
    cancel.clear()
    NOW.update(playlist=pl["id"], id=ep["id"], show=ep["show"], title=ep["title"], stage="cleaning", since=time.time(),
               ahead=ahead)
    log(f"{'Next up, ' if ahead else ''}{ep['show']}: {ep['title']}")
    try:
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.mp3")
            sha = download(ep, path)
            if cancel.is_set():
                raise Canceled()
            if ahead:
                return None
            NOW["stage"] = "uploading"
            threading.Thread(target=beside, args=(ep["id"],), daemon=True).start()
            info = upload(path, sha, ep["length"])
    finally:
        NOW.clear()
    if not info["duration"]:
        raise Skip("Yoto did not report how long it is")
    if info["duration"] > MAX_TRACK:
        raise Skip("over 60 min, too long for Yoto", 3)
    return info


def leaving(p, new=None):
    """Episodes in the order they come off the card: longest on it first, never the kept ones."""
    where = {i: n for n, i in enumerate(p["card"])}
    return sorted((i for i in p["card"] if i != new and i not in p["keep"]),
                  key=lambda i: (p["library"][i].get("added", 0), -where[i]))


def room(p, without=()):
    """Seconds free on the card, or free once those in `without` are off."""
    return MAX_CARD - sum(p["library"][i]["duration"] for i in p["card"] if i not in without or i in p["keep"])


def size(e):
    return e.get("length") or USUAL


def usual(p):
    return max(sum(p["library"][i]["duration"] for i in p["card"]) / len(p["card"]), 60) if p["card"] else USUAL


def slots(p, space):
    """About how many episodes fit in that many seconds. At least one while a short one still might."""
    return max(round(space / usual(p)), 1) if space >= GAP else 0


def places(pl, p):
    """Empty places on the card. None if it is nearly full by length."""
    space = room(p)
    if not pl["tracks"]:
        return max(int(space / usual(p)), 0)
    return max(pl["tracks"] - len(p["card"]), 0) if space > 45 * 60 else 0


def going(pl, p):
    """What the next scheduled refresh takes off: one for each swap that has no empty place to use.

    With no set number of episodes it is the usual number, and what they leave free is filled again.
    """
    return leaving(p)[:max(pl["swap"] - (places(pl, p) if pl["tracks"] else 0), 0)] if pl["day"] != "never" else []


def coming(pl, p):
    """How many episodes the next scheduled refresh puts on."""
    if not p["started"] or pl["day"] == "never":
        return 0
    if pl["tracks"]:
        return places(pl, p) + len(going(pl, p))
    space = room(p, going(pl, p))
    for n, q in enumerate(p["next"]):
        if size(q) > space:
            return n
        space -= size(q)
    return len(p["next"]) + slots(p, space)


def trim(pl, p, new):
    """Drop the oldest until it fits. False if only the new one could go, so it did."""
    lib = p["library"]
    while (len(p["card"]) > (pl["tracks"] or 100) or sum(lib[i]["duration"] for i in p["card"]) > MAX_CARD
           or sum(lib[i]["size"] for i in p["card"]) > MAX_CARD_BYTES):
        old = leaving(p, new)
        if not old:
            p["card"].remove(new)
            return False
        log(f"  off: {lib[old[0]]['title']}")
        p["card"].remove(old[0])
    return True


def place(pid, ep, info, auto):
    """Put a finished episode on the card. "added", "swapped", or "full" when it didn't fit."""
    with editing("state") as s:
        pl, p = playlist(pid), on(s, pid)
        asked = next((q for q in p["queue"] if q["id"] == ep["id"]), None)
        if not pl or not auto and not asked or auto and (ep["id"] in p["passed"] or ep["id"] in p["blocked"]):
            raise Canceled()  # taken back while it was being cleaned
        was = p["card"]
        names = {x["id"] for x in pl["shows"]}  # a removed show's episodes leave now, except kept ones
        p["card"] = [i for i in p["card"] if i != ep["id"] and (p["library"][i]["show"] in names or i in p["keep"])]
        before = len(p["card"])
        p["library"][ep["id"]] = {"show": ep["show"], "title": ep["title"], "added": time.time(), **info}
        out, spot = (asked or {}).get("out"), 0
        if out in p["card"] and out not in p["keep"]:  # a swap by hand: it takes the other one's place
            spot = p["card"].index(out)
            p["card"].remove(out)
            log(f"  off: {p['library'][out]['title']}")
        p["card"].insert(spot, ep["id"])
        p["queue"] = [q for q in p["queue"] if q["id"] != ep["id"]]
        if not trim(pl, p, ep["id"]):
            p["library"].pop(ep["id"])
            p["card"] = was  # nothing is sent to Yoto, so nothing may change here
            log("Everything on the card is kept, so nothing new fits.")
            return "full"
        p["used"][ep["id"]] = {"t": time.time(), "same": ep["same"]}
        p["skipped"].pop(ep["id"], None)
        p["next"], p["planned"] = [q for q in p["next"] if q["id"] != ep["id"]], 0
        if auto and p["want"]:  # 0 when it was stopped during the upload
            p["want"] = p["want"] - 1 if pl["tracks"] else slots(p, room(p, p["off"]))
        publish(s, pl)
        log("  on the card")
        return "added" if len(p["card"]) > before else "swapped"


def note_skip(pid, ep, why, strikes=0, unsure=False):
    log(f"  skipped: {why}")
    with editing("state") as s:
        p = on(s, pid)
        for k in ("queue", "next"):
            p[k] = [q for q in p[k] if q["id"] != ep["id"]]
        p["planned"] = 0
        x = p["skipped"].get(ep["id"], {"n": 0, "t": 0})
        p["skipped"][ep["id"]] = {"n": (x["n"] if x["t"] > time.time() - FORGIVE else 0) + strikes, "t": time.time(),
                                  "unsure": unsure, "show": ep["show"], "title": ep["title"], "why": why}


def bullets(head, items):
    return f"\n{head}\n" + "\n".join("• " + t[:300] for t in items) if items else ""


def gather(pl):
    """Every episode of a playlist's shows by id, and the shows whose feed could be read."""
    links, found, read_ = feeds(pl["shows"]), {}, set()
    for x in pl["shows"]:
        try:
            if x["id"] in links:
                found.update((e["id"], e) for e in episodes(x["id"], links[x["id"]], every=True))
                read_.add(x["id"])
        except (OSError, ValueError, ET.ParseError) as e:
            log(f"{x['name']}: feed not available ({type(e).__name__})")
    return found, read_


def look_up(pl, q, **kw):
    """An episode picked earlier, as its show's feed has it now."""
    show = next((x for x in pl["shows"] if x["id"] == q["show"]), None)
    if show:
        link = feeds([show], **kw).get(show["id"])
        if not link:
            raise ConnectionError("MinusPod did not give a feed link")
        for e in episodes(show["id"], link, every=True):
            if e["id"] == q["id"]:
                return e
    raise Skip(GONE, 0)


def work_queue():
    """Episodes picked by hand go before the automatic ones."""
    for pl in config()["playlists"]:
        while queue := on(load(), pl["id"])["queue"]:
            ep, pl = queue[0], playlist(pl["id"])
            if not pl:
                break
            show = next((x for x in pl["shows"] if x["id"] == ep["show"]), None)
            why, title = "", f"{show['name'] if show else ep['show']}: {ep['title']}"
            try:
                try:
                    found = look_up(pl, ep)
                except (ET.ParseError, ValueError, OSError) as e:
                    raise Skip(f"its feed could not be read ({type(e).__name__})", 0)
                if place(pl["id"], found, fetch(pl, found), auto=False) == "full":
                    why = "no room, every episode is kept"
                    note_skip(pl["id"], ep, why)
            except Canceled:
                log("  skipped by hand")
                with editing("state") as s:
                    p = on(s, pl["id"])
                    p["queue"] = [q for q in p["queue"] if q["id"] != ep["id"]]
                continue
            except Unsure as e:
                why = str(e)
                note_skip(pl["id"], ep, why, unsure=True)
            except Skip as e:
                why = str(e)
                note_skip(pl["id"], ep, why, e.strikes)
            name = on(load(), pl["id"])["title"]
            notify(f"⚠️ Not added to {name}: {title} ({why})" if why else
                   f"🎧 New on {name}: {title}\nPut the card in the player while it's on Wi-Fi so it downloads.")


def plan(pid):
    """Work out "Next up": what the next scheduled refresh puts on, so it can be seen, changed and cleaned before then.

    Episodes picked by hand stay. The others are spread over the shows.
    """
    s = load()
    pl, p, kicked = playlist(pid), on(s, pid), s["kick"]
    if not pl or p["want"] or time.time() - p["planned"] < REPLAN:
        return
    found, seen = gather(pl) if coming(pl, p) else ({}, set())
    with editing("state") as s:
        pl, p = playlist(pid), on(s, pid)
        if not pl:
            s["playlists"].pop(pid)
            return
        names, count = {x["id"] for x in pl["shows"]}, coming(pl, p)
        cutoff = time.time() - pl["new_days"] * 86400
        is_new = lambda q: found.get(q["id"], {"pub": 0})["pub"] > cutoff
        hand = [q for q in p["next"] if q.get("hand")]
        for q in p["next"]:
            if q["id"] in found:
                q["length"] = found[q["id"]]["length"]
        old = [q for q in p["next"] if not q.get("hand") and q["show"] in names and q["id"] not in p["blocked"]
               and (q["id"] in found or q["show"] not in seen)]
        pool = [e for e in found.values() if not e["note"] and e["show"] in names]
        off, rest = going(pl, p), []
        stay, space = [p["library"][i]["show"] for i in p["card"] if i not in off], room(p, off)
        left = lambda: space - sum(map(size, hand + rest))
        more = lambda: len(hand + rest) < count if pl["tracks"] else count and left() >= GAP
        fits = lambda e: pl["tracks"] or size(e) <= left()
        shows = lambda: [q["show"] for q in reversed(hand + rest)] + stay

        def another():
            p["next"] = hand + rest
            same = {found[q["id"]]["same"] for q in p["next"] if q["id"] in found}
            ep = pick(pl, p, [e for e in pool if e["same"] not in same and fits(e)], set(), shows())
            return ep and {k: ep[k] for k in ("id", "show", "title", "length")}

        for q in sorted(old, key=lambda q: not is_new(q)):
            if more() and fits(q):
                rest.append(q)
        for n in reversed(range(len(rest))):  # one gives way to a new release, or to a show that is less on the card
            q = rest.pop(n)
            ep, on_it = another(), shows()
            better = ep and (on_it.count(ep["show"]) < on_it.count(q["show"]) or is_new(ep) and not is_new(q))
            rest.insert(n, ep if better else q)
        while more() and (ep := another()):
            rest.append(ep)
        p["next"] = hand + sorted(rest, key=lambda q: not is_new(q))
        p["passed"] = {i: t for i, t in p["passed"].items() if t > time.time() - FORGIVE}
        if s["kick"] == kicked and (found or not count):  # otherwise something changed meanwhile: look again
            p["planned"] = time.time()


def prepare():
    """Have the ads cut from one "Next up" episode ahead of time. True if there may be more to do.

    A failure here costs nothing on the day: another episode is picked in its place.
    """
    for pl in config()["playlists"]:
        p = on(load(), pl["id"])
        q = next((q for q in p["next"] if not q.get("ready")), None)
        if not q or p["want"] or p["misses"] >= MISSES:
            continue
        why = None
        try:
            fetch(pl, look_up(pl, q), ahead=True)
        except Later:
            log("  set aside for something asked for now")
            return True
        except Canceled:
            log("  skipped by hand")
        except (Unsure, Skip) as e:
            why = e
        with editing("state") as s:
            if not playlist(pl["id"]):
                return True
            p = on(s, pl["id"])
            mine = next((x for x in p["next"] if x["id"] == q["id"]), None)
            if mine and why:
                p["misses"] += 1
            elif mine and not cancel.is_set():
                mine["ready"] = True
        if mine and why:  # if it was moved or taken out meanwhile, this no longer matters
            note_skip(pl["id"], q, str(why), getattr(why, "strikes", 0), isinstance(why, Unsure))
            if mine.get("hand"):
                name = next((x["name"] for x in pl["shows"] if x["id"] == q["show"]), q["show"])
                notify(f"⚠️ Taken out of Next up for {p['title']}: {name}: {q['title']} ({why})")
        return True
    return False


def refresh(pid):
    """Add the episodes this playlist still wants: those in "Next up" first, then more of its own choice.

    True when finished, False when some are still missing and it is worth trying again later.
    """
    pl, p = playlist(pid), on(load(), pid)
    found, seen = gather(pl)
    if not found:
        raise RuntimeError("no feed could be read")
    title = lambda e: f"{e.get('name', e['show'])}: {e['title']}"
    was = {i: title(p["library"][i]) for i in p["card"]}
    tried, new, skipped, ended, why, most = set(), [], [], False, "", p["want"] * (1 if pl["tracks"] else 2) + 6
    while True:
        work_queue()
        pl, p = playlist(pid), on(load(), pid)
        if not pl or not p["want"] or p["fill"] and pl["tracks"] and len(p["card"]) >= pl["tracks"]:
            ended = True  # done, or stopped by hand
            break
        if len(tried) >= most:
            break
        names = {x["id"]: x["name"] for x in pl["shows"]}
        for q in p["next"]:
            if q["id"] not in found and q["show"] in seen:
                note_skip(pid, q, GONE)
        space = room(p, p["off"])
        fit = [e for e in found.values() if e["show"] in names and (pl["tracks"] or size(e) <= space)]
        ep = next((e for q in p["next"] for e in fit if e["id"] == q["id"] and e["id"] not in tried),
                  None) or pick(pl, p, [e for e in fit if not e["note"]], tried,
                                [p["library"][i]["show"] for i in p["card"] if i not in p["off"]])
        if not ep:
            log("No more episodes to choose from." if pl["tracks"] else "Nothing more fits on the card.")
            ended = not tried or bool(new) or not pl["tracks"] and bool(p["card"])
            break
        tried.add(ep["id"])
        label = f"{names[ep['show']]}: {ep['title']}"
        try:
            how = place(pid, ep, fetch(pl, ep), auto=True)
        except Canceled:
            log("  skipped by hand")
            continue
        except Unsure as e:
            why = str(e)
            note_skip(pid, ep, why, unsure=True)
        except Skip as e:
            why = str(e)
            note_skip(pid, ep, why, e.strikes)
        else:
            if how != "full":
                new.append(label)
            if how == "full" or p["fill"] and how == "swapped":
                ended = True  # everything is kept, or the card is full by length
                break
            continue
        skipped.append(f"{label} ({why})")
    with editing("state") as s:
        p = on(s, pid)
        if ended:
            p["want"], p["fill"], p["off"] = 0, False, []
        missing = p["want"]
    if new:
        notify(f"🎧 New on {p['title']}:\n" + "\n".join("• " + t for t in new) +
               "\nPut the card in the player while it's on Wi-Fi so they download." +
               (f"\n⚠️ {missing} still missing. Trying again in 6 hours." if missing else "") +
               bullets("Off the card:", [t for i, t in was.items() if i not in p["card"]]) +
               bullets("Skipped:", skipped))
    elif why and not ended:
        raise Stop(f"No episode made it onto the card. The last reason was: {why}")
    return not missing


def last_due(pl, now):
    """Date of the latest scheduled refresh at or before `now`, so a missed one is caught up. "" if there is none."""
    if pl["day"] == "never":
        return ""
    d = now if now.hour >= pl["hour"] else now - dt.timedelta(days=1)
    if pl["day"] != "daily":
        d -= dt.timedelta(days=(d.weekday() - DAYS.index(pl["day"])) % 7)
    return d.date().isoformat()


def next_due(pl, now):
    last = last_due(pl, now)
    if not last:
        return ""
    d = dt.date.fromisoformat(last) + dt.timedelta(days=1 if pl["day"] == "daily" else 7)
    return f"{d.isoformat()}T{pl['hour']:02}:00"


def begin(pl, p, now, fill):
    """Start a refresh: fill the empty places, or swap the usual number and fill any that are empty."""
    free, off = places(pl, p), []
    if not pl["tracks"]:
        off = [] if fill else leaving(p)[:pl["swap"]]
        free = slots(p, room(p, off))
    p.update(started=True, misses=0, due=last_due(pl, now) or p["due"], fill=fill, off=off,
             want=free if fill or not pl["tracks"] else max(free, pl["swap"]))


def tick(pid, now):
    """Do whatever is due for one playlist. True if there is nothing left to do."""
    pl, p = playlist(pid), on(load(), pid)
    if not pl or not pl["shows"]:
        return True
    if p["started"] and p["due"] < last_due(pl, now):
        with editing("state") as s:
            begin(pl, on(s, pid), now, fill=False)
    return refresh(pid) if on(load(), pid)["want"] else True


def work(now):
    """One pass over everything. A problem with one playlist doesn't hold up the others."""
    trouble, done = [], True
    work_queue()
    for pl in config()["playlists"]:
        try:
            done = tick(pl["id"], now) and done
        except Exception as e:
            trouble.append(e)
    if trouble:
        raise trouble[0]
    if done:  # with time to spare, get the next refresh ready; it works without this too
        try:
            for pl in config()["playlists"]:
                plan(pl["id"])
            if prepare():
                kick()  # one at a time, so anything asked for or due meanwhile goes first
        except (OSError, ValueError, ET.ParseError) as e:
            log(f"Next up can't be prepared yet ({type(e).__name__})")
    return done


def idle(pause, seen):
    """Wait, but not if something was asked for since `seen`."""
    end = time.monotonic() + pause
    while time.monotonic() < end and load()["kick"] == seen:
        time.sleep(2)


def forever():
    log("Mixtape is running.")
    told, errors = "", 0
    while True:
        pause, seen = 900, load()["kick"]
        try:
            k = keys()
            if not (k["minuspod_token"] and k["tokens"].get("refresh_token")):
                if told != "setup":
                    log("NEEDS YOU: not connected yet. Open the web page to set it up.")
                told = "setup"
            else:
                if not work(dt.datetime.now()):
                    log("Some episodes are still missing. Trying again in 6 hours.")
                    pause = 6 * 3600
                else:
                    ping()
                if told not in ("", "setup") or errors >= 4:
                    notify("✅ Yoto Mixtape is working again.")
                told, errors = "", 0
                TROUBLE["problem"] = ""
        except Stop as e:
            log(f"NEEDS YOU: {e}")
            if told != str(e):  # once per problem, not every few hours
                notify(f"⚠️ Yoto Mixtape needs you: {e}")
            told, pause = str(e), 6 * 3600 if str(e).startswith("No episode") else 900
            TROUBLE.update(problem=str(e), you=True)
        except Exception as e:  # keep going; the next pass tries again
            log(f"error: {type(e).__name__}: {e} {getattr(e, 'detail', '')}")
            errors += 1
            pause = min(900 * errors, 6 * 3600)
            TROUBLE.update(problem=f"The last try failed ({type(e).__name__}: {e}). It will try again by itself.", you=False)
            if errors == 4:
                notify(f"⚠️ Yoto Mixtape keeps failing: {type(e).__name__}: {e}. Its log has the details.")
        TROUBLE["retry"] = time.time() + pause
        idle(pause, seen)


def serve():
    import web
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # so "docker stop" doesn't have to wait
    with lock("running", wait=False):  # two copies would use up each other's Yoto sign-in
        web.start()
        forever()


def run():
    with editing("state") as s:
        for pl in config()["playlists"]:
            if pl["shows"]:
                begin(pl, on(s, pl["id"]), dt.datetime.now(), fill=False)
        s["kick"] += 1
    print("Asked for a refresh. The running copy starts it in a few seconds; its log shows the progress.")


def check():
    s = load()
    for pl in config()["playlists"]:
        p, links = on(s, pl["id"]), feeds(pl["shows"])
        print(f"\n{p['title']}")
        for x in pl["shows"]:
            try:
                print(f"  {x['name']}: {len(episodes(x['id'], links[x['id']]))} usable episodes")
            except (OSError, KeyError, ValueError, ET.ParseError) as e:
                print(f"  {x['name']}: FAILED ({type(e).__name__}: {e})")
        for n, i in enumerate(p["card"], 1):
            e = p["library"][i]
            print(f"  {n}. {e.get('name', e['show'])}: {e['title']} ({e['duration'] // 60} min)")
        if not p["card"]:
            print("  nothing on it yet")
        for q in p["next"]:
            print(f"  next up: {q['show']}: {q['title']}{'' if q.get('ready') else ' (ads not cut yet)'}")
    api("GET", "/content/mine")
    print("\nYoto: connected")


def reset_password():
    with editing("secrets") as k:
        k["password"] = ""
    print("The password is gone. Set a new one under Settings.")


if __name__ == "__main__":
    sys.modules["mixtape"] = sys.modules["__main__"]  # web.py must share this module's memory, not load a second copy
    commands = {"serve": serve, "run": run, "check": check, "reset-password": reset_password}
    cmd = sys.argv[1] if len(sys.argv) > 1 else "serve"
    if cmd not in commands:
        sys.exit("Commands: " + ", ".join(commands))
    try:
        commands[cmd]()
    except Stop as e:
        sys.exit(f"NEEDS YOU: {e}")
    except KeyboardInterrupt:
        pass
