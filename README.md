# Yoto Mixtape

Keeps a Yoto Make Your Own card stocked with podcast episodes, with the ads cut out. You link the card once; after that its episodes change by themselves, on the schedule you choose.

![The Card page: how full the card is, which episodes go on next, and the ones on it now](docs/card.png)

You manage it in a web page on your own network:

- **Card:** see what's on it and what goes on next. Reorder, remove, swap one episode for another, or keep a favorite for good.
- **Shows:** search for podcasts or paste an RSS link, and pick single episodes, for now or for the next change. Each show has its own picture, which also appears on the player: one of about 490 from Yoto's own library, one of 45 plain ones, the podcast's cover or an image of yours, on black or on the show's color. Its name and RSS link can be changed too.
- **Settings:** how many episodes, how often they change, sign-ins, alerts and a password. You can run more than one card.

[MinusPod](https://github.com/ttlequals0/MinusPod) transcribes each episode and cuts the ads. Mixtape picks the episodes, checks the result, uploads it to your Yoto library and updates the playlist. An episode that may still have an ad in it is left out, not played.

This is an independent project. It isn't made or supported by Yoto.

## What you need

- A Yoto player and a blank Make Your Own card.
- A computer that stays on, with Docker. Transcribing is heavy work: with no graphics card, expect several minutes per episode.
- What MinusPod needs to find ads: an API key for a language model, such as Anthropic's, or a model of your own. Paid models cost a little for each episode.

## Install

    cp .env.example .env        # set your time zone, and who can open the pages
    docker compose up -d --build

The first start downloads a few gigabytes.

**1. Set up MinusPod** at http://localhost:8000/ui/.

- Choose a password. If it asks for a setup token, that is in `docker compose logs minuspod`.
- For feed access choose **Local network only**, and keep the encryption key it shows somewhere safe.
- Under Settings, AI and transcription, pick the language model and enter its key.
- Under Settings, Data and security, Security, create an **API token** and copy it.

**2. Register with Yoto.** At https://dashboard.yoto.dev create an app as a **public client** with the callback URL `http://127.0.0.1:8787/callback`. Tick these scopes: `user:content:view`, `user:content:manage`, `user:icons:manage`, `offline_access`. Copy the client ID.

**3. Open Mixtape** at http://localhost:8787 and follow the steps on the page. If Docker runs on another machine, the Yoto sign-in ends on a page that won't load. That is expected: copy its address and paste it into Mixtape.

**4. Link the card, once.** When the first episode is ready, open the Yoto app: Make Your Own, your playlist, the three-dot menu, Link to a Card.

After each change, put the card in the player while it's on Wi-Fi so the new episodes download.

### On a home server

Set `BIND=0.0.0.0` in `.env` to open the pages to your network, and `MINUSPOD_BASE_URL` to MinusPod's address there. Then set a password in Mixtape under Settings. **Don't put either page on the internet.** To reach them away from home, use a VPN such as Tailscale or WireGuard.

Mixtape only answers to IP addresses and local names (`tower`, `tower.local`, `*.ts.net` and the like). For any other name, such as one from a reverse proxy, add it to `ALLOWED_HOSTS`.

For a dashboard such as Homepage, `/api/summary` gives the number of episodes and hours on the cards, the day of the next swap and the status (Up to date, Removing ads, Sending, Retrying, Needs you or Signed out). It needs no password, and holds no names.

### Without Docker

Mixtape needs Python 3.10 or later on macOS or Linux, and nothing else:

    MINUSPOD_URL=http://localhost:8000 python3 app/mixtape.py

## How it picks

- The shows take turns: the one with the fewest episodes on the card goes next, so a daily show can't take over. Within a show, new releases go first, then episodes that haven't been on the card. An "encore" counts as the episode it repeats. Trailers and episodes under 4 or over 60 minutes are left alone.
- The card is filled as far as Yoto's 5 hours allow, unless you set a number of episodes. At each change the ones on longest come off, and the time they free is filled again.
- The next change is picked ahead of time and listed under "Next up", with its ads already cut. Your own picks go first. Remove one and another is picked; if a show has a new release before the change, it takes the place of that show's older pick.
- The episodes that have been on longest come off first. Kept ones stay.
- An episode MinusPod isn't sure about is replaced by another and listed under "Skipped" with the reason. Press Check to listen to each part in doubt and say whether it is an ad. Mixtape has the ads cut and puts the episode on.
- Each episode keeps its own identity when the list changes, so the player should resume where it stopped.
- The name, cover picture and playback options you set in the Yoto app are kept.

Mixtape changes three settings on the MinusPod feeds it uses: doubtful ads are held for review, ads are removed without a sound in their place, and episodes are kept for at least 30 days, so they are still there when you check them or when their turn comes. If MinusPod already has the podcast, Mixtape uses that feed.

## Your data

Everything is in the `mixtape` volume (`data/` without Docker): `config.json` is what you chose, `state.json` is what's on each card, and `secrets.json` holds the sign-ins, unencrypted and readable only by Mixtape. Back all three up. Without `state.json` a new playlist is made and the card has to be linked again. Yoto's sign-in works for one copy at a time, so don't run two from the same data.

Mixtape connects to Yoto, your MinusPod, the feeds you add and, when you search, Apple's podcast directory. If you set up alerts, it also contacts those links.

    docker compose logs -f mixtape
    docker compose exec mixtape python /app/mixtape.py check             # what's on each card, and are the connections OK
    docker compose exec mixtape python /app/mixtape.py run               # refresh now
    docker compose exec mixtape python /app/mixtape.py reset-password    # if you forgot it

## Fair use and safety

This is for your own cards at home. Cutting ads and copying episodes to your Yoto library may not be allowed by every podcast or everywhere, so check what applies to you, don't share the results, and think about supporting the shows you use.

Mixtape is made for a trusted home network. The password keeps family and guests out of the page, but the connection isn't encrypted, so it is no protection on the internet. If you find a security problem, please report it privately under the repository's Security tab rather than in an issue.

## Development

`app/mixtape.py` does the work, `app/web.py` is the API, `app/pictures.py` draws the icons, and `app/ui/` is the page. There are no dependencies and no build step. The tests run against fake Yoto and MinusPod servers:

    python3 -W ignore -m unittest discover -s tests

## License

[MIT](LICENSE). The title font is [Pixelify Sans](https://github.com/eifetx/Pixelify-Sans), under the SIL Open Font License (`app/ui/title-OFL.txt`).
