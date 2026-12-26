"use strict";
// Titles and names come from podcast feeds, so everything is set as text, never as HTML.

const $ = (id) => document.getElementById(id);
const ui = { state: null, seen: "", card: localStorage.card || "", query: "", results: null, open: "", episodes: null,
             filter: "", more: 40, order: null, timer: 0, link: "", locked: false, client: "" };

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
  const settled = view() === "settings" ? wasReady !== JSON.stringify(s.ready) : seen !== ui.seen && !typing && !(view() === "shows" && ui.lookOpen);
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
const icon = (x, props) => h("img", { src: `/icon.png?g=${encodeURIComponent(x ? x.icon : "?")}&c=${(x ? x.color : "#888888").slice(1)}`,
  alt: "", width: 32, height: 32, ...props });
const showOf = (c, id) => c.shows.find((x) => x.id === id);

function schedule(c) {
  if (c.day === "never") return "It only changes when you change it.";
  const when = c.day === "daily" ? "every day" : "every " + DAY[c.day];
  return `${plural(c.swap, "episode")} ${c.swap === 1 ? "changes" : "change"} ${when} after ${clock(c.hour)}.`;
}

// ---------------------------------------------------------------- the card

function cardView(c) {
  const s = ui.state, ready = s.ready.minuspod && s.ready.yoto;
  const list = ui.order ? ui.order.map((i) => c.card.find((e) => e.id === i)).filter(Boolean) : c.card;
  const total = list.reduce((n, e) => n + e.duration, 0), free = c.free;
  const busy = c.want > 0;
  return [
    s.problem && h("p", { class: "note" }, s.problem, " ", h("a", { href: "#settings" }, "Open settings")),
    h("section", { class: "display" },
      h("h1", {}, c.title),
      h("p", {}, list.length ? schedule(c) : "Nothing on it yet."),
      list.length > 0 && h("ol", { class: "tape", "aria-hidden": "true" },
        list.map((e, n) => {
          const x = showOf(c, e.show);
          return h("li", { class: e.keep ? "kept" : "", title: `${n + 1}. ${e.name}: ${e.title}`,
            style: { "flex-grow": e.duration, background: x ? x.color : "#888888" } }, icon(x), h("span", {}, n + 1));
        }),
        total < s.max_card && h("li", { style: { "flex-grow": s.max_card - total } })),
      list.length > 0 && h("p", { class: "legend small" },
        h("span", {}, `${plural(list.length, "episode")}, ${long(total)}`),
        h("span", {}, total < s.max_card ? `Room for ${long(s.max_card - total)} more` : "Full")),
      ready && c.shows.length > 0 && h("div", { class: "actions" }, busy
        ? [h("button", { "data-k": "stop", onclick: (e) => act(e.currentTarget, "card_stop", { card: c.id }, "Stopped") }, "Stop adding"),
           h("span", {}, `${c.tracks ? "" : "About "}${plural(c.want, "more episode")} to come`)]
        : [free > 0 && h("button", { class: "main", "data-k": "fill",
             onclick: (e) => act(e.currentTarget, "card_fill", { card: c.id, how: "fill" }, "Started") },
             !list.length ? "Fill the card" : c.tracks ? `Fill ${plural(free, "empty place")}` : "Fill the empty space"),
           list.length > 0 && c.swap > 0 && h("button", { "data-k": "swap", onclick: (e) => confirmSwap(e, c) }, `Swap ${c.swap} now`)])),
    (!ready || !c.shows.length) && setup(c),
    working(c),
    nextUp(c),
    list.length > 0 && h("section", { class: "sheet" },
      h("h2", {}, "On the card"),
      h("p", { class: "soft" }, "Episodes play in this order.",
        c.linked && list.some(isNew) && " To get the new ones, put the card in the player while it's on Wi-Fi."),
      h("ol", { class: "rows numbered" }, list.map((e, n) => track(c, e, n, list)))),
    c.skipped.length > 0 && h("details", { class: "sheet", open: ui.skippedOpen, ontoggle: (e) => { ui.skippedOpen = e.currentTarget.open; } },
      h("summary", {}, `Left out lately (${c.skipped.length})`),
      h("p", { class: "soft" }, "If a possible ad was left in, open ",
        h("a", { href: (s.settings.minuspod_web || s.settings.minuspod_url) + "/ui/", target: "_blank", rel: "noreferrer" }, "MinusPod"),
        " and review the episode there. Then try it again here."),
      h("ul", { class: "rows" }, c.skipped.map((e) => h("li", {},
        icon(showOf(c, e.show)),
        h("div", {}, h("div", { class: "title" }, e.title), h("div", { class: "soft small" }, `${date(e.t)}: ${e.why}`)),
        h("div", { class: "actions" }, showOf(c, e.show) && !c.queue.some((q) => q.id === e.id) &&
          h("button", { "data-k": "retry" + e.id, onclick: (ev) => act(ev.currentTarget, "episode_add",
            { card: c.id, id: e.id, show: e.show, title: e.title }, "Trying it again") }, "Try again")))))),
    c.linked && h("details", { class: "sheet" },
      h("summary", {}, "Link a blank card"),
      h("p", {}, `You do this once. In the Yoto app open Make Your Own, then ${c.title}, then the three-dot menu, then Link to a Card, with the blank card in the player.`),
      h("p", {}, "After each change, put the card in the player while it's on Wi-Fi so the new episodes download. If the old list keeps playing, take the card out and put it back in.")),
  ];
}

function confirmSwap(ev, c) {
  const button = ev.currentTarget;
  const going = c.card.filter((e) => e.leaving), next = c.tracks || c.day === "never" ? c.next.slice(0, c.swap) : c.next.filter((e) => !e.later);
  ask(`Swap ${c.swap} now?`, [
    next.length > 0 && `These go on: ${next.map((e) => e.title).join("; ")}. `,
    (!next.length || next.some((e) => !e.ready)) && "Episodes are cleaned one at a time, so this can take a while. ",
    going.length > 0 && `These come off as the new ones arrive: ${going.map((e) => e.title).join("; ")}.`],
    [["Swap them", () => act(button, "card_fill", { card: c.id, how: "swap" }, "Started")]]);
}

function setup(c) {
  const { ready } = ui.state;
  const step = (done, text, label, href) => h("li", {}, h("span", { class: done ? "soft" : "title" }, text + (done ? " Done." : "")),
    !done && h("div", { class: "actions" }, h("a", { class: "button", href }, label)));
  return h("section", { class: "sheet" }, h("h2", {}, "Set up"), h("ol", { class: "steps" },
    step(ready.minuspod, "Connect MinusPod, which cuts the ads.", "Connect MinusPod", "#settings/minuspod"),
    step(ready.yoto, "Sign in to Yoto.", "Sign in to Yoto", "#settings/yoto"),
    step(c.shows.length > 0, "Choose the shows for this card.", "Choose shows", "#shows"),
    h("li", {}, "Come back here and fill the card, or add single episodes from a show's list.")));
}

const STEP = { listen: "Transcribing it", find: "Looking for ads", cut: "Cutting them out", check: "Checking for missed ads" };

// How the episode being worked on is getting along.
function progress(now) {
  if (now.stage !== "cleaning") return "This takes a minute or two.";
  if (now.step === "done") return "Goes on when it's its turn.";
  if (now.step === "paused") return "MinusPod's queue is paused. Resume it there to carry on.";
  if (now.step === "wait") return `MinusPod is busy with ${now.behind || "another episode"}.` + (now.takes ? ` This one takes about ${long(now.takes)} after that.` : "");
  const minutes = Math.floor((Date.now() / 1000 - now.since) / 60);
  const time = now.left == null ? (minutes < 1 ? "Just started" : `${long(minutes * 60)} so far`) : now.left < 30 ? "Almost done" : `About ${long(now.left)} left`;
  return STEP[now.step] ? `${STEP[now.step]}. ${time}.` : `${time}.`;
}

// The changing part of an episode being worked on, and how live() renews it without a redraw.
const meter = (job, key) => [h("div", { class: "small", id: key }, progress(job)),
  h("progress", { id: key + "bar", "aria-label": "Ads cut", value: job.done || 0, hidden: job.done == null })];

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
  const place = (q) => { const e = q && c.card.find((x) => x.id === q.out); return e && `Takes the place of ${e.title}.`; };
  const clean = [...c.queue, ...c.next].some((q) => q.id === now.id && q.ready);
  const cutting = (x) => x.step === "wait" || x.step === "paused" ? "Waiting for MinusPod" : x.step === "done" ? "Ads cut" : "Cutting the ads";
  const takeBack = (q) => h("button", { "data-k": "unq" + q.id,
    onclick: (e) => act(e.currentTarget, "episode_unqueue", { card: c.id, id: q.id }, "Taken back") }, "Take back");
  const row = (x, key, button) => {
    const mine = x.playlist === c.id, q = c.queue.find((e) => e.id === x.id);
    return h("li", {}, icon(mine ? showOf(c, x.show) : null),
      h("div", {}, h("div", { class: "title" }, x.title), meter(x, key),
        h("div", { class: "soft small" }, !mine ? "For another card." : x.ahead || key === "beside" && !q ? "Ahead of time, for Next up." : place(q))),
      h("div", { class: "actions" }, button(q)));
  };
  const waiting = rest.map((q) => h("li", {}, icon(showOf(c, q.show)),
    h("div", {}, h("div", { class: "title" }, q.title), h("div", { class: "soft small" },
      [q.ready ? "Ads already cut. Goes on in a moment." : "Waiting its turn.", place(q)].filter(Boolean).join(" "))),
    h("div", { class: "actions" }, takeBack(q))));
  const part = (title, ...rows) => h("section", { class: "sheet" }, h("h2", {}, title), h("ul", { class: "rows" }, rows));
  const sending = now.id && (now.stage !== "cleaning" || clean);  // then MinusPod is free for the next one
  const first = now.id && row(now, "now", () => h("button", { "data-k": "skip",
    onclick: (e) => act(e.currentTarget, "episode_skip", { id: now.id }, "Skipping it") }, "Skip"));
  const second = beside.id && row(beside, "beside", (q) => q && takeBack(q));
  if (now.id && !sending) return part(cutting(now), first, waiting);
  return [first && part(now.stage !== "cleaning" ? "Sending to Yoto" : "Checking it once more", first),
    (second || waiting.length > 0) && part(second ? cutting(beside) : "Waiting", second, waiting)];
}

function nextUp(c) {
  if (!c.next.length && !(c.started && c.shows.length)) return null;
  const { now, beside } = ui.state, planned = c.next.some((e) => !e.later), ready = c.next.filter((e) => e.ready).length;
  return h("section", { class: "sheet" },
    h("h2", {}, "Next up"),
    h("p", { class: "soft" }, planned ? `Goes on the card ${day(c)} after ${clock(c.hour)}.`
      : c.coming > 0 ? (c.want ? "Picked once the card is done changing." : "Picking episodes…")
      : c.day === "never" || !c.swap ? "Line up episodes here, then swap them in when you like."
      : "Nothing can come off the card, because every episode on it is kept.",
      c.next.length > 0 && ` Ads are cut ahead of time: ${ready === c.next.length ? "all done" : `${ready} of ${c.next.length} done`}.`),
    c.next.length > 0 && h("ul", { class: "rows" }, c.next.map((e) => h("li", {}, icon(showOf(c, e.show)),
      h("div", {}, h("div", { class: "title" }, e.title),
        h("div", { class: "soft small" }, [e.name, e.length && long(e.length), e.hand && "your pick",
          e.ready ? "ads cut" : now.id === e.id && now.ahead || beside.id === e.id && beside.step !== "done" ? "cutting the ads now" : "ads not cut yet",
          e.later && c.coming > 0 && "waits for a later change"].filter(Boolean).join(", "))),
      h("div", { class: "actions" },
        c.card.length > 0 && h("button", { "data-k": "now" + e.id, onclick: () => swapOne(c, e.id, "") }, "Swap in now"),
        h("button", { class: "quiet", "data-k": "pass" + e.id, "aria-label": `Remove ${e.title} from Next up`,
          onclick: (ev) => act(ev.currentTarget, "episode_pass", { card: c.id, id: e.id },
            e.later || c.coming < 1 ? "Removed" : "Removed. Another one will be picked.") }, "Remove"))))),
    h("div", { class: "actions" }, h("a", { class: "button", href: "#shows" }, "Choose episodes")));
}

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
  const [a, first] = list("Goes on", c.next.map(name), on || c.next[0].id);
  const [b, second] = list("Comes off", [...(free > 0 || !open.length ? [["", free > 0 ? "Nothing, there is room" : "Nothing can come off"]] : []), ...open.map(name)],
    off || (free > 0 || !oldest ? "" : oldest.id));
  const d = $("dialog");
  d.replaceChildren(h("h2", {}, "Swap an episode"), h("form", { class: "stack", onsubmit: async (ev) => {
    ev.preventDefault();
    const e = c.next.find((x) => x.id === a.value);
    if (await act(ev.currentTarget, "episode_add", { card: c.id, id: e.id, show: e.show, title: e.title, out: b.value },
      e.ready ? "Swapping. It takes a minute or two." : "It goes on once its ads are cut.")) d.close();
  } }, first, second,
    h("button", { type: "submit", class: "main", disabled: !b.value && free < 1 }, "Swap now"),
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
      h("div", { class: "soft small" }, `${e.name}, ${long(e.duration)} `, isNew(e) && !list.every(isNew) && [h("span", { class: "tag new" }, "New"), " "], e.leaving && c.next_at &&
        h("span", { class: "tag" }, `Leaves ${next}`))),
    h("div", { class: "actions" },
      h("button", { "data-k": "keep" + e.id, "aria-pressed": String(e.keep), title: "A kept episode is never swapped out",
        onclick: (ev) => act(ev.currentTarget, "episode_keep", { card: c.id, id: e.id, on: !e.keep }) }, e.keep ? "Kept" : "Keep"),
      c.next.length > 0 && !e.keep && h("button", { class: "quiet", "data-k": "swap" + e.id, onclick: () => swapOne(c, "", e.id) }, "Swap"),
      h("button", { class: "quiet square", "data-k": "up" + e.id, disabled: n === 0, "aria-label": `Move ${e.title} up`, onclick: move(-1) }, "↑"),
      h("button", { class: "quiet square", "data-k": "down" + e.id, disabled: n === list.length - 1, "aria-label": `Move ${e.title} down`, onclick: move(1) }, "↓"),
      h("button", { class: "quiet", "data-k": "off" + e.id, onclick: (ev) => remove(ev.currentTarget, c, e) }, "Remove")));
}

async function saveOrder(id) {
  const ids = ui.order;
  try {
    await call("card_order", { card: id, ids });
    toast("Order saved to the card");
  } catch (e) {
    toast(e.message, true);
  }
  if (ui.order === ids) ui.order = null;  // unless it was moved again meanwhile
  await load(true).catch(() => {});
}

function remove(button, c, e) {
  const go = (block) => () => act(button, "episode_remove", { card: c.id, id: e.id, block }, "Removed from the card");
  ask(`Remove ${e.title}?`, ["It comes off the card now. Its place stays empty until the next change."],
    [["Remove", go(false)], ["Remove and never pick it again", go(true)]]);
}

function ask(title, text, choices) {
  const d = $("dialog");
  d.replaceChildren(h("h2", {}, title), h("p", {}, ...text.filter(Boolean)), h("div", { class: "stack" },
    choices.map(([label, go], n) => h("button", { class: n ? "" : "main", onclick: () => { d.close(); go(); } }, label)),
    h("button", { class: "quiet", onclick: () => d.close() }, "Cancel")));
  d.showModal();
}

// ---------------------------------------------------------------- shows

function showsView(c) {
  if (!ui.state.ready.minuspod) {
    return h("section", { class: "sheet" }, h("h2", {}, "Connect MinusPod first"),
      h("p", {}, "Shows are added to MinusPod, which cuts their ads."),
      h("div", { class: "actions" }, h("a", { class: "button main", href: "#settings/minuspod" }, "Connect MinusPod")));
  }
  return [
    h("section", { class: "sheet" },
      h("h2", {}, "Add a show"),
      h("form", { class: "find", onsubmit: search },
        h("label", {}, "Podcast name or RSS link", h("input", { type: "search", required: true, value: ui.query, "data-k": "query",
          autocomplete: "off", oninput: (e) => { ui.query = e.target.value; } })),
        h("button", { type: "submit", class: "main" }, "Search")),
      ui.results && !ui.results.length && h("p", {}, "No podcasts found. Try fewer words, or paste the show's RSS link."),
      ui.results && ui.results.length > 0 && h("ul", { class: "rows" }, ui.results.map((r) => result(c, r)))),
    h("section", { class: "sheet" },
      h("h2", {}, `Shows for ${c.title}`),
      c.shows.length ? h("ul", { class: "rows" }, c.shows.map((x) => show(c, x)))
        : h("p", { class: "soft" }, "None yet. Search for one above.")),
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
  const about = [r.by, r.count && plural(r.count, "episode"), r.minutes && `usually ${r.minutes} min`].filter(Boolean).join(", ");
  return h("li", {},
    /^https:/.test(r.art || "") ? h("img", { class: "art", src: r.art, alt: "", width: 32, height: 32, loading: "lazy" }) : icon({ icon: r.name[0] || "?", color: "#565d82" }),
    h("div", {}, h("div", { class: "title" }, r.name), h("div", { class: "soft small" }, about, " ", r.explicit && h("span", { class: "tag" }, "Explicit"))),
    h("div", { class: "actions" }, h("button", { "data-k": "add" + r.rss, onclick: async (e) => {
      const out = await act(e.currentTarget, "show_add", { card: c.id, rss: r.rss, name: r.name }, `${r.name} is on the list`);
      if (out) { ui.results = null; ui.query = ""; draw(); }
    } }, "Add show")));
}

function show(c, x) {
  const on = c.card.filter((e) => e.show === x.id).length, open = ui.open === x.id;
  return h("li", {}, icon(x),
    h("div", {}, h("div", { class: "title" }, x.name), h("div", { class: "soft small" }, on ? `${plural(on, "episode")} on the card` : "None on the card")),
    h("div", { class: "actions" }, h("button", { "data-k": "open" + x.id, "aria-expanded": String(open), onclick: () => toggle(c, x) }, open ? "Close" : "Episodes")),
    open && h("div", { class: "wide open" }, episodesOf(c, x), look(c, x)));
}

async function toggle(c, x) {
  ui.open = ui.open === x.id ? "" : x.id;
  Object.assign(ui, { episodes: null, filter: "", more: 40, lookOpen: "" });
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
    const now = { card: "On the card", queue: "Waiting to be added", next: "In Next up", blocked: "Never picked", played: `Was on the card ${date(e.used)}` }[e.where];
    return h("li", { class: "plain" },
      h("div", {}, h("div", { class: "title" }, e.title),
        h("div", { class: "soft small" }, [e.pub && date(e.pub), e.length && long(e.length)].filter(Boolean).join(", "),
          now && ". " + now, e.note && ". " + e.note)),
      h("div", { class: "actions" },
        e.can && (e.where === "" || e.where === "played") && [
          h("button", { "data-k": "nx" + e.id, onclick: go(e, "episode_next", {}, "It's in Next up") }, "Next up"),
          h("button", { "data-k": "ep" + e.id, onclick: go(e, "episode_add", {}, "Added. It goes on the card once its ads are cut.") }, "Add now"),
          h("button", { class: "quiet", "data-k": "no" + e.id, onclick: go(e, "episode_block", { on: true }, "It won't be picked") }, "Never pick")],
        e.where === "blocked" && h("button", { "data-k": "ok" + e.id, onclick: go(e, "episode_block", { on: false }, "It can be picked again") }, "Allow again"),
        e.where === "next" && h("button", { "data-k": "pa" + e.id, onclick: go(e, "episode_pass", {}, "Out of Next up") }, "Remove from Next up"),
        e.where === "queue" && h("button", { "data-k": "tb" + e.id, onclick: go(e, "episode_unqueue", {}, "Taken back") }, "Take back")));
  };
  return h("div", {},
    h("label", {}, `Find in ${plural(ui.episodes.length, "episode")}`, h("input", { type: "search", "data-k": "filter", value: ui.filter,
      oninput: (e) => { ui.filter = e.target.value; ui.more = 40; draw(); } })),
    found.length ? h("ul", { class: "rows" }, found.slice(0, ui.more).map(row)) : h("p", {}, "No episode has that in its title."),
    found.length > ui.more && h("button", { "data-k": "more", onclick: () => { ui.more += 100; draw(); } }, "Show more"));
}

function look(c, x) {
  const preview = icon(x, { class: "icon", width: 64, height: 64 });
  const redraw = (f) => { preview.src = icon({ icon: f.icon.value.toUpperCase() || "?", color: f.color.value }).src; };
  const colors = ui.state.colors.includes(x.color) ? ui.state.colors : [x.color, ...ui.state.colors];
  return h("details", { open: ui.lookOpen === x.id, ontoggle: (e) => { ui.lookOpen = e.currentTarget.open ? x.id : ""; } },
    h("summary", {}, "Name, icon and removal"),
    h("form", { style: { "margin-top": "1rem" }, oninput: (e) => redraw(e.currentTarget), onsubmit: (e) => {
      e.preventDefault();
      const f = e.currentTarget;
      act(f, "show_save", { card: c.id, show: x.id, name: f.name.value, icon: f.icon.value, color: f.color.value }, "Show saved");
    } },
      h("div", { class: "pair" },
        h("label", {}, "Name on the card", h("input", { name: "name", value: x.name, required: true, maxlength: 100 })),
        h("label", {}, "Letter on the player", h("input", { name: "icon", value: x.icon, required: true, maxlength: 1, autocomplete: "off" }))),
      preview,
      h("fieldset", { class: "swatches" }, h("legend", {}, "Colour"), colors.map((v) =>
        h("label", {}, h("input", { type: "radio", name: "color", value: v, checked: v === x.color, "aria-label": v, style: { "--c": v } })))),
      h("div", { class: "actions" }, h("button", { type: "submit", class: "main" }, "Save show"),
        h("button", { type: "button", onclick: (e) => {
          const b = e.currentTarget;
          ask(`Remove ${x.name}?`, ["Its episodes come off the card at the next change, except the ones you keep. MinusPod keeps its copy of the show."],
            [["Remove show", () => act(b, "show_remove", { card: c.id, show: x.id }, `${x.name} is off the list`)]]);
        } }, "Remove show"))));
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
      field("Name", "title", { value: c.title, required: true, maxlength: 100 }, "Shown in the Yoto app. You can change the cover picture there."),
      h("div", { class: "pair" },
        pickOne("Episodes on the card", "tracks", c.tracks, [[0, "As many as fit"], ...count(1, 20)], "Yoto allows 5 hours. A lower number applies at the next change."),
        pickOne("New ones each time", "swap", c.swap, count(0, 20), "The ones that have been on longest come off. With as many as fit, the time they free is filled again.")),
      h("div", { class: "pair" },
        pickOne("Changes", "day", c.day, [["daily", "Every day"], ...Object.entries(DAY).map(([k, v]) => [k, "Every " + v]), ["never", "Only when I change it"]]),
        pickOne("Not before", "hour", c.hour, Array.from({ length: 24 }, (_, i) => [i, clock(i)]), `It is ${new Date(time).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })} where Mixtape runs.`),
        pickOne("Count as a new release for", "new_days", c.new_days, [[0, "Don't favour new releases"], [7, "1 week"], [14, "2 weeks"], [21, "3 weeks"], [30, "30 days"], [60, "60 days"]], "The shows always take turns. When it's a show's turn, its new release goes on before older episodes.")),
      h("div", { class: "actions" }, h("button", { type: "submit", class: "main" }, "Save card"))),

    h("form", { class: "sheet", id: "minuspod", onsubmit: submit("minuspod_connect", (f) => ({ url: f.url.value, web: f.web.value, token: f.token.value }), "MinusPod is connected") },
      h("h2", {}, "MinusPod"),
      h("p", { class: "soft" }, ready.minuspod ? "Connected. It cuts the ads." : "It cuts the ads. In MinusPod, open Settings, Data and security, Security, and create an API token."),
      h("div", { class: "pair" },
        field("Address", "url", { value: s.minuspod_url, required: true, inputmode: "url" }, "How Mixtape reaches it."),
        field("Address in your browser", "web", { value: s.minuspod_web, inputmode: "url" }, "Only if it's different. Used for links.")),
      field("API token", "token", { type: "password", autocomplete: "new-password", placeholder: ready.minuspod ? "Saved. Leave empty to keep it." : "" }),
      h("div", { class: "actions" }, h("button", { type: "submit", class: "main" }, ready.minuspod ? "Save and test" : "Connect"))),

    h("section", { class: "sheet", id: "yoto" },
      h("h2", {}, "Yoto"),
      h("p", { class: "soft" }, ready.yoto ? "Signed in. You only need this again if the sign-in expires." : ["Register a free app at ",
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
        h("li", {}, "If you end up back in Mixtape, you're done. If the page won't load, that is expected: copy its whole address."),
        h("li", {}, h("form", { onsubmit: async (ev) => {
          ev.preventDefault();
          const f = ev.currentTarget;
          if (await act(f, "yoto_finish", { address: f.address.value }, "Signed in to Yoto")) { ui.link = ""; draw(); }
        } }, field("Paste the address here", "address", { required: true }),
          h("div", { class: "actions" }, h("button", { type: "submit", class: "main" }, "Finish signing in"),
            h("button", { type: "button", onclick: () => { ui.link = ""; draw(); } }, "Cancel")))))),

    h("form", { class: "sheet", onsubmit: submit("ads_save", (f) => ({ allow_unsure: f.unsure.checked, max_wait: +f.wait.value }), "Saved") },
      h("h2", {}, "Ads"),
      h("label", { class: "check" }, h("input", { type: "checkbox", name: "unsure", checked: s.allow_unsure }),
        h("span", {}, "Accept episodes that may still have an ad", h("small", {}, "Off, an episode MinusPod isn't sure about is left out until you review it there."))),
      pickOne("Give up on an episode after", "wait", s.max_wait, [[60, "1 hour"], [120, "2 hours"], [240, "4 hours"], [480, "8 hours"]]),
      h("div", { class: "actions" }, h("button", { type: "submit", class: "main" }, "Save"))),

    h("section", { class: "sheet" },
      h("h2", {}, "Alerts"),
      alert("discord", "Discord webhook link", s.discord, "Posts what changed on the card, and anything that needs you."),
      s.discord && h("div", { class: "actions" }, h("button", { onclick: (e) => act(e.currentTarget, "alerts_test", {}, "Test message sent") }, "Send a test message")),
      alert("healthcheck", "Monitoring link", s.healthcheck, "Opened every 15 minutes while all is well. A service like healthchecks.io can alert you when that stops.")),

    h("form", { class: "sheet", onsubmit: submit("password_save", (f) => ({ password: f.old ? f.old.value : "", new: f.new.value }), "Password saved") },
      h("h2", {}, "Password"),
      h("p", { class: "soft" }, s.password ? "This page asks for a password. Leave the new one empty to stop asking." : "Anyone who can open this page can change the card. Set a password if that isn't just you."),
      h("div", { class: "pair" },
        s.password && field("Current password", "old", { type: "password", autocomplete: "current-password", required: true }),
        field("New password", "new", { type: "password", autocomplete: "new-password", minlength: 8, required: !s.password })),
      h("div", { class: "actions" }, h("button", { type: "submit", class: "main" }, s.password ? "Change password" : "Set password"))),

    h("section", { class: "sheet" },
      h("h2", {}, "Other cards"),
      h("p", { class: "soft" }, "Each card has its own shows, episodes and schedule."),
      h("form", { class: "find", onsubmit: async (ev) => {
        ev.preventDefault();
        const out = await act(ev.currentTarget, "card_add", { title: ev.currentTarget.title.value }, "Card added");
        if (out) choose(out.id, "#card");
      } }, field("Name for a new card", "title", { required: true, maxlength: 100 }), h("button", { type: "submit" }, "Add card")),
      ui.state.cards.length > 1 && h("div", { class: "actions" }, h("button", { onclick: (e) => {
        const b = e.currentTarget;
        ask(`Stop managing ${c.title}?`, ["Mixtape forgets this card's shows and history. The playlist stays in your Yoto library and keeps playing."],
          [["Stop managing it", async () => { if (await act(b, "card_delete", { card: c.id }, "Card removed")) choose("", "#card"); }]]);
      } }, `Stop managing ${c.title}`))),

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
  Object.assign(ui, { open: "", lookOpen: "", episodes: null, results: null, order: null });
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
