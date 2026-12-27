# Yoto Mixtape

Keeps Yoto Make Your Own cards stocked with ad-free podcast episodes, managed from a web page.

Podcast RSS -> MinusPod (transcribes, cuts ads) -> `app/mixtape.py` (picks, checks, uploads, updates each playlist in place) -> the linked card. `app/web.py` is the JSON API and `app/ui/` the page.

## Decisions to keep
- Never publish an episode with its ads, including ones picked by hand. A redirect from MinusPod is the original audio. MinusPod also publishes episodes with *possible* ads left in; by default it does so silently, so every feed gets `holdForReview: true` and `inspect()` rejects anything pending, partial or incomplete.
- Whether a held piece is an ad is a person's call, made on the page ("Check", `episode_check()` and `episode_decide()`). Never answer for them: cutting everything in doubt takes real parts of a show, and MinusPod learns from the answers. Afterwards the episode is inspected like any other. Neither Try again nor a reprocess settles a held piece.
- `inspect()` runs as the file is opened (`download()`): while MinusPod works on an episode it reports nothing held. Links go without their `-v1`, which would get an older cut.
- Feeds keep episodes at least `KEEP_DAYS`. With less, MinusPod drops what was cleaned early or is waiting for a check.
- `/listen` plays only episodes being checked (`HEARD`), and never follows a redirect, as it sends the token.
- Chapter keys come from the episode, not its position, so a saved place survives a refresh. A show's `id` is part of every episode's identity: renaming changes `name`, never `id`.
- Update the existing playlist, never replace it: only the Yoto app can link a card. Saving replaces the whole document, so `publish()` carries over title, metadata and config.
- Yoto refresh tokens work once. `token()` renews under a lock and saves at once.
- Never hold a lock while MinusPod works (it can take hours). Change files only through `editing()`, in short steps, and re-read the state after anything slow. Locks are not re-entrant; take `state` before `secrets`.
- If Yoto can't be reached, an edit from the page changes nothing: `change()` publishes before the state is saved.
- "Next up" (`next` in the state) is what the next scheduled refresh uses first. `plan()` fills it, `prepare()` has MinusPod clean it early, one episode per pass so anything asked for goes first. Being cleaned early proves nothing: every episode is downloaded and inspected again before it goes on. Neither step may hold up a refresh or raise an alarm when MinusPod is away.
- The shows take turns (`pick()`); a new release only breaks a tie, or a daily show takes over the card.
- `tracks: 0` means as many as fit. A swap then notes who makes room (`off`), and adds what fits in the time they free until less than `GAP` is left. Episodes only leave when their room is needed.
- Time left comes from past runs and MinusPod's stage (`estimate()`), never from its own percentage. `watch()` is only for show: it may not raise or hold anything up. The page updates it in place (`live()`), without a redraw.
- While one episode is sent to Yoto, `beside()` has MinusPod start on the next. It is only a head start: that episode is still fetched and inspected in its turn.
- Nothing is automatic until someone fills the card the first time.
- Auto-process stays off in MinusPod, so only picked episodes cost anything.
- Secrets go into the page but never come out, and that includes feed links, which contain a key. A saved token is never sent to a new address. Of a show's feed link the page only gets the site's name.
- American English everywhere: the page, the docs and the code.
- Words on the page: as few as possible, for a parent, not a developer. Short facts joined by " · ", a symbol where it is clear (✓ ★ ✕, with an `aria-label`), and one term for each thing: Removing ads, Ready, Waiting, Next up.
- Shows are told apart by picture first, color second (`pictures.py`): a child can't read letters, and two shows often share one. The pictures are Yoto's own (`library()`, `YOTO`), asked for live: none of them go in the repo. Ours are for what Yoto lacks, and for when it can't be reached. A new show never gets a picture already on the card. Pictures reach Yoto by the hash of their pixels, so a redrawn one is sent again. Whatever is chosen is kept in the show's `icon` as pixels, see-through parts included, so the color can change later; an image of someone's own is first shrunk in the browser (`shrink()`). Yoto's pictures and own images go on black (`dark()`), which they are drawn for and which is unlit on the player; our white shapes go on the show's color. Either can be chosen. The color stays the show's either way, as it marks its episodes on the tape. Don't add yotoicons.com: its icons are other people's, and its terms don't cover other apps.
- Changing a show's link changes its feed's source in MinusPod (`move_feed()`), never the feed's slug or the show's `id`, so the card and the history stay.
- `/api/summary` works without the password, so it only ever holds counts, a date and a status.
- The page shows feed text as text, never HTML. Keep the CSP, the `X-Mixtape` header check and the host check.
- Standard library and plain JavaScript only: no dependencies, no build step.
- MinusPod's image is pinned. Before bumping it, check the fields used in `feeds()`, `inspect()`, `standing()`, `decide()` and `watch()`, and the times in `STAGES`.
- Nothing personal in the repo: no names, addresses, hosts or server scripts. Those go in `private/` and `CLAUDE.local.md`, which git ignores.

## Never read, print or commit
`.env`, `secrets.json`, feed links (they contain a key).

## Tests
`python3 -W ignore -m unittest discover -s tests` (about 30 s; run the classes at the same time for about 10). `tests/fakes.py` has the fake servers.
