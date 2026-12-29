# Showtimes.lb

Every cinema showtime in Lebanon on one page, so you don't have to check each cinema's website.

**Open it: https://mohammoudca.github.io/showtimes-lb/**

It's free, there's no account, and it works on any phone or computer.

## How to use it

- **Showtimes** lists everything playing on a day. Pick the day at the top, then filter by city, cinema, film, format (IMAX, VIP...) or language.
- **Movies** shows the posters of what's playing now. Tap one for the story, the trailer and every time it's on.
- **Cinemas** has each cinema's times, phone number and directions.
- **Coming soon** is what the cinemas have announced.
- **Tap a time** to book. It opens the cinema's own website, and you book and pay there. Showtimes.lb never sees your name or your card.

To keep it on your phone like an app: on iPhone, in Safari, **Share > Add to Home Screen**. On Android, in Chrome, **the three dots > Add to Home screen**. The pages you've opened still show when there's no signal.

Times are collected automatically from the cinemas' websites, and the bottom of every page says when each cinema was last checked. Cinemas do change times, so look at the booking page before you leave home.

**A time is wrong, or a cinema is missing?** Open an [issue](https://github.com/MoHammoudCa/showtimes-lb/issues) and say which cinema, film and day.

## Cinemas covered

| Chain | Branches |
|---|---|
| VOX Cinemas | City Centre Beirut |
| Grand Cinemas | ABC Verdun, ABC Achrafieh, ABC Dbayeh, The Spot Saida |
| Cinemacity | Beirut Souks |
| CineMall | Dbayeh |
| Metropolis | Mar Mikhael |
| Empire | Sodeco and The Spot Choueifat are switched off, because their website is down |

## Is it safe?

- The site has no accounts, no ads and no tracking code. The only thing it saves is your choice of look, on your own device, plus copies of pages for when you're offline.
- It loads fonts from Google and posters from TMDB and the cinemas, so those services see that a browser asked for them, as on most websites.
- Links from the cinemas' pages are checked before they're shown, and the browser is told to run only this site's own code.

## Make your own copy

You don't need to run anything yourself for this to work, but you can: for example to cover another country's cinemas, or to change the look. The first five steps need no coding.

1. Press **Fork** at the top right, then **Create fork**. You need a free [GitHub account](https://github.com/signup).
2. In your copy, open the **Actions** tab and press the green button to turn workflows on.
3. Open **Settings > Pages** and set **Source** to **GitHub Actions**.
4. Optional, for posters and film descriptions: get a free key from [TMDB](https://www.themoviedb.org/settings/api). Then in **Settings > Secrets and variables > Actions**, press **New repository secret**, name it `TMDB_API_KEY` and paste the key. **Don't put the key in any file.** Without it, posters come from the cinemas' sites.
5. Back in **Actions**, open **Update showtimes**. If it says the workflow is disabled, press **Enable workflow**. Then press **Run workflow**. When it finishes, your site's address is under **Settings > Pages**.

Your copy then updates by itself during the day. If you're only trying it out, disable the workflow afterwards, so the cinemas' websites don't get extra visits for nothing.

A cinema with a different website needs a new scraper in Python, in `showtimes/scrapers/`.

## For developers

### How it works

```
GitHub Actions, on a timer ─► scrape ──► data/raw/<chain>.json ──► build ──► GitHub Pages
```

- `data/raw/<chain>.json` holds the last good scrape per chain. A scrape that suddenly finds almost
  nothing is treated as suspicious and the old data stays live (see `showtimes/store.py`).
- `data/films.json` is the film catalogue: every title variant a cinema used, plus TMDB details.
- `data/runs.json` logs every run. The site's `/status/` page shows it.

### Running it locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env            # add your TMDB key (optional, for posters and synopses)

python -m showtimes scrape --chain grand --dry-run   # look without saving
python -m showtimes scrape                           # all chains
python -m showtimes build                            # data/ -> site/
python -m http.server -d site 8000                   # open http://localhost:8000
pytest
```

### Common changes

- **Scrape less often:** in `.github/workflows/update.yml` change the cron, e.g. `"7 2 * * *"` for once a day.
- **A film got matched wrong, or two films didn't merge:** add a line to `config/aliases.yaml`.
- **Add or hide a branch:** edit `config/cinemas.yaml` (`active: false` hides it).
- **A cinema redesigned its site:** the status page will show it as `suspicious` or `error`. Run
  `python scripts/capture_fixtures.py` to grab fresh pages, then fix the scraper in `showtimes/scrapers/`.

### Secrets

`TMDB_API_KEY` goes in **Settings → Secrets and variables → Actions** on GitHub, and in `.env` locally.
It's optional. Without it, posters come from the cinema sites.

### Security notes for changes

- Everything scraped is treated as untrusted. Templates escape it, and links go through `web_url()` in `showtimes/build.py`, which lets only `http` and `https` through.
- `base.html` has a Content-Security-Policy that blocks inline scripts. Put new JavaScript in `static/`, and add any new outside address to the policy.

Film data and posters from [TMDB](https://www.themoviedb.org/). This product uses the TMDB API but is
not endorsed or certified by TMDB.
