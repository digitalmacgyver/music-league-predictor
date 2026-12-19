# Music League Song Recommendation System

A toolkit for scraping Music League data, analyzing group voting patterns, and recommending songs for future themes using ensemble scoring and group taste intelligence.

> [!WARNING]
> **Currently nonfunctional: no Anthropic credentials (as of 2026-12-18).**
>
> The Anthropic API key this project used was exposed in the public git history and has been **deleted** from the Anthropic Console. No replacement has been set up, so every feature that calls Claude (scout's LLM theme analysis and song discovery, LLM-assisted forecasting and lyrics analysis, `bin/validate_anthropic.py`) will fail or silently turn off. Nothing should be considered working until the steps below are done. The project venv also currently lacks the `anthropic` package and will need it reinstalled.
>
> **Plan:** move to Anthropic's `ant auth login` (Console sign-in) instead of a stored API key. That needs code changes, because `src/music_league/cached_llm_client.py`, `forecasting.py`, `lyrics_analysis.py` and `bin/validate_anthropic.py` all require `ANTHROPIC_API_KEY` to be set. Do **not** create a new API key and put it back in `.env` as a stopgap.
>
> **Why we haven't switched to `ant` yet:** we're holding off until we've researched it further. From Anthropic's docs, an `ant auth login` sign-in on this machine looks like a trapdoor into billed Claude Code usage. If Claude Code's own `/login` (covered by our subscription) expires or ends, Claude Code can switch to the `ant` Console sign-in **without asking**. The conversation would then go to the Console organization and be billed at API rates, beyond what our subscription covers. We don't want that, so we won't sign in with `ant` until we understand how to rule it out. At minimum that means always running `/login` in Claude Code as soon as it warns that its login is expiring.

## Usage

### 1. Set Up Credentials

Three services need credentials: **Music League** (browser session), **Spotify API**, and **Anthropic API**.

#### Spotify API

Register an app at the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard):

1. Create an app (Redirect URI: `http://localhost:8080/callback`)
2. Copy your Client ID and Client Secret
3. Run the interactive setup:

```bash
./bin/setup_spotify.py
```

Or set environment variables directly in `.env`:

```
SPOTIFY_CLIENT_ID=your_client_id
SPOTIFY_CLIENT_SECRET=your_client_secret
```

Verify with `./bin/validate_spotify.py`.

#### Anthropic API

> **Not currently set up:** the old API key was deleted and the project is waiting to move to `ant auth login`. See the warning at the top of this README. The key-based steps below are kept for reference only. Don't use them to create a new key.

Get an API key from [console.anthropic.com](https://console.anthropic.com/):

```bash
./bin/setup_anthropic.py
```

Or add to `.env`:

```
ANTHROPIC_API_KEY=sk-ant-...
```

Verify with `./bin/validate_anthropic.py`.

#### Music League Authentication

Authenticate via Spotify SSO to scrape league data:

```bash
./bin/login.py
```

A browser window opens. Complete the Spotify login, navigate to your completed leagues page, then press Enter. The session is saved to `data/session_state.json` for reuse.

### 2. Scrape League Data

Populate the database with historical league data:

```bash
./bin/scraper.py                       # Incremental update (default)
./bin/scraper.py clean                 # Full refresh with backup
./bin/scraper.py match "bard"          # Only leagues containing "bard"
./bin/scraper.py match "Tale 25"       # Only leagues containing "Tale 25"
./bin/scraper.py exact "bardstale"     # Exact normalized name match
./bin/scraper.py match "bard" --rescrape  # Re-scrape even if already in DB
```

Monitor progress in a second terminal:

```bash
./bin/monitor.py
```

### 3. View Stats and Reports

Run the interactive report tool:

```bash
./bin/reports.py
```

Available reports:
- **All Songs** — every submission across all leagues
- **Distinct Songs** — unique songs ranked by submission count
- **Best Songs** — highest vote totals
- **Worst Songs** — lowest vote totals
- **Database Statistics** — league/round/song/vote counts
- **Advanced Analytics** — most active participants, genre diversity, voting patterns, league trends
- **Export** — CSV, JSON, or HTML exports to the `reports/` directory

### 4. Get Song Recommendations

The scout engine discovers and scores candidate songs for any theme:

```bash
# Basic recommendation
./bin/scout.py "Songs about travel"

# More candidates, filtered by era
./bin/scout.py "Summer songs" -n 15 --era 80s

# Genre filtering with distance control
./bin/scout.py "Sad songs" --genre rock --genre-distance 0.2 --min-score 0.5

# Verbose output shows the full discovery and scoring pipeline
./bin/scout.py "British Invasion" --genre rock -v

# Add theme description for better analysis
./bin/scout.py "Songs with colors" -d "Songs that mention colors in the title or lyrics"

# Exclude overplayed songs
./bin/scout.py "Love songs" --exclude-mainstream -n 10

# Allow multiple songs per artist
./bin/scout.py "Beatles songs" --allow-artist-duplicates

# Create a Spotify playlist from recommendations
./bin/scout.py "Chill vibes" --create-playlist
./bin/scout.py "Summer hits" --create-playlist --playlist-public --playlist-description "Perfect summer vibes"

# Output as JSON or CSV
./bin/scout.py "Road trip songs" -o json
./bin/scout.py "Nostalgia" -o csv
```

#### Scout Options

| Flag | Description |
|---|---|
| `-n`, `--number` | Number of recommendations (default: 10) |
| `-d`, `--description` | Additional theme description |
| `--min-score` | Minimum score threshold (0.0-1.0) |
| `--era` | Decade filter: 60s, 70s, 80s, 90s, 00s, 10s, 20s |
| `--genre` | Genre filter (rock, pop, folk, jazz, etc.) |
| `--genre-distance` | Genre match strictness: 0.0=exact, 0.15=subgenres, 0.3=related (default), 0.5=loose |
| `--exclude-artists` | Comma-separated artists to skip |
| `--exclude-mainstream` | Skip songs with 1B+ streams, radio classics |
| `--taste-profile` | Display group taste profile and exit |
| `--no-taste-profile` | Disable group taste scoring adjustments |
| `--historical-patterns` | Enable historical pattern analysis |
| `--no-lyrics-discovery` | Disable lyrics-based discovery |
| `--no-playlist-discovery` | Disable Spotify playlist discovery |
| `--allow-artist-duplicates` | Allow multiple songs per artist |
| `--create-playlist` | Create a Spotify playlist from results |
| `--playlist-public` | Make playlist public (default: private) |
| `--playlist-description` | Custom playlist description |
| `-v`, `--verbose` | Show detailed discovery and scoring |
| `-o`, `--output` | Output format: text, json, csv |

#### Group Taste Profile

View what genres and artists perform well with your group:

```bash
./bin/scout.py "any theme" --taste-profile
```

This shows genre performance scores, beloved/disliked artists, and discovery bonus stats derived from all historical voting data.

### 5. Manage LLM Cache

The scout caches LLM responses to save API costs:

```bash
./bin/llm_cache_manager.py
```

### 6. Validate Full System

Check that all components are configured and working:

```bash
./bin/validate_full_system.py
```

## Installation

```bash
python3 -m venv venv
source venv/bin/activate
pip install -e .
playwright install chromium
```

Always activate the virtual environment before running scripts:

```bash
source venv/bin/activate
```

## Project Structure

```
bin/              Main executable scripts
  scout.py          Song recommendation engine
  scraper.py        Web scraper with Spotify SSO
  reports.py        Interactive reporting tool
  login.py          Music League authentication
  monitor.py        Live scraping progress monitor
  setup_spotify.py  Spotify credential setup
  setup_anthropic.py Anthropic credential setup
  validate_*.py     Credential validation scripts
  llm_cache_manager.py  LLM cache management

src/music_league/  Core library (PEP 517 src layout)
  config.py           Paths and configuration
  ensemble_forecasting.py  Multi-model scoring
  cached_llm_client.py     Claude API with caching
  group_taste_profile.py   Genre/artist preference analysis
  voter_preferences.py     Individual voter profiling
  historical_patterns.py   Theme performance patterns
  forecasting.py           Core prediction engine
  lyrics_analysis.py       Lyrics-based analysis
  lyrics_discovery.py      Lyrics-based song discovery
  playlist_discovery.py    Spotify playlist mining
  dynamic_mainstream_detector.py  Popularity filtering
  genre_mapper.py          Genre similarity mapping
  spotify_utils.py         Spotify API helpers
  spotify_playlist_creator.py  Playlist generation
  nlp_text_processor.py    Comment NLP processing
  setup_db.py              Database schema management

data/              Database and cached data
  music_league.db    Main SQLite database
  audio_features.db  Spotify audio features
  session_state.json Authentication session
  genre_cache/       Cached artist genre data

debug/             Troubleshooting and ad-hoc scripts
reports/           Generated report outputs
```

## Configuration

Edit `src/music_league/config.py` to customize:

- `LEAGUE_FILTER` — filter string for league names (default: "Bard's Tale")
- `SCRAPE_ALL_LEAGUES` — set `True` to scrape all leagues
- `HEADLESS_MODE` — run browser headless (default: `False` for auth)
- `REQUEST_DELAY_MIN/MAX` — rate limiting between requests

## Database Schema

| Table | Contents |
|---|---|
| `leagues` | League id, title, timestamps |
| `rounds` | Round id, league reference, number, title, description |
| `songs` | Song id, round reference, title, artist, album, spotify_id, submitter, votes |
| `votes` | Song reference, voter, points (0-5), comment |
| `users` | Username, display name |

## API Dependencies

- **Anthropic API** — LLM theme analysis and song discovery (model: `claude-sonnet-4-5-20250929`) — **currently without credentials; see the warning at the top**
- **Spotify API** — Song search, audio features, playlist creation
- **Genius API** — Lyrics fetching (optional)

## Troubleshooting

**Session expired:** Delete `data/session_state.json` and re-run `./bin/login.py`.

**Missing data:** Check `data/scraper.log` for warnings. Re-scrape specific leagues with `./bin/scraper.py match "league name" --rescrape`.

**Browser issues:** Reinstall with `playwright install chromium`.

**Database issues:** Re-initialize with `python -c "from music_league.setup_db import *; create_tables()"`.
