# Music League Data Scraper & Preference Predictor

## Project Overview
This project creates an intelligent music selection system for competitive Music Leagues, where participants submit songs matching themes and vote on each other's submissions (0-5 points per song, 10 total votes per person). The system will learn from historical data to predict which songs will score highly based on voter preferences and comments.

### Key Objectives
1. **Data Collection**: Scrape and archive all 30 "Bard's Tale" Music Leagues from musicleague.com (complete)
2. **Preference Analysis**: Use NLP on comments and voting patterns to understand individual voter preferences (complete)
3. **Song Selection**: Build a predictive model to select optimal Spotify songs for future themes (active)

## Current Status
- **Data Collection**: Complete — 30 leagues, 1951 songs, 18528 votes scraped and stored in SQLite
- **Preference Analysis**: NLP pipeline implemented for comment analysis, voter similarity, and preference clustering
- **Song Recommendation**: Scout engine (`bin/scout.py`) provides automated theme-based song discovery with ensemble scoring, group taste intelligence, and Spotify integration

## Architecture Decisions

### Data Storage: SQLite
- Chosen for relational data integrity and query flexibility
- Enables complex analytical queries for pattern recognition
- Portable and requires no server setup
- Easy migration path to PostgreSQL if needed

### Scraping Strategy
- Uses Selenium/Playwright for dynamic content handling
- Implements scroll-based content loading for complete data capture
- Handles Spotify SSO authentication flow
- Respects rate limits and implements retry logic

## Technical Components

### 1. Authentication Module
- Handles Spotify SSO login flow at https://app.musicleague.com/login/
- Options: Interactive browser window, credential storage, or cookie reuse
- Maintains session for authenticated scraping

### 2. League Scraper
- Starts at https://app.musicleague.com/completed/
- Identifies all "Bard's Tale" leagues (30 total, BT1-BT30)
- Extracts league metadata and URLs
- Skips already-scraped leagues for incremental updates

### 3. Data Extraction Pipeline
For each league:
- **League Level**: Title, ID, participants
- **Round Level**: Number, title, description, theme
- **Song Level**: Title, artist, album, submitter, submission comments
- **Vote Level**: Voter, points (0-5), comment

### 4. Database Schema

```sql
leagues (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  created_at TIMESTAMP
)

rounds (
  id TEXT PRIMARY KEY,
  league_id TEXT REFERENCES leagues(id),
  round_number INTEGER,
  title TEXT,
  description TEXT
)

songs (
  id TEXT PRIMARY KEY,
  round_id TEXT REFERENCES rounds(id),
  title TEXT,
  artist TEXT,
  album TEXT,
  spotify_id TEXT,
  submitter_user TEXT,
  submission_comment TEXT,
  total_votes INTEGER,
  num_voters INTEGER
)

votes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  song_id TEXT REFERENCES songs(id),
  voter_user TEXT,
  points INTEGER CHECK (points >= 0 AND points <= 5),
  comment TEXT
)

users (
  username TEXT PRIMARY KEY,
  display_name TEXT
)
```

### 5. Reporting Module
- All songs submitted across leagues
- Distinct songs with submission counts
- Top performing songs by vote total
- Bottom performing songs
- User preference profiles

## Implemented Features

### Preference Analysis (Milestone 2)
- NLP processing of vote comments via `nlp_text_processor.py`
- Voter preference profiling via `voter_preferences.py`
- Theme-based performance patterns via `historical_patterns.py`
- Group taste intelligence via `group_taste_profile.py`

### Predictive Model & Recommendation Engine (Milestone 3)
- Ensemble forecasting with multiple scoring models (`ensemble_forecasting.py`)
- LLM-based theme analysis using Claude API (`cached_llm_client.py`)
- Integration with Spotify API for candidate song discovery
- Scout recommendation engine (`bin/scout.py`) with 9+ discovery strategies
- Group taste profiling: genre performance, discovery bonus, artist familiarity
- Theme compliance verification for structural themes
- Mainstream detection and filtering (`dynamic_mainstream_detector.py`)
- Lyrics-based discovery and analysis (`lyrics_analysis.py`, `lyrics_discovery.py`)

## Implementation Notes

### Dynamic Content Handling
- Music League uses lazy loading for league tiles
- Implement scroll-to-bottom detection
- Wait for XHR requests to complete
- Verify data completeness with expected counts

### Error Handling
- Retry failed requests with exponential backoff
- Log all scraping attempts for debugging
- Checkpoint progress to resume interrupted scrapes
- Validate data integrity post-scrape

### Performance Considerations
- Implement concurrent scraping where possible
- Cache authentication tokens
- Batch database insertions
- Monitor rate limits to avoid blocking

## Development Guidelines

### Project Structure
- **bin/**: Main executable scripts (scout.py, scraper.py, reports.py, setup tools)
- **src/music_league/**: Core library modules (PEP 517 src layout, installed via `pip install -e .`)
- **debug/**: Troubleshooting, testing, and ad-hoc analysis scripts
- **reports/**: Generated reports and analytical outputs
- **data/**: Raw data files, database files, genre cache, and scraped content
- **venv/**: Python virtual environment

### Database Locations
All databases are stored in the `data/` directory:
- **music_league.db**: Main database containing all scraped Music League data (leagues, rounds, songs, votes)
- **audio_features.db**: Spotify audio features database for song analysis
- **session_state.json**: Authentication session state for the scraper

Note: The `src/music_league/config.py` file manages all database paths with `BASE_DIR` pointing to the project root.

### Code Organization Rules

#### bin/ Directory - Main Executables
Place scripts that users run directly:
- Primary applications (scout.py, scraper.py, reports.py)
- Setup and authentication tools (setup_*.py, login.py, validate_*.py)
- Utility scripts supporting main workflows

#### src/music_league/ Directory - Library Modules
Place reusable code modules (PEP 517 src layout):
- Core algorithms and data processing (forecasting.py, nlp_text_processor.py)
- Database and configuration utilities (setup_db.py, config.py)
- Integration libraries (spotify_playlist_creator.py, spotify_utils.py)
- Analysis engines (lyrics_analysis.py, ensemble_forecasting.py)
- Group intelligence (group_taste_profile.py, voter_preferences.py)
- LLM integration (cached_llm_client.py, llm_cache.py)

#### debug/ Directory Usage
When creating scripts for:
- Debugging specific issues (e.g., `debug_spotify.py`)
- One-time analysis tasks (e.g., `analyze_bt26_voters.py`)
- Testing specific functionality (e.g., `test_vote_parsing.py`)
- Temporary troubleshooting (e.g., `debug_spotipy_url.py`)

**ALWAYS create them in the `debug/` directory** to keep the root clean and organized.

### Reports Directory Usage
When generating reports and analyses:
- Voter similarity analyses (e.g., `BT26_VOTER_SIMILARITY_ANALYSIS.txt`)
- Theme prediction results (e.g., `food_theme_results.md`)
- Historical pattern insights (e.g., `RECENT_LEAGUES_INSIGHTS.txt`)
- Scout recommendation outputs
- One-time research findings

**ALWAYS save them in the `reports/` directory** to organize all analytical outputs separately from core documentation.

### CLAUDE.md Maintenance
**IMPORTANT**: Whenever CLAUDE.md is modified, the assistant must immediately re-read the entire file to incorporate any new instructions or guidelines. This ensures all subsequent actions follow the latest project guidelines.

## Success Metrics
- Complete data capture from all 30 Bard's Tale leagues (achieved)
- Zero data loss or corruption (achieved)
- Ability to generate all specified reports (achieved)
- Automated song recommendation engine with group taste intelligence (achieved)

## API Dependencies
- **Anthropic API**: LLM-based theme analysis and song discovery (model: `claude-sonnet-4-5-20250929`)
- **Spotify API**: Song search, audio features, playlist creation
- **Genius API**: Lyrics fetching for lyrical analysis (optional)