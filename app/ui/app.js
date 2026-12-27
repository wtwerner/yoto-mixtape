"use strict";
// Titles and names come from podcast feeds, so everything is set as text, never as HTML.

const $ = (id) => document.getElementById(id);
const ui = { state: null, seen: "", card: localStorage.card || "", query: "", results: null, open: "", episodes: null,
             filter: "", more: 40, order: null, timer: 0, link: "", edit: "", locked: false, client: "" };

function h(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "style") for (const [a, b] of Object.entries(v)) e.style.setProperty(a, b);
    else if (k === "value") e.value = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...kids.flat(9).filter((x) => x !== null && x !== undefined && x !== false));
  return e;
}

// ---------------------------------------------------------------- talking to the server

async function call(action, body) {
  const r = await fetch("/api/" + action, body === undefined ? {} :
    { method: "POST", headers: { "Content-Type": "application/json", "X-Mixtape": "1" }, body: JSON.stringify(body) })
    .catch(() => { throw new Error("Yoto Mixtape isn't answering. Is it running?"); });
  const out = await r.json().catch(() => ({ error: "Yoto Mixtape sent something this page can't read." }));
  if (r.status === 401) { ui.locked = true; draw(); throw new Error(out.error); }
  if (!r.ok) throw new Error(out.error || "That didn't work.");
  return out;
}

function toast(text, wrong) {
  $("toast").textContent = text;
  $("toast").className = wrong ? "wrong" : "";
  clearTimeout(toast.t);
  toast.t = setTimeout(() => { $("toast").textContent = ""; }, wrong ? 9000 : 4000);
}

// Run an action from a button or form: off while it runs, then a word on how it went.
async function act(el, action, body, done) {
  const button = el.tagName === "FORM" ? el.querySelector("[type=submit]") : el;
  if (button) button.disabled = true;
  try {
    const out = await call(action, body);
    await load(true);
    if (done) toast(done);
    return out;
  } catch (e) {
    toast(e.message, true);
    return null;
  } finally {
    if (button) button.disabled = false;
  }
}

async function load(force) {
  const s = await call("state");
  const wasReady = ui.state && JSON.stringify(ui.state.ready);
  ui.locked = false;
  ui.state = s;
  const steady = ({ left, done, takes, ...x }) => x;  // these change all the time, so live() puts them in place
  const seen = JSON.stringify([s.cards, steady(s.now), steady(s.beside), s.problem, s.ready, s.settings, s.now.id && s.time]);
  const typing = $("main").contains(document.activeElement) && /INPUT|SELECT/.test(document.activeElement.tagName);
  const settled = view() === "settings" ? wasReady !== JSON.stringify(s.ready) : seen !== ui.seen && !typing && !(view() === "shows" && ui.edit);
  if (force || settled) { ui.seen = seen; draw(); } else live();
}

// ---------------------------------------------------------------- wording

const DAY = { mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday" };
const plural = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
const long = (s) => s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.floor(s % 3600 / 60)} min` : `${Math.max(1, Math.round(s / 60))} min`;
const date = (t) => new Date(t * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric",
  year: Date.now() - t * 1000 > 3e10 ? "numeric" : undefined });
const clock = (hour) => new Date(2000, 0, 1, hour).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
const view = () => (location.hash.slice(1) || "card").split("/")[0];
const card = () => ui.state.cards.find((c) => c.id === ui.card) || ui.state.cards[0];
const icon = (x, props) => h("img", { src: `/icon.png?g=${encodeURIComponent(x ? x.icon : "?")}&c=${(x ? x.color : "#888888").slice(1)}${x && x.dark ? "&dark=1" : ""}`,
  alt: "", width: 32, height: 32, ...props });
const showOf = (c, id) => c.shows.find((x) => x.id === id);

function schedule(c) {
  if (c.day === "never") return "Changes only when you do it";
  return `New episodes every ${c.day === "daily" ? "day" : DAY[c.day]} at ${clock(c.hour)}`;
}

// ---------------------------------------------------------------- the card

function cardView(c) {
  const s = ui.state, ready = s.ready.minuspod && s.ready.yoto;
  const list = ui.order ? ui.order.map((i) => c.card.find((e) => e.id === i)).filter(Boolean) : c.card;
  const total = list.reduce((n, e) => n + e.duration, 0), free = c.free;
  const busy = c.want > 0;
  return [
    s.problem && h("p", { class: "note" }, s.problem, " ", h("a", { href: "#settings" }, "Settings")),
    h("section", { class: "display" },
      h("h1", {}, c.title),
      h("p", {}, list.length ? schedule(c) : "Empty"),
      list.length > 0 && h("ol", { class: "tape", "aria-hidden": "true" },
        list.map((e, n) => {
          const x = showOf(c, e.show);
          return h("li", { class: e.keep ? "kept" : "", title: `${n + 1}. ${e.name}: ${e.title}`,
            style: { "flex-grow": e.duration, background: x ? x.color : "#888888" } }, icon(x), h("span", {}, n + 1));
        }),
        total < s.max_card && h("li", { style: { "flex-grow": s.max_card - total } })),
      list.length > 0 && h("p", { class: "legend small" },
        h("span", {}, `${plural(list.length, "episode")} · ${long(total)}`),
        h("span", {}, total < s.max_card ? `${long(s.max_card - total)} free` : "Full")),
      ready && c.shows.length > 0 && h("div", { class: "actions" }, busy
        ? [h("button", { "data-k": "stop", onclick: (e) => act(e.currentTarget, "card_stop", { card: c.id }, "Stopped") }, "Stop"),
           h("span", {}, `Adding ${c.tracks ? "" : "about "}${c.want} more`)]
        : [free > 0 && h("button", { class: "main", "data-k": "fill",
             onclick: (e) => act(e.currentTarget, "card_fill", { card: c.id, how: "fill" }, "Started") },
             "Fill the card"),
           list.length > 0 && c.swap > 0 && h("button", { "data-k": "swap", onclick: (e) => confirmSwap(e, c) }, `Swap ${c.swap} now`)])),
    (!ready || !c.shows.length) && setup(c),
    working(c),
    nextUp(c),
    list.length > 0 && h("section", { class: "sheet" },
      h("h2", {}, "On the card"),
      c.linked && list.some(isNew) && h("p", { class: "soft" }, "To load new episodes, put the card in the player on Wi-Fi."),
      h("ol", { class: "rows numbered" }, list.map((e, n) => track(c, e, n, list)))),
    c.skipped.length > 0 && h("details", { class: "sheet", open: ui.skippedOpen, ontoggle: (e) => { ui.skippedOpen = e.currentTarget.open; } },
      h("summary", {}, `Skipped (${c.skipped.length})`),
      h("ul", { class: "rows" }, c.skipped.map((e) => h("li", {},
        icon(showOf(c, e.show)),
        h("div", {}, h("div", { class: "title" }, e.title), h("div", { class: "soft small" }, `${date(e.t)} · ${e.why}`)),
        h("div", { class: "actions" }, showOf(c, e.show) && ![...c.queue, ...c.next].some((q) => q.id === e.id) && (e.unsure
          ? h("button", { "data-k": "check" + e.id, onclick: (ev) => check(ev.currentTarget, c, e) }, "Check")
          : h("button", { "data-k": "retry" + e.id, onclick: (ev) => act(ev.currentTarget, "episode_add",
            { card: c.id, id: e.id, show: e.show, title: e.title }, "Trying again") }, "Try again"))))))),
    c.linked && h("details", { class: "sheet" },
      h("summary", {}, "Link a new card"),
      h("p", {}, `Only once: put a blank card in the player. In the Yoto app, open Make Your Own → ${c.title} → ⋮ → Link to a Card.`),
      h("p", {}, "Still playing old episodes? Take the card out and put it back in, on Wi-Fi.")),
  ];
}

// Someone listens to each part that may be an ad and says what it is. MinusPod cuts the ads, and the episode goes on.
async function check(button, c, e) {
  const about = { card: c.id, id: e.id, show: e.show, title: e.title };
  const found = await act(button, "episode_check", about);
  if (!found) return;
  const { what, pieces } = found, d = $("dialog"), sound = new Audio();
  sound.preload = "none";
  sound.src = `/listen?id=${encodeURIComponent(e.id)}`;
  let playing = null;
  const quiet = () => { sound.pause(); if (playing) playing.show(""); playing = null; };
  sound.addEventListener("timeupdate", () => {
    if (!playing || sound.seeking) return;
    const { start, end } = playing.x, t = sound.currentTime;
    if (t >= end + 4) quiet(); else playing.show(t < start ? "Just before" : t < end ? "This part" : "Just after");
  });
  sound.addEventListener("ended", quiet);
  const at = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
  const brief = (t) => t.length > 700 ? `${t.slice(0, 450)} … ${t.slice(-200)}` : t;
  const go = (to, done) => h("button", { type: "button", class: to === "queue" ? "main" : "", disabled: pieces.some((x) => x.ad == null), onclick: async (ev) => {
    if (await act(ev.currentTarget, "episode_decide", { ...about, to, pieces: pieces.map(({ start, end, ad }) => ({ start, end, ad })) }, done)) d.close();
  } }, to === "queue" ? "Add now" : "Add to Next up");
  const ends = [go("queue", "Added. It goes on when its ads are gone."), go("next", "Added to Next up")];
  const part = (x) => {
    const where = h("span", { class: "soft small", role: "status" }), play = h("button", { type: "button", onclick: () => {
      const mine = playing && playing.x === x;
      quiet();
      if (mine) return;
      playing = { x, show };
      show("Loading…");
      sound.currentTime = Math.max(x.start - 4, 0);
      sound.play().catch((err) => { if (err.name !== "AbortError") { quiet(); toast("This part can't be played.", true); } });
    } });
    const show = (now) => { where.textContent = now; play.textContent = now ? "■ Stop" : "▶ Listen"; };
    show("");
    const pick = [[true, "Ad"], [false, "Not an ad"]].map(([ad, label]) => h("button", { type: "button", "aria-pressed": String(x.ad === ad), onclick: () => {
      x.ad = ad;
      pick.forEach((b, n) => b.setAttribute("aria-pressed", String(ad === !n)));
      ends.forEach((b) => { b.disabled = pieces.some((y) => y.ad == null); });
    } }, label));
    return h("li", {}, h("div", { class: "actions" }, play, h("span", { class: "small" }, `${at(x.start)} · ${Math.round(x.end - x.start)} s`), where),
      h("p", { class: "words" }, x.before && `${x.before} `, x.text ? h("mark", {}, brief(x.text)) : h("mark", {}, "(no words)"), x.after && ` ${x.after}`),
      h("div", { class: "actions" }, pick));
  };
  const s = ui.state.settings;
  d.replaceChildren(h("h2", {}, e.title),
    h("p", { class: "soft" }, { held: pieces.length > 1 ? "Are these ads?" : "Is this an ad?", clear: "Nothing left to check", busy: "MinusPod is working on it",
      gone: "Its ads have to be removed again", redo: "Its ads have to be removed again" }[what]),
    pieces.length > 0 && h("ol", { class: "pieces" }, pieces.map(part)),
    h("div", { class: "stack" }, ends, h("a", { class: "button quiet", href: (s.minuspod_web || s.minuspod_url) + "/ui/", target: "_blank", rel: "noreferrer" }, "Open MinusPod"),
      h("button", { type: "button", class: "quiet", onclick: () => d.close() }, "Cancel")));
  d.addEventListener("close", () => { quiet(); sound.removeAttribute("src"); sound.load(); }, { once: true });
  d.showModal();
}

function confirmSwap(ev, c) {
  const button = ev.currentTarget;
  const going = c.card.filter((e) => e.leaving), next = c.tracks || c.day === "never" ? c.next.slice(0, c.swap) : c.next.filter((e) => !e.later);
  ask(`Swap ${c.swap} now?`, [...next.map((e) => `+ ${e.title}`), ...going.map((e) => `− ${e.title}`),
    (!next.length || next.some((e) => !e.ready)) && "Not all are ready yet, so this takes a while."],
    [["Swap", () => act(button, "card_fill", { card: c.id, how: "swap" }, "Started")]]);
}

function setup(c) {
  const { ready } = ui.state;
  const step = (done, text, label, href) => h("li", {}, h("span", { class: done ? "soft" : "title" }, (done ? "✓ " : "") + text),
    !done && h("div", { class: "actions" }, h("a", { class: "button", href }, label)));
  return h("section", { class: "sheet" }, h("h2", {}, "Set up"), h("ol", { class: "steps" },
    step(ready.minuspod, "Connect MinusPod (it removes the ads)", "Connect", "#settings/minuspod"),
    step(ready.yoto, "Sign in to Yoto", "Sign in", "#settings/yoto"),
    step(c.shows.length > 0, "Choose shows", "Choose", "#shows"),
    h("li", {}, "Fill the card")));
}

const STEP = { listen: "Finding ads", find: "Finding ads", cut: "Removing ads", check: "Double-checking" };

// How the episode being worked on is getting along.
function progress(now) {
  if (now.stage !== "cleaning") return "1–2 min";
  if (now.step === "done") return "Goes on next";
  if (now.step === "paused") return "Paused in MinusPod";
  if (now.step === "wait") return `After ${now.behind ? `“${now.behind}”` : "another episode"}` + (now.takes ? ` · takes ${long(now.takes)}` : "");
  const minutes = Math.floor((Date.now() / 1000 - now.since) / 60);
  const time = now.left == null ? (minutes < 1 ? "Starting" : `${long(minutes * 60)} so far`) : now.left < 30 ? "Almost done" : `${long(now.left)} left`;
  return STEP[now.step] ? `${STEP[now.step]} · ${time}` : time;
}

// The changing part of an episode being worked on, and how live() renews it without a redraw.
const meter = (job, key) => [h("div", { class: "small", id: key }, progress(job)),
  h("progress", { id: key + "bar", "aria-label": "Progress", value: job.done || 0, hidden: job.done == null })];

function live() {
  for (const key of ["now", "beside"]) {
    const job = ui.state[key], bar = $(key + "bar");
    if (!bar || !job.id) continue;
    $(key).textContent = progress(job);
    bar.hidden = job.done == null;
    bar.value = job.done || 0;
  }
}

function working(c) {
  const { now, beside } = ui.state;
  const rest = c.queue.filter((q) => q.id !== now.id && q.id !== beside.id);
  if (!rest.length && !now.id && !beside.id) return null;
  const place = (q) => { const e = q && c.card.find((x) => x.id === q.out); return e && `Replaces ${e.title}`; };
  const clean = [...c.queue, ...c.next].some((q) => q.id === now.id && q.ready);
  const cutting = (x) => x.step === "wait" || x.step === "paused" ? "Waiting" : x.step === "done" ? "Ready" : "Removing ads";
  const takeBack = (q) => h("button", { "data-k": "unq" + q.id,
    onclick: (e) => act(e.currentTarget, "episode_unqueue", { card: c.id, id: q.id }, "Canceled") }, "Cancel");
  const row = (x, key, button) => {
    const mine = x.playlist === c.id, q = c.queue.find((e) => e.id === x.id);
    return h("li", {}, icon(mine ? showOf(c, x.show) : null),
      h("div", {}, h("div", { class: "title" }, x.title), meter(x, key),
        h("div", { class: "soft small" }, !mine ? "For another card" : x.ahead || key === "beside" && !q && !c.want ? `For ${c.next_at ? weekday(c) : "later"}` : place(q))),
      h("div", { class: "actions" }, button(q)));
  };
  const waiting = rest.map((q) => h("li", {}, icon(showOf(c, q.show)),
    h("div", {}, h("div", { class: "title" }, q.title), h("div", { class: "soft small" },
      [q.ready ? "✓ Ready" : "Waiting", place(q)].filter(Boolean).join(" · "))),
    h("div", { class: "actions" }, takeBack(q))));
  const part = (title, ...rows) => h("section", { class: "sheet" }, h("h2", {}, title), h("ul", { class: "rows" }, rows));
  const sending = now.id && (now.stage !== "cleaning" || clean);  // then MinusPod is free for the next one
  const first = now.id && row(now, "now", () => h("button", { "data-k": "skip",
    onclick: (e) => act(e.currentTarget, "episode_skip", { id: now.id }, "Skipped") }, "Skip"));
  const second = beside.id && row(beside, "beside", (q) => q && takeBack(q));
  if (now.id && !sending) return part(cutting(now), first, waiting);
  return [first && part(now.stage !== "cleaning" ? "Sending to Yoto" : "Last check", first),
    (second || waiting.length > 0) && part(second ? cutting(beside) : "Waiting", second, waiting)];
}

function nextUp(c) {
  if (!c.next.length && !(c.started && c.shows.length)) return null;
  const { now, beside } = ui.state, planned = c.next.some((e) => !e.later), ready = c.next.filter((e) => e.ready).length;
  return h("section", { class: "sheet" },
    h("h2", {}, "Next up"),
    h("p", { class: "soft" }, planned ? day(c)
      : c.coming > 0 ? (c.want ? "Picked after this change" : "Picking episodes…")
      : c.day === "never" || !c.swap ? "Swap these in any time"
      : "Every episode is kept, so nothing can change",
      c.next.length > 0 && ` · ${ready === c.next.length ? "all ready" : `${ready} of ${c.next.length} ready`}`),
    c.next.length > 0 && h("ul", { class: "rows" }, c.next.map((e) => h("li", {}, icon(showOf(c, e.show)),
      h("div", {}, h("div", { class: "title" }, e.title),
        h("div", { class: "soft small" }, [e.name, e.length && long(e.length), e.hand && "your pick",
          e.ready ? "✓ Ready" : now.id === e.id && now.ahead || beside.id === e.id && beside.step !== "done" ? "removing ads…" : "",
          e.later && c.coming > 0 && "for later"].filter(Boolean).join(" · "))),
      h("div", { class: "actions" },
        c.card.length > 0 && h("button", { "data-k": "now" + e.id, onclick: () => swapOne(c, e.id, "") }, "Swap in"),
        h("button", { class: "quiet square", "data-k": "pass" + e.id, title: "Remove", "aria-label": `Remove ${e.title} from Next up`,
          onclick: (ev) => act(ev.currentTarget, "episode_pass", { card: c.id, id: e.id },
            e.later || c.coming < 1 ? "Removed" : "Removed. Picking another.") }, "✕"))))),
    h("div", { class: "actions" }, h("a", { class: "button", href: "#shows" }, "Add episodes")));
}

const weekday = (c) => new Date(c.next_at).toLocaleDateString(undefined, { weekday: "long" });
const day = (c) => c.next_at ? new Date(c.next_at).toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" }) : "";

// Swap one episode for another now, starting from either of them.
function swapOne(c, on, off) {
  const free = c.free, open = c.card.filter((e) => !e.keep && !c.queue.some((q) => q.out === e.id));
  const oldest = [...open].sort((a, b) => a.added - b.added)[0];
  const list = (label, items, value) => {
    const el = h("select", {}, items.map(([v, t]) => h("option", { value: v }, t)));
    el.value = value;
    return [el, h("label", {}, label, el)];
  };
  const name = (e) => [e.id, `${e.title} (${e.name})`];
  const [a, first] = list("Put on", c.next.map(name), on || c.next[0].id);
  const [b, second] = list("Take off", [...(free > 0 || !open.length ? [["", free > 0 ? "Nothing (there's room)" : "Every episode is kept"]] : []), ...open.map(name)],
    off || (free > 0 || !oldest ? "" : oldest.id));
  const d = $("dialog");
  d.replaceChildren(h("h2", {}, "Swap an episode"), h("form", { class: "stack", onsubmit: async (ev) => {
    ev.preventDefault();
    const e = c.next.find((x) => x.id === a.value);
    if (await act(ev.currentTarget, "episode_add", { card: c.id, id: e.id, show: e.show, title: e.title, out: b.value },
      e.ready ? "Swapping. 1–2 min." : "It goes on when its ads are gone.")) d.close();
  } }, first, second,
    h("button", { type: "submit", class: "main", disabled: !b.value && free < 1 }, "Swap"),
    h("button", { type: "button", class: "quiet", onclick: () => d.close() }, "Cancel")));
  d.showModal();
}

const isNew = (e) => Date.now() / 1000 - e.added < 86400;

function track(c, e, n, list) {
  const move = (by) => () => {
    const ids = list.map((x) => x.id);
    ids.splice(n + by, 0, ...ids.splice(n, 1));
    ui.order = ids;
    clearTimeout(ui.timer);
    ui.timer = setTimeout(() => saveOrder(c.id), 1200);  // several moves in a row become one update
    draw();
  };
  const next = c.day === "daily" ? "next" : c.day === "never" ? "" : DAY[c.day];
  return h("li", {}, h("span", { class: "num" }, n + 1), icon(showOf(c, e.show)),
    h("div", {}, h("div", { class: "title" }, e.title),
      h("div", { class: "soft small" }, `${e.name} · ${long(e.duration)} `, isNew(e) && !list.every(isNew) && [h("span", { class: "tag new" }, "New"), " "], e.leaving && c.next_at &&
        h("span", { class: "tag" }, `Leaves ${next}`))),
    h("div", { class: "actions" },
      h("button", { "data-k": "keep" + e.id, "aria-pressed": String(e.keep), title: "Kept episodes stay on the card",
        onclick: (ev) => act(ev.currentTarget, "episode_keep", { card: c.id, id: e.id, on: !e.keep }) }, e.keep ? "★ Kept" : "☆ Keep"),
      c.next.length > 0 && !e.keep && h("button", { class: "quiet", "data-k": "swap" + e.id, onclick: () => swapOne(c, "", e.id) }, "Swap"),
      h("button", { class: "quiet square", "data-k": "up" + e.id, disabled: n === 0, "aria-label": `Move ${e.title} up`, onclick: move(-1) }, "↑"),
      h("button", { class: "quiet square", "data-k": "down" + e.id, disabled: n === list.length - 1, "aria-label": `Move ${e.title} down`, onclick: move(1) }, "↓"),
      h("button", { class: "quiet square", "data-k": "off" + e.id, title: "Remove", "aria-label": `Remove ${e.title}`, onclick: (ev) => remove(ev.currentTarget, c, e) }, "✕")));
}

async function saveOrder(id) {
  const ids = ui.order;
  try {
    await call("card_order", { card: id, ids });
    toast("Order saved");
  } catch (e) {
    toast(e.message, true);
  }
  if (ui.order === ids) ui.order = null;  // unless it was moved again meanwhile
  await load(true).catch(() => {});
}

function remove(button, c, e) {
  const go = (block) => () => act(button, "episode_remove", { card: c.id, id: e.id, block }, "Removed");
  ask(`Remove ${e.title}?`, [],
    [["Remove", go(false)], ["Remove and block", go(true)]]);
}

function ask(title, text, choices) {
  const d = $("dialog");
  d.replaceChildren(h("h2", {}, title), ...text.filter(Boolean).map((t) => h("p", {}, t)), h("div", { class: "stack" },
    choices.map(([label, go], n) => h("button", { class: n ? "" : "main", onclick: () => { d.close(); go(); } }, label)),
    h("button", { class: "quiet", onclick: () => d.close() }, "Cancel")));
  d.showModal();
}

// ---------------------------------------------------------------- shows

function showsView(c) {
  if (!ui.state.ready.minuspod) {
    return h("section", { class: "sheet" }, h("h2", {}, "Connect MinusPod first"),
      h("p", {}, "It removes the ads."),
      h("div", { class: "actions" }, h("a", { class: "button main", href: "#settings/minuspod" }, "Connect MinusPod")));
  }
  return [
    h("section", { class: "sheet" },
      h("h2", {}, "Add a show"),
      h("form", { class: "find", onsubmit: search },
        h("label", {}, "Podcast name or RSS link", h("input", { type: "search", required: true, value: ui.query, "data-k": "query",
          autocomplete: "off", oninput: (e) => { ui.query = e.target.value; } })),
        h("button", { type: "submit", class: "main" }, "Search")),
      ui.results && !ui.results.length && h("p", {}, "Nothing found. Try fewer words, or an RSS link."),
      ui.results && ui.results.length > 0 && h("ul", { class: "rows" }, ui.results.map((r) => result(c, r)))),
    h("section", { class: "sheet" },
      h("h2", {}, "Your shows"),
      c.shows.length ? h("ul", { class: "rows" }, c.shows.map((x) => show(c, x)))
        : h("p", { class: "soft" }, "None yet")),
  ];
}

async function search(ev) {
  ev.preventDefault();
  const button = ev.currentTarget.querySelector("[type=submit]");
  button.disabled = true;
  try { ui.results = (await call("show_search", { q: ui.query })).results; } catch (e) { toast(e.message, true); }
  button.disabled = false;
  draw();
}

function result(c, r) {
  const about = [r.by, r.count && plural(r.count, "episode"), r.minutes && `about ${r.minutes} min`].filter(Boolean).join(" · ");
  return h("li", {},
    /^https:/.test(r.art || "") ? h("img", { class: "art", src: r.art, alt: "", width: 32, height: 32, loading: "lazy" }) : icon({ icon: "mic", color: "#565d82" }),
    h("div", {}, h("div", { class: "title" }, r.name), h("div", { class: "soft small" }, about, " ", r.explicit && h("span", { class: "tag" }, "Explicit"))),
    h("div", { class: "actions" }, h("button", { "data-k": "add" + r.rss, onclick: async (e) => {
      const out = await act(e.currentTarget, "show_add", { card: c.id, rss: r.rss, name: r.name }, "Show added");
      if (out) { ui.results = null; ui.query = ""; draw(); }
    } }, "Add show")));
}

function show(c, x) {
  const on = c.card.filter((e) => e.show === x.id).length, open = ui.open === x.id, edit = ui.edit === x.id;
  return h("li", {}, icon(x),
    h("div", {}, h("div", { class: "title" }, x.name), h("div", { class: "soft small" }, on ? `${on} on the card` : "Not on the card yet")),
    h("div", { class: "actions" }, h("button", { "data-k": "open" + x.id, "aria-expanded": String(open), onclick: () => toggle(c, x) }, open ? "Close" : "Episodes"),
      h("button", { "data-k": "edit" + x.id, "aria-expanded": String(edit), "aria-label": `${edit ? "Close" : "Edit"} ${x.name}`,
        onclick: () => { Object.assign(ui, { edit: edit ? "" : x.id, open: "" }); draw(); } }, edit ? "Close" : "Edit")),
    open && h("div", { class: "wide open" }, episodesOf(c, x)),
    edit && h("div", { class: "wide open" }, editor(c, x)));
}

async function toggle(c, x) {
  ui.open = ui.open === x.id ? "" : x.id;
  Object.assign(ui, { episodes: null, filter: "", more: 40, edit: "" });
  draw();
  if (ui.open) await fetchEpisodes(c, x);
}

async function fetchEpisodes(c, x) {
  try {
    const { episodes } = await call("episode_list", { card: c.id, show: x.id });
    if (ui.open === x.id) { ui.episodes = episodes; draw(); }
  } catch (e) {
    toast(e.message, true);
    if (ui.open === x.id) { ui.open = ""; draw(); }
  }
}

function episodesOf(c, x) {
  if (!ui.episodes) return h("p", {}, "Loading episodes…");
  const words = ui.filter.toLowerCase();
  const found = ui.episodes.filter((e) => e.title.toLowerCase().includes(words));
  const go = (e, action, body, done) => async (ev) => {
    if (await act(ev.currentTarget, action, { card: c.id, id: e.id, title: e.title, show: x.id, ...body }, done)) await fetchEpisodes(c, x);
  };
  const row = (e) => {
    const now = { card: "On the card", queue: "Waiting", next: "Next up", blocked: "Blocked", played: `Was on the card ${date(e.used)}` }[e.where];
    return h("li", { class: "plain" },
      h("div", {}, h("div", { class: "title" }, e.title),
        h("div", { class: "soft small" }, [e.pub && date(e.pub), e.length && long(e.length), now, e.note].filter(Boolean).join(" · "))),
      h("div", { class: "actions" },
        e.can && (e.where === "" || e.where === "played") && [
          h("button", { "data-k": "nx" + e.id, onclick: go(e, "episode_next", {}, "Added to Next up") }, "Add to Next up"),
          h("button", { "data-k": "ep" + e.id, onclick: go(e, "episode_add", {}, "Added. It goes on when its ads are gone.") }, "Add now"),
          h("button", { class: "quiet", "data-k": "no" + e.id, onclick: go(e, "episode_block", { on: true }, "Blocked") }, "Block")],
        e.where === "blocked" && h("button", { "data-k": "ok" + e.id, onclick: go(e, "episode_block", { on: false }, "Unblocked") }, "Unblock"),
        e.where === "next" && h("button", { "data-k": "pa" + e.id, onclick: go(e, "episode_pass", {}, "Removed") }, "Remove"),
        e.where === "queue" && h("button", { "data-k": "tb" + e.id, onclick: go(e, "episode_unqueue", {}, "Canceled") }, "Cancel")));
  };
  return h("div", {},
    h("label", {}, `Search ${plural(ui.episodes.length, "episode")}`, h("input", { type: "search", "data-k": "filter", value: ui.filter,
      oninput: (e) => { ui.filter = e.target.value; ui.more = 40; draw(); } })),
    found.length ? h("ul", { class: "rows" }, found.slice(0, ui.more).map(row)) : h("p", {}, "Nothing found"),
    found.length > ui.more && h("button", { "data-k": "more", onclick: () => { ui.more += 100; draw(); } }, "Show more"));
}

// An image as the player will show it: its middle square, 16 by 16. Halved step by step, so no part is skipped.
function shrink(image) {
  let size = Math.min(image.width, image.height), left = (image.width - size) / 2, top = (image.height - size) / 2, from = image, g;
  do {
    const to = Math.max(16, Math.ceil(size / 2)), canvas = h("canvas", { width: to, height: to });
    g = canvas.getContext("2d");
    g.imageSmoothingQuality = "high";
    g.drawImage(from, left, top, size, size, 0, 0, to, to);
    [from, size, left, top] = [canvas, to, 0, 0];
  } while (size > 16);
  return "own:" + btoa(String.fromCharCode(...g.getImageData(0, 0, 16, 16).data)).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
}

function editor(c, x) {
  const isOwn = (v) => v.startsWith("own:"), mine = isOwn(x.icon), names = ui.state.pictures;
  let { color, dark } = x, last = mine;
  // Plain pictures to choose from are on the color and all others on black, unless the background was chosen.
  const drawn = (name) => `url("${icon({ icon: name, color, dark: isOwn(name) === last ? dark : isOwn(name) }).src}")`;
  const choice = (v, label, checked) => h("input", { type: "radio", name: "icon", value: v, checked, "aria-label": label, title: label,
    style: { "background-image": drawn(v) } });
  const own = choice(mine ? x.icon : "", "Chosen", mine), ownLabel = h("label", { hidden: !mine }, own);
  const preview = icon(x, { class: "icon", width: 64, height: 64 });
  const redraw = (f) => {
    const kind = isOwn(f.icon.value);
    if (kind !== last) f.ground.value = kind ? "black" : "color";  // another kind of picture starts with what suits it
    [color, dark, last] = [f.color.value, f.ground.value === "black", kind];
    f.style.setProperty("--ground", color);
    preview.src = icon({ icon: f.icon.value, color, dark }).src;
    for (const r of f.icon) if (r.value) r.style.setProperty("background-image", drawn(r.value));
  };
  const keep = (v) => { own.value = v; own.checked = true; ownLabel.hidden = false; };
  const use = async (button, get) => {
    button.disabled = true;
    try {
      keep(shrink(await createImageBitmap(await get())));
      redraw(button.form);
    } catch { toast("That image can't be used", true); }
    button.disabled = false;
  };
  const found = h("div", { class: "swatches", role: "group", "aria-label": "Yoto's pictures", hidden: true });
  const nothing = h("p", { hidden: true }, "Nothing found. Try another word.");
  const plain = h("details", { open: names.includes(x.icon) }, h("summary", {}, "Plain pictures"),
    h("div", { class: "swatches" }, (names.includes(x.icon) || mine ? names : [x.icon, ...names]).map((v) => h("label", {}, choice(v, v, v === x.icon)))));
  const wanted = h("input", { type: "search", maxlength: 100, autocomplete: "off", "data-k": "picture", placeholder: "Dragon, train, pizza…",
    onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); find(); } } });  // not "Save show"
  const look = h("button", { type: "button", onclick: () => find() }, "Search");
  async function find(first) {
    look.disabled = true;
    try {
      const { results } = await call("picture_search", { q: wanted.value, name: x.name }), chosen = found.querySelector(":checked");
      if (chosen) { keep(chosen.value); redraw(look.form); }
      found.replaceChildren(...results.map((r) => h("label", {}, choice(r.icon, r.words, false))));
      found.hidden = !results.length;
      nothing.hidden = first || !!results.length;
    } catch (err) {
      if (first) plain.open = true;
      else toast(err.message, true);
    }
    look.disabled = false;
  }
  find(true);
  const file = h("input", { type: "file", accept: "image/png,image/jpeg,image/webp,image/gif", hidden: true,
    onchange: () => file.files[0] && use(file, () => file.files[0]) });
  const colors = ui.state.colors.includes(x.color) ? ui.state.colors : [x.color, ...ui.state.colors];

  async function save(f, rss) {
    if (await act(f, "show_save", { card: c.id, show: x.id, name: f.name.value, icon: f.icon.value, color: f.color.value,
      dark: f.ground.value === "black", rss }, "Show saved")) {
      ui.edit = "";
      draw();
    }
  }
  async function submit(e) {
    e.preventDefault();
    const f = e.currentTarget, button = f.querySelector("[type=submit]"), typed = f.rss.value.trim();
    if (!typed) return save(f, "");
    const rss = /^https?:\/\//i.test(typed) ? typed : "https://" + typed;
    button.disabled = true;
    try {
      const [r] = (await call("show_search", { q: rss })).results;
      ask("Use this feed?", [`${r.name} · ${plural(r.count, "episode")}`], [["Change link", () => save(f, rss)]]);
    } catch (err) { toast(err.message, true); }
    button.disabled = false;
  }

  return h("form", { oninput: (e) => { if (["icon", "color", "ground"].includes(e.target.name)) redraw(e.currentTarget); }, onsubmit: submit, style: { "--ground": x.color } },
    h("div", { class: "pair" },
      h("label", {}, "Name", h("input", { name: "name", value: x.name, required: true, maxlength: 100, "data-k": "name" })),
      h("label", {}, "New RSS link", h("input", { name: "rss", inputmode: "url", autocomplete: "off", maxlength: 2000, placeholder: `Now from ${x.site}` }))),
    h("div", { class: "actions swatches", role: "group", "aria-label": "Picture" }, preview, ownLabel,
      h("button", { type: "button", onclick: (e) => use(e.currentTarget, async () => {
        const r = await fetch("/cover?show=" + encodeURIComponent(x.id));
        if (!r.ok) throw new Error("no cover");
        return r.blob();
      }) }, "Use the cover"),
      h("button", { type: "button", onclick: () => file.click() }, "Choose an image"), file),
    h("div", { class: "find" }, h("label", {}, "Picture", wanted), look), nothing, found, plain,
    h("fieldset", { class: "swatches" }, h("legend", {}, "Color"), colors.map((v) =>
      h("label", {}, h("input", { type: "radio", name: "color", value: v, checked: v === x.color, "aria-label": v, style: { "--c": v } })))),
    h("fieldset", { class: "swatches" }, h("legend", {}, "Background"), [["black", "Black", "#000000"], ["color", "Its color", "var(--ground)"]].map(([v, label, c]) =>
      h("label", {}, h("input", { type: "radio", name: "ground", value: v, checked: (v === "black") === x.dark, "aria-label": label, title: label, style: { "--c": c } })))),
    h("div", { class: "actions" }, h("button", { type: "submit", class: "main" }, "Save show"),
      h("button", { type: "button", onclick: (e) => {
        const b = e.currentTarget;
        ask(`Remove ${x.name}?`, ["Its episodes come off at the next change, except kept ones."],
          [["Remove show", () => act(b, "show_remove", { card: c.id, show: x.id }, "Show removed")]]);
      } }, "Remove show")));
}

// ---------------------------------------------------------------- settings

function settingsView(c) {
  const { settings: s, ready, time, log } = ui.state;
  const submit = (action, body, done) => (ev) => { ev.preventDefault(); const f = ev.currentTarget; act(f, action, body(f), done); };
  const field = (label, name, props, hint) => h("label", {}, label, h("input", { name, autocomplete: "off", ...props }), hint && h("small", {}, hint));
  const pickOne = (label, name, value, options, hint) => {
    const el = h("select", { name }, options.map(([v, t]) => h("option", { value: v }, t)));
    if (!options.some(([v]) => String(v) === String(value))) el.append(h("option", { value }, String(value)));
    el.value = value;
    return h("label", {}, label, el, hint && h("small", {}, hint));
  };
  const count = (from, to) => Array.from({ length: to - from + 1 }, (_, i) => [from + i, from + i]);
  return [
    h("form", { class: "sheet", onsubmit: submit("card_save", (f) => ({ card: c.id, title: f.title.value, tracks: +f.tracks.value,
      swap: +f.swap.value, day: f.day.value, hour: +f.hour.value, new_days: +f.new_days.value }), "Card saved") },
      h("h2", {}, "This card"),
      field("Name", "title", { value: c.title, required: true, maxlength: 100 }, ""),
      h("div", { class: "pair" },
        pickOne("Episodes on the card", "tracks", c.tracks, [[0, "As many as fit"], ...count(1, 20)], "Up to 5 hours"),
        pickOne("Swap each time", "swap", c.swap, count(0, 20), "Oldest come off first")),
      h("div", { class: "pair" },
        pickOne("Swap on", "day", c.day, [["daily", "Every day"], ...Object.entries(DAY).map(([k, v]) => [k, "Every " + v]), ["never", "Only by hand"]]),
        pickOne("At", "hour", c.hour, Array.from({ length: 24 }, (_, i) => [i, clock(i)]), `Now ${new Date(time).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}`),
        pickOne("Prefer new releases", "new_days", c.new_days, [[0, "Off"], [7, "Up to 1 week old"], [14, "Up to 2 weeks old"], [21, "Up to 3 weeks old"], [30, "Up to 30 days old"], [60, "Up to 60 days old"]], "Shows still take turns")),
      h("div", { class: "actions" }, h("button", { type: "submit", class: "main" }, "Save card"))),

    h("form", { class: "sheet", id: "minuspod", onsubmit: submit("minuspod_connect", (f) => ({ url: f.url.value, web: f.web.value, token: f.token.value }), "MinusPod is connected") },
      h("h2", {}, "MinusPod"),
      h("p", { class: "soft" }, ready.minuspod ? "✓ Connected" : "It removes the ads. In MinusPod, create an API token: Settings → Data and security → Security."),
      h("div", { class: "pair" },
        field("Address", "url", { value: s.minuspod_url, required: true, inputmode: "url" }, ""),
        field("Link for your browser", "web", { value: s.minuspod_web, inputmode: "url" }, "Only if different")),
      field("API token", "token", { type: "password", autocomplete: "new-password", placeholder: ready.minuspod ? "Saved" : "" }),
      h("div", { class: "actions" }, h("button", { type: "submit", class: "main" }, ready.minuspod ? "Save and test" : "Connect"))),

    h("section", { class: "sheet", id: "yoto" },
      h("h2", {}, "Yoto"),
      h("p", { class: "soft" }, ready.yoto ? "✓ Signed in" : ["Register a free app at ",
        h("a", { href: "https://dashboard.yoto.dev", target: "_blank", rel: "noreferrer" }, "dashboard.yoto.dev"), " as a public client, with the callback ",
        h("code", {}, s.redirect), " and the scopes ", h("code", {}, "user:content:view, user:content:manage, user:icons:manage, offline_access"), "."]),
      !ui.link && h("form", { onsubmit: async (ev) => {
        ev.preventDefault();
        ui.client = ev.currentTarget.client.value;
        const out = await act(ev.currentTarget, "yoto_start", { client_id: ui.client });
        if (out) { ui.link = out.url; draw(); }
      } },
        field("Client ID", "client", { value: ui.client || s.client_id, required: true }),
        h("div", { class: "actions" }, h("button", { type: "submit", class: ready.yoto ? "" : "main" }, ready.yoto ? "Sign in again" : "Sign in to Yoto"))),
      ui.link && h("ol", { class: "steps" },
        h("li", {}, h("a", { href: ui.link, target: "_blank", rel: "noreferrer" }, "Open the Yoto sign-in"), " and sign in."),
        h("li", {}, "Back in Mixtape? You're done. If the page won't load, that's normal: copy its address."),
        h("li", {}, h("form", { onsubmit: async (ev) => {
          ev.preventDefault();
          const f = ev.currentTarget;
          if (await act(f, "yoto_finish", { address: f.address.value }, "Signed in to Yoto")) { ui.link = ""; draw(); }
        } }, field("Paste the address here", "address", { required: true }),
          h("div", { class: "actions" }, h("button", { type: "submit", class: "main" }, "Finish"),
            h("button", { type: "button", onclick: () => { ui.link = ""; draw(); } }, "Cancel")))))),

    h("form", { class: "sheet", onsubmit: submit("ads_save", (f) => ({ allow_unsure: f.unsure.checked, max_wait: +f.wait.value }), "Saved") },
      h("h2", {}, "Ads"),
      h("label", { class: "check" }, h("input", { type: "checkbox", name: "unsure", checked: s.allow_unsure }),
        h("span", {}, "Allow episodes that might still have an ad")),
      pickOne("Skip an episode if it takes over", "wait", s.max_wait, [[60, "1 hour"], [120, "2 hours"], [240, "4 hours"], [480, "8 hours"]]),
      h("div", { class: "actions" }, h("button", { type: "submit", class: "main" }, "Save"))),

    h("section", { class: "sheet" },
      h("h2", {}, "Alerts"),
      alert("discord", "Discord webhook link", s.discord, "Tells you about changes and problems"),
      s.discord && h("div", { class: "actions" }, h("button", { onclick: (e) => act(e.currentTarget, "alerts_test", {}, "Test sent") }, "Send a test")),
      alert("healthcheck", "Monitoring link", s.healthcheck, "For healthchecks.io or similar")),

    h("form", { class: "sheet", onsubmit: submit("password_save", (f) => ({ password: f.old ? f.old.value : "", new: f.new.value }), "Password saved") },
      h("h2", {}, "Password"),
      h("p", { class: "soft" }, s.password ? "✓ On. To turn it off, leave the new one empty." : "Off. Anyone on your network can change the card."),
      h("div", { class: "pair" },
        s.password && field("Current password", "old", { type: "password", autocomplete: "current-password", required: true }),
        field("New password", "new", { type: "password", autocomplete: "new-password", minlength: 8, required: !s.password })),
      h("div", { class: "actions" }, h("button", { type: "submit", class: "main" }, s.password ? "Change password" : "Set password"))),

    h("section", { class: "sheet" },
      h("h2", {}, "Other cards"),
      h("p", { class: "soft" }, "Each card has its own shows and schedule."),
      h("form", { class: "find", onsubmit: async (ev) => {
        ev.preventDefault();
        const out = await act(ev.currentTarget, "card_add", { title: ev.currentTarget.title.value }, "Card added");
        if (out) choose(out.id, "#card");
      } }, field("New card name", "title", { required: true, maxlength: 100 }), h("button", { type: "submit" }, "Add card")),
      ui.state.cards.length > 1 && h("div", { class: "actions" }, h("button", { onclick: (e) => {
        const b = e.currentTarget;
        ask(`Delete ${c.title} from Mixtape?`, ["Its shows and history are deleted here. The card keeps playing what's on it."],
          [["Delete", async () => { if (await act(b, "card_delete", { card: c.id }, "Card removed")) choose("", "#card"); }]]);
      } }, `Delete ${c.title}`))),

    h("details", { class: "sheet" }, h("summary", {}, "Log"), h("pre", { tabindex: 0 }, log.join("\n") || "Nothing yet.")),
  ];
}

function alert(name, label, on, hint) {
  const send = (el, value, done) => act(el, "alerts_save", { [name]: value }, done);
  return h("form", { class: "find", onsubmit: (ev) => { ev.preventDefault(); send(ev.currentTarget, ev.currentTarget.link.value, "Saved"); } },
    h("label", {}, label, h("input", { name: "link", type: "password", autocomplete: "off", required: true, placeholder: on ? "Saved" : "" })),
    h("div", { class: "actions" }, h("button", { type: "submit" }, "Save"),
      on && h("button", { type: "button", class: "quiet", onclick: (e) => send(e.currentTarget, "", "Turned off") }, "Turn off")),
    h("small", { class: "soft" }, hint));
}

// ---------------------------------------------------------------- the page

function loginView() {
  return h("form", { class: "sheet", onsubmit: async (ev) => {
    ev.preventDefault();
    const f = ev.currentTarget, b = f.querySelector("button");
    b.disabled = true;
    try { await call("login", { password: f.password.value }); await load(true); } catch (e) { toast(e.message, true); }
    b.disabled = false;
  } }, h("h1", {}, "Yoto Mixtape"),
    h("label", {}, "Password", h("input", { type: "password", name: "password", autocomplete: "current-password", required: true })),
    h("div", { class: "actions" }, h("button", { type: "submit", class: "main" }, "Open")));
}

function choose(id, hash) {
  ui.card = localStorage.card = id;
  Object.assign(ui, { open: "", edit: "", episodes: null, results: null, order: null });
  if (hash && location.hash !== hash) location.hash = hash; else draw();
}

function draw() {
  const active = document.activeElement, key = active && active.dataset.k, at = active && active.selectionStart;
  const y = scrollY;
  if (ui.locked) {
    $("top").replaceChildren();
    if (!$("main").querySelector("[name=password]") || ui.state) { ui.state = null; $("main").replaceChildren(loginView()); }
    return;
  }
  if (!ui.state) return;
  const c = card(), v = view(), views = { card: cardView, shows: showsView, settings: settingsView };
  $("top").replaceChildren(
    h("nav", { "aria-label": "Pages" }, [["card", "Card"], ["shows", "Shows"], ["settings", "Settings"]].map(([k, t]) =>
      h("a", { href: "#" + k, "aria-current": k === v ? "page" : null, "data-k": "nav" + k }, t))),
    ui.state.cards.length > 1 ? (() => {
      const el = h("select", { "aria-label": "Card", "data-k": "which", onchange: (e) => choose(e.target.value) },
        ui.state.cards.map((x) => h("option", { value: x.id }, x.title)));
      el.value = c.id;
      return el;
    })() : "");
  $("main").replaceChildren(...[(views[v] || cardView)(c)].flat(9).filter(Boolean));
  document.title = `${c.title} - Yoto Mixtape`;
  if (key) {
    const again = [...document.querySelectorAll("[data-k]")].find((e) => e.dataset.k === key);
    if (again) { again.focus({ preventScroll: true }); if (at != null && again.setSelectionRange) again.setSelectionRange(at, at); }
  }
  scrollTo(0, y);
}

addEventListener("hashchange", () => {
  draw();
  const part = $(location.hash.split("/")[1] || "");
  if (part) part.scrollIntoView(); else scrollTo(0, 0);
});

async function poll() {
  clearTimeout(poll.t);
  if (!ui.locked && !(document.hidden && ui.state)) await load().catch((e) => { if (!ui.locked) toast(e.message, true); });
  clearTimeout(poll.t);
  poll.t = setTimeout(poll, 4000);
}
addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
poll();
