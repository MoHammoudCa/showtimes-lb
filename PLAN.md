# Showtimes.lb: plan

## What it is
A personal, public website that gathers every screening at the main Lebanese cinemas into one place,
updated automatically. Four sections: Showtimes, Movies, Cinemas, Coming soon. No archive, news,
festivals or accounts.

## Pages
- **Showtimes:** a day picker running to the furthest date any cinema has published. Filters for city,
  cinema, film, format and language, kept in the URL. Results are grouped by film, with one row of times
  per cinema. Today's past times are greyed out, and there's a "hide passed times" toggle. Each time
  links to that show's booking page.
- **Movies:** a poster grid with search, genre and sort, plus a Now showing / Coming soon switch.
  - **Movie page:** details from TMDB (synopsis, cast, trailer) and every published date across all
    cinemas, with an "All dates" view. It notes when a chain hasn't published as far ahead as the others.
- **Cinemas:** cards with city and chain filters, and "X films today".
  - **Cinema page:** address, directions, phone, formats, and its schedule by day.
- **Coming soon:** grouped by month, plus "Date TBC". Shows which chains announced each film. A film
  moves to Movies by itself once it has times.

## How data stays fresh
- GitHub Actions scrapes every hour, builds the site and deploys it to GitHub Pages.
- Seats left: CineMall and Cinemacity give a count with every session. For Grand we count free seats on
  the public seat map, and for VOX we open the booking as a guest, read the seat map and abandon the
  booking (never selecting seats); both only for sessions in the next 12 hours. The site shows
  "12 left" when 20 or fewer remain, and "Full" at zero.
- VOX hangs on plain HTTP clients from cloud servers, so its scraper impersonates Chrome with curl_cffi.
- A scrape that comes back nearly empty never replaces good data. The status page shows every run.

## Data clean-up
- The same film is merged across chains by normalising titles, fuzzy matching (with runtime as a check)
  and TMDB ids. Manual fixes go in `config/aliases.yaml`.
- Formats are normalised: VOX GOLD, Grand Class and Cinemacity VIP all count as VIP; IMAX, 4DX and
  MX4D keep their own names.

## Stack
Python 3.12 (httpx, selectolax, rapidfuzz, Jinja2). Static HTML, CSS and a small vanilla JS file.
It's a PWA, so it can be added to the home screen and works offline with the last data it loaded.
Hosted on GitHub Pages.

## Later ideas
Notify me when a coming-soon film gets times; ticket prices; an Arabic version; "near me" sorting;
bring Empire back if their site returns.
