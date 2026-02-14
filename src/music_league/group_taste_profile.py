"""
Group Taste Profile: Analyzes historical Music League data to build
a group-level taste profile for smarter song recommendations.

Computes genre performance, artist familiarity, discovery bonus,
and generates context text for LLM prompt injection.
"""

import json
import logging
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from dataclasses import dataclass, field

from music_league.setup_db import get_db_connection
from music_league.config import BASE_DIR

logger = logging.getLogger(__name__)

# Simple genre family mapping using keyword matching on Spotify genre tags.
# A tag matches a family if it contains any of the family's keywords.
# Order matters: more specific families should be checked first.
GENRE_FAMILIES = {
    'metal': ['metal', 'doom', 'thrash', 'death metal', 'black metal', 'djent'],
    'punk': ['punk', 'hardcore punk', 'post-punk', 'ska punk', 'emo', 'egg punk'],
    'folk': ['folk', 'singer-songwriter', 'americana', 'bluegrass', 'newgrass', 'traditional'],
    'country': ['country', 'honky tonk', 'outlaw country', 'texas country'],
    'electronic': ['electronic', 'house', 'techno', 'edm', 'ambient', 'trip hop',
                   'drum and bass', 'dubstep', 'trance', 'breakbeat', 'electro',
                   'downtempo', 'jungle', 'vaporwave'],
    'hip-hop': ['hip hop', 'rap', 'trap', 'g-funk', 'hyphy'],
    'r&b/soul': ['r&b', 'soul', 'funk', 'motown', 'neo soul', 'northern soul'],
    'jazz': ['jazz', 'swing', 'bebop', 'fusion', 'bop', 'nu jazz'],
    'classical': ['classical', 'orchestra', 'opera', 'symphony', 'chamber',
                  'minimalism', 'neoclassical', 'gregorian'],
    'new wave/synth': ['new wave', 'synthpop', 'synth-pop', 'darkwave', 'cold wave',
                       'synthwave', 'ebm', 'industrial'],
    'indie': ['indie rock', 'indie folk', 'indie pop', 'indie', 'lo-fi', 'jangle pop',
              'dream pop', 'shoegaze', 'noise rock', 'math rock', 'post-rock'],
    'pop': ['pop', 'bubblegum', 'dance pop', 'europop', 'art pop', 'baroque pop',
            'britpop', 'hyperpop', 'k-pop', 'j-pop'],
    'rock': ['rock', 'grunge', 'garage', 'surf', 'psychedelic', 'blues rock',
             'classic rock', 'hard rock', 'glam rock', 'arena rock', 'aor',
             'stoner rock', 'krautrock'],
}

# Discovery-related comment patterns
DISCOVERY_COMMENT_PATTERNS = [
    '%never heard%',
    '%new to me%',
    '%first time%',
    '%discovered%',
    "%didn't know%",
    '%why i play%',
    '%why we play%',
    '%great find%',
    '%great pick%',
    '%what a find%',
    '%never listened%',
    '%new artist%',
    '%new band%',
]


@dataclass
class ArtistProfile:
    name: str
    submission_count: int
    avg_score: float
    best_score: float
    distinct_submitters: int
    leagues_appeared_in: int
    genres: List[str] = field(default_factory=list)
    genre_families: List[str] = field(default_factory=list)


@dataclass
class GenrePerformance:
    genre_family: str
    avg_score: float
    song_count: int
    top_artists: List[str] = field(default_factory=list)


class GroupTasteProfile:
    """Computes and exposes group-level taste intelligence from historical data."""

    def __init__(self, genre_cache_path: Optional[str] = None, verbose: bool = False):
        self.conn = get_db_connection()
        self.verbose = verbose

        # Load genre cache
        if genre_cache_path is None:
            genre_cache_path = str(BASE_DIR / "data" / "genre_cache" / "artist_genres.json")
        self._genre_cache: Dict[str, List[str]] = {}
        try:
            with open(genre_cache_path, 'r') as f:
                self._genre_cache = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError) as e:
            logger.warning(f"Could not load genre cache: {e}")

        # Computed data
        self.artist_profiles: Dict[str, ArtistProfile] = {}
        self.all_submitted_artists: Set[str] = set()
        self.genre_performance: Dict[str, GenrePerformance] = {}
        self.novelty_bonus: float = 0.0
        self.discovery_comments: List[Dict] = []
        self.global_avg_score: float = 0.0
        self.total_songs: int = 0
        self.total_leagues: int = 0

        # Build the profile
        self._load_artist_data()
        self._compute_genre_performance()
        self._compute_novelty_bonus()
        self._load_discovery_comments()
        self._compute_global_stats()

        if self.verbose:
            logger.info(f"Group taste profile loaded: {len(self.artist_profiles)} artists, "
                        f"{len(self.genre_performance)} genre families")

    def _load_artist_data(self):
        """Load artist submission history and scores from the database."""
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT
                artist,
                COUNT(*) as submission_count,
                ROUND(AVG(final_score), 2) as avg_score,
                MAX(final_score) as best_score,
                COUNT(DISTINCT submitter) as distinct_submitters,
                COUNT(DISTINCT league_id) as leagues_appeared_in
            FROM songs
            WHERE final_score > 0
            GROUP BY LOWER(artist)
            ORDER BY submission_count DESC
        """)

        for row in cursor.fetchall():
            name = row['artist']
            name_lower = name.lower().strip()
            genres = self._genre_cache.get(name_lower, [])
            families = self._classify_genre_families(genres)

            profile = ArtistProfile(
                name=name,
                submission_count=row['submission_count'],
                avg_score=row['avg_score'],
                best_score=row['best_score'],
                distinct_submitters=row['distinct_submitters'],
                leagues_appeared_in=row['leagues_appeared_in'],
                genres=genres,
                genre_families=families,
            )
            self.artist_profiles[name_lower] = profile
            self.all_submitted_artists.add(name_lower)

        # Also capture artists with zero scores (they were submitted but got 0)
        cursor.execute("SELECT DISTINCT LOWER(artist) as artist_lower FROM songs")
        for row in cursor.fetchall():
            self.all_submitted_artists.add(row['artist_lower'].strip())

    def _classify_genre_families(self, genre_tags: List[str]) -> List[str]:
        """Map a list of Spotify genre tags to genre family names."""
        matched_families = set()
        for tag in genre_tags:
            tag_lower = tag.lower()
            for family, keywords in GENRE_FAMILIES.items():
                for keyword in keywords:
                    if keyword in tag_lower:
                        matched_families.add(family)
                        break
        return sorted(matched_families)

    def _compute_genre_performance(self):
        """Aggregate song scores by genre family."""
        # Build genre_family -> [scores] mapping
        family_scores: Dict[str, List[float]] = {}
        family_artists: Dict[str, Dict[str, float]] = {}  # family -> {artist: avg_score}

        for artist_lower, profile in self.artist_profiles.items():
            if not profile.genre_families:
                continue
            for family in profile.genre_families:
                if family not in family_scores:
                    family_scores[family] = []
                    family_artists[family] = {}
                # Weight by submission count
                family_scores[family].extend([profile.avg_score] * profile.submission_count)
                family_artists[family][profile.name] = profile.avg_score

        for family, scores in family_scores.items():
            if not scores:
                continue
            # Get top artists for this family
            artists_sorted = sorted(family_artists[family].items(),
                                    key=lambda x: x[1], reverse=True)
            top_artists = [a[0] for a in artists_sorted[:5]]

            self.genre_performance[family] = GenrePerformance(
                genre_family=family,
                avg_score=round(sum(scores) / len(scores), 2),
                song_count=len(scores),
                top_artists=top_artists,
            )

    def _compute_novelty_bonus(self):
        """Estimate the discovery bonus from voter behavior.

        Raw first-vs-repeat artist averages are misleading due to selection bias
        (bad one-time picks drag down the "first appearance" average). Instead, we
        measure discovery bonus from high-quality signals: vote comments that praise
        novelty, and the score premium of curated unknown artists that scored above
        the global average.
        """
        cursor = self.conn.cursor()

        # Count how many discovery-praising comments gave high scores
        conditions = " OR ".join("LOWER(v.comment) LIKE ?" for _ in DISCOVERY_COMMENT_PATTERNS)
        cursor.execute(f"""
            SELECT AVG(v.points) as avg_pts, COUNT(*) as cnt
            FROM votes v
            WHERE v.comment IS NOT NULL
            AND ({conditions})
        """, DISCOVERY_COMMENT_PATTERNS)
        row = cursor.fetchone()
        discovery_comment_avg = row['avg_pts'] if row['avg_pts'] else 0
        discovery_comment_count = row['cnt']

        # Compare: one-time artists that scored ABOVE average (i.e., quality picks)
        # vs multi-submission artists
        cursor.execute("""
            WITH artist_counts AS (
                SELECT LOWER(artist) as artist_lower, COUNT(*) as cnt, AVG(final_score) as avg_sc
                FROM songs WHERE final_score > 0
                GROUP BY LOWER(artist)
            )
            SELECT
                CASE WHEN ac.cnt = 1 THEN 'novel_quality' ELSE 'repeat' END as bucket,
                AVG(s.final_score) as avg_score
            FROM songs s
            JOIN artist_counts ac ON LOWER(s.artist) = ac.artist_lower
            WHERE s.final_score > 0
            AND (ac.cnt > 1 OR s.final_score >= ?)
            GROUP BY bucket
        """, (self.global_avg_score,))

        novel_quality_avg = 0
        repeat_avg = 0
        for row in cursor.fetchall():
            if row['bucket'] == 'novel_quality':
                novel_quality_avg = row['avg_score']
            else:
                repeat_avg = row['avg_score']

        # The discovery bonus is: when a NEW artist is a quality pick, it scores
        # this much above the repeat-artist average
        self.novelty_bonus = round(novel_quality_avg - repeat_avg, 2) if novel_quality_avg else 0.0

        if self.verbose:
            logger.info(f"Discovery bonus (quality novel vs repeat): {self.novelty_bonus:+.2f} "
                        f"(discovery comments: {discovery_comment_count} averaging {discovery_comment_avg:.1f}pts)")

    def _load_discovery_comments(self):
        """Find vote comments that praise musical discovery."""
        cursor = self.conn.cursor()

        # Build LIKE conditions for discovery patterns using parameterized queries
        conditions = " OR ".join("LOWER(v.comment) LIKE ?" for _ in DISCOVERY_COMMENT_PATTERNS)
        query = f"""
            SELECT
                v.comment, s.title, s.artist, v.points, v.voter
            FROM votes v
            JOIN songs s ON v.song_id = s.id
            WHERE v.comment IS NOT NULL
            AND LENGTH(v.comment) > 10
            AND v.points >= 3
            AND ({conditions})
            ORDER BY v.points DESC
            LIMIT 20
        """
        cursor.execute(query, DISCOVERY_COMMENT_PATTERNS)
        self.discovery_comments = [
            {
                'comment': row['comment'],
                'title': row['title'],
                'artist': row['artist'],
                'points': row['points'],
                'voter': row['voter'],
            }
            for row in cursor.fetchall()
        ]

    def _compute_global_stats(self):
        """Compute global statistics."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT AVG(final_score) as avg, COUNT(*) as cnt FROM songs WHERE final_score > 0")
        row = cursor.fetchone()
        self.global_avg_score = round(row['avg'], 2) if row['avg'] else 0
        self.total_songs = row['cnt']

        cursor.execute("SELECT COUNT(*) as cnt FROM leagues")
        self.total_leagues = cursor.fetchone()['cnt']

    # ---- Public Scoring Methods ----

    def get_discovery_bonus(self, artist: str) -> float:
        """Return a score adjustment based on artist novelty.

        The discovery bonus reflects the group's demonstrated appetite for new music.
        Vote comments show high enthusiasm for unknown artists, but raw statistics
        are confounded by bad one-off picks. We apply a moderate bonus for genuinely
        novel artists and mild penalties for overexposed ones.

        Returns:
            -0.06 to +0.06 float adjustment to add to the song's score.
        """
        artist_lower = artist.lower().strip()
        profile = self.artist_profiles.get(artist_lower)

        if profile is None:
            # Never submitted — discovery bonus (the group rewards finding new music)
            return 0.06

        if profile.submission_count == 1 and profile.avg_score >= self.global_avg_score:
            # Submitted once with good score — still relatively fresh
            return 0.02
        elif profile.submission_count == 1:
            # Submitted once with poor score — neutral
            return 0.0
        elif profile.submission_count <= 3:
            # Known quantity — neutral
            return 0.0
        elif profile.submission_count <= 6:
            # Getting overexposed
            return -0.02
        else:
            # Heavily overexposed
            if profile.avg_score < self.global_avg_score - 1:
                return -0.06  # Overexposed AND low-scoring
            return -0.03  # Overexposed but still liked

    def get_genre_performance_weight(self, artist: str) -> float:
        """Return a score adjustment based on how well the artist's genres
        perform historically in this league.

        Returns:
            -0.05 to +0.05 float adjustment.
        """
        artist_lower = artist.lower().strip()

        # Try to get genres from our artist profiles first, then genre cache
        profile = self.artist_profiles.get(artist_lower)
        if profile and profile.genre_families:
            families = profile.genre_families
        else:
            # Check genre cache directly for artists not in the DB
            genres = self._genre_cache.get(artist_lower, [])
            families = self._classify_genre_families(genres)

        if not families:
            return 0.0  # No genre data — neutral

        # Average the genre family scores for this artist's families
        family_scores = []
        for family in families:
            gp = self.genre_performance.get(family)
            if gp and gp.song_count >= 5:  # Minimum sample size
                family_scores.append(gp.avg_score)

        if not family_scores:
            return 0.0

        avg_family_score = sum(family_scores) / len(family_scores)
        # Normalize to a -0.05 to +0.05 range centered on global average
        delta = avg_family_score - self.global_avg_score
        # Scale: 1 point above global avg → +0.03, 2+ points → +0.05
        weight = max(-0.05, min(0.05, delta * 0.025))
        return round(weight, 4)

    def get_artist_familiarity(self, artist: str) -> Dict:
        """Return detailed familiarity information for an artist."""
        artist_lower = artist.lower().strip()
        profile = self.artist_profiles.get(artist_lower)

        if profile is None:
            return {
                'is_novel': True,
                'submission_count': 0,
                'avg_score': 0.0,
                'risk_level': 'fresh_discovery',
            }

        if profile.avg_score >= self.global_avg_score + 2 and profile.submission_count >= 3:
            risk = 'beloved'
        elif profile.avg_score >= self.global_avg_score and profile.submission_count <= 3:
            risk = 'proven_winner'
        elif profile.submission_count >= 8:
            risk = 'overexposed'
        elif profile.avg_score < self.global_avg_score - 2:
            risk = 'historically_poor'
        else:
            risk = 'neutral'

        return {
            'is_novel': False,
            'submission_count': profile.submission_count,
            'avg_score': profile.avg_score,
            'risk_level': risk,
        }

    # ---- LLM Context Generation ----

    def generate_llm_context(self) -> str:
        """Generate a formatted text block for injection into LLM discovery prompts."""
        lines = []
        lines.append(f"GROUP TASTE PROFILE (from {self.total_songs} songs across {self.total_leagues} leagues):")
        lines.append("")

        # Top genres
        sorted_genres = sorted(
            [g for g in self.genre_performance.values() if g.song_count >= 5],
            key=lambda g: g.avg_score, reverse=True
        )
        if sorted_genres:
            lines.append("GENRES THAT SCORE WELL:")
            for g in sorted_genres[:5]:
                top = ', '.join(g.top_artists[:3])
                lines.append(f"  - {g.genre_family}: {g.avg_score:.1f} avg ({g.song_count} songs) "
                             f"-- top: {top}")

            lines.append("")
            lines.append("GENRES THAT SCORE POORLY:")
            for g in sorted_genres[-3:]:
                lines.append(f"  - {g.genre_family}: {g.avg_score:.1f} avg ({g.song_count} songs)")

        lines.append("")

        # Beloved artists
        beloved = sorted(
            [p for p in self.artist_profiles.values()
             if p.submission_count >= 3 and p.avg_score >= self.global_avg_score + 2],
            key=lambda p: p.avg_score, reverse=True
        )[:8]
        if beloved:
            lines.append("ARTISTS THIS GROUP LOVES (high avg scores, 3+ appearances):")
            artists_str = ', '.join(f"{a.name} ({a.avg_score:.1f} avg)" for a in beloved)
            lines.append(f"  {artists_str}")
            lines.append("")

        # Artists to avoid
        poor = sorted(
            [p for p in self.artist_profiles.values()
             if p.submission_count >= 5 and p.avg_score < self.global_avg_score - 1],
            key=lambda p: p.avg_score
        )[:5]
        overexposed = sorted(
            [p for p in self.artist_profiles.values() if p.submission_count >= 10],
            key=lambda p: p.submission_count, reverse=True
        )[:5]
        avoid_set = set()
        avoid_lines = []
        for a in poor:
            avoid_set.add(a.name)
            avoid_lines.append(f"  - {a.name}: {a.avg_score:.1f} avg over {a.submission_count} submissions")
        for a in overexposed:
            if a.name not in avoid_set:
                avoid_lines.append(f"  - {a.name}: {a.submission_count} submissions, {a.avg_score:.1f} avg (overexposed)")
        if avoid_lines:
            lines.append("ARTISTS TO AVOID (low-scoring or overexposed):")
            lines.extend(avoid_lines)
            lines.append("")

        # Discovery bonus
        lines.append("DISCOVERY VALUE: This group actively rewards musical discovery.")
        if self.discovery_comments:
            lines.append("Voters reward discovery -- sample high-scoring comments:")
            for c in self.discovery_comments[:3]:
                comment_preview = c['comment'][:100]
                lines.append(f'  - "{comment_preview}" ({c["points"]}pts for {c["artist"]})')
        lines.append("")

        # Key constraints
        lines.append(f"This group has heard {len(self.all_submitted_artists)} distinct artists over "
                     f"{self.total_leagues} leagues.")
        lines.append("Prioritize artists NOT in this group's history for maximum discovery impact.")

        return '\n'.join(lines)

    # ---- Display ----

    def display_full_profile(self):
        """Print a detailed taste profile report to stdout."""
        print(f"\n{'='*60}")
        print(f"  GROUP TASTE PROFILE")
        print(f"  {self.total_songs} songs | {self.total_leagues} leagues | "
              f"{len(self.all_submitted_artists)} distinct artists")
        print(f"  Global avg score: {self.global_avg_score}")
        print(f"{'='*60}")

        # Genre performance
        sorted_genres = sorted(
            [g for g in self.genre_performance.values() if g.song_count >= 5],
            key=lambda g: g.avg_score, reverse=True
        )
        if sorted_genres:
            print(f"\n  GENRE PERFORMANCE RANKING:")
            print(f"  {'Genre':<20} {'Avg Score':>10} {'Songs':>8}  Top Artists")
            print(f"  {'-'*70}")
            for g in sorted_genres:
                top = ', '.join(g.top_artists[:3])
                print(f"  {g.genre_family:<20} {g.avg_score:>10.2f} {g.song_count:>8}  {top}")

        # Beloved artists
        beloved = sorted(
            [p for p in self.artist_profiles.values()
             if p.submission_count >= 3 and p.avg_score >= self.global_avg_score + 2],
            key=lambda p: p.avg_score, reverse=True
        )[:10]
        if beloved:
            print(f"\n  BELOVED ARTISTS (3+ submissions, score >= {self.global_avg_score + 2:.0f}):")
            for a in beloved:
                genres_str = ', '.join(a.genre_families[:3]) if a.genre_families else 'unknown'
                print(f"    {a.name:<30} {a.avg_score:>6.1f} avg | {a.submission_count} submissions | {genres_str}")

        # Overexposed artists
        overexposed = sorted(
            [p for p in self.artist_profiles.values() if p.submission_count >= 8],
            key=lambda p: p.submission_count, reverse=True
        )[:10]
        if overexposed:
            print(f"\n  MOST SUBMITTED ARTISTS:")
            for a in overexposed:
                print(f"    {a.name:<30} {a.submission_count:>3} submissions | {a.avg_score:.1f} avg")

        # Low-scoring artists
        poor = sorted(
            [p for p in self.artist_profiles.values()
             if p.submission_count >= 3 and p.avg_score < self.global_avg_score - 2],
            key=lambda p: p.avg_score
        )[:10]
        if poor:
            print(f"\n  LOW-SCORING ARTISTS (3+ submissions, score < {self.global_avg_score - 2:.0f}):")
            for a in poor:
                print(f"    {a.name:<30} {a.avg_score:>6.1f} avg | {a.submission_count} submissions")

        # Discovery value
        print(f"\n  DISCOVERY VALUE:")
        print(f"  This group rewards musical discovery (see comments below).")
        print(f"  Score adjustment: +0.06 for novel artists, -0.03 to -0.06 for overexposed")

        # Discovery comments
        if self.discovery_comments:
            print(f"\n  SAMPLE DISCOVERY-PRAISING COMMENTS:")
            for c in self.discovery_comments[:5]:
                comment_preview = c['comment'][:80]
                print(f'    [{c["points"]}pts] "{comment_preview}..." - {c["voter"]} on {c["artist"]}')

        print(f"\n{'='*60}\n")

    def stats_summary(self) -> str:
        """Return a brief one-line summary."""
        genre_count = len([g for g in self.genre_performance.values() if g.song_count >= 5])
        return (f"{len(self.all_submitted_artists)} artists, {genre_count} genre families, "
                f"novelty bonus {self.novelty_bonus:+.2f}")

    def close(self):
        """Clean up database connection."""
        if self.conn:
            self.conn.close()
