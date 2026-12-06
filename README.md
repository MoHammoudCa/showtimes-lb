# Showtimes.lb

Every movie showtime in Lebanon in one place. The site scrapes the cinemas' own websites, merges the
same film across chains, and publishes a fast static site on GitHub Pages.

**Live site:** https://mohammoudca.github.io/showtimes-lb/

| Chain | Branches | Where it's scraped from |
|---|---|---|
| VOX Cinemas | City Centre Beirut | GitHub Actions (via curl_cffi, Mac fallback as backup) |
| Grand Cinemas | ABC Verdun, ABC Achrafieh, ABC Dbayeh, Las Salinas, The Spot Saida | GitHub Actions |
| Cinemacity | Beirut Souks | GitHub Actions |
| CineMall | Dbayeh | GitHub Actions |
| Empire | Sodeco, The Spot Choueifat | switched off, their site is down |

## How it works

```
GitHub Actions, daily 04:00 ──► scrape ──► data/raw/<chain>.json ──► build ──► GitHub Pages
                                                  ▲
           Mac (launchd, 07:00 / 13:00 / 19:00) ──┘  re-scrapes any chain the cloud couldn't reach, then pushes
```

- `data/raw/<chain>.json` holds the last good scrape per chain. A scrape that suddenly finds almost
  nothing is treated as suspicious and the old data stays live (see `showtimes/store.py`).
- `data/films.json` is the film catalogue: every title variant a cinema used, plus TMDB details.
- `data/runs.json` logs every run. The site's `/status/` page shows it.

## Running it locally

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

## The Mac fallback

```bash
bash scripts/install_mac_fallback.sh
```

That creates the virtualenv and installs a launchd job. The job runs at 07:00, 13:00 and 19:00, and also
when you log in. Your Mac needs to be able to `git push` to this repo (the normal GitHub login in Keychain is enough).

## Common changes

- **Scrape hourly:** in `.github/workflows/update.yml` change the cron to `"0 * * * *"`.
- **A film got matched wrong, or two films didn't merge:** add a line to `config/aliases.yaml`.
- **Add or hide a branch:** edit `config/cinemas.yaml` (`active: false` hides it).
- **A cinema redesigned its site:** the status page will show it as `suspicious` or `error`. Run the
  "Capture fixtures" workflow to grab fresh pages, then fix the scraper in `showtimes/scrapers/`.

## Secrets

`TMDB_API_KEY` goes in **Settings → Secrets and variables → Actions** on GitHub, and in `.env` locally.
It's optional. Without it, posters come from the cinema sites.

Film data and posters from [TMDB](https://www.themoviedb.org/). This product uses the TMDB API but is
not endorsed or certified by TMDB.
