#!/usr/bin/env python3
"""
Scout: Music League Song Recommendation Engine

Automatically discovers and recommends candidate songs for any theme
using historical data, LLM analysis, and predictive scoring.
"""

import argparse
import sys
import json
import csv
import logging
import math
import re
import time
import traceback
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import asdict

from music_league.forecasting import MusicForecaster, SongMatch
from music_league.setup_db import get_db_connection
from music_league.preference_forecaster import GroupPreferenceForecaster
from music_league.ensemble_forecasting import EnsembleForecaster
from music_league.lyrics_discovery import LyricsDiscoveryEngine
from music_league.playlist_discovery import SpotifyPlaylistDiscovery
from music_league.candidate_verification_nlp import NLPCandidateVerifier
from music_league.scout_nlp_integration import ScoutNLPAnalyzer
from music_league.spotify_playlist_creator import SpotifyPlaylistCreator
from music_league.cached_llm_client import CachedAnthropicClient
from music_league.genre_mapper import GenreMapper
from music_league.mainstream_detector import MainstreamDetector
from music_league.dynamic_mainstream_detector import DynamicMainstreamDetector
from music_league.group_taste_profile import GroupTasteProfile

logger = logging.getLogger(__name__)

class SongScout:
    """Intelligent song discovery and recommendation system"""
    
    def __init__(self, verbose: bool = False, enable_historical_patterns: bool = False, 
                 enable_lyrics_discovery: bool = True, enable_playlist_discovery: bool = True, 
                 use_nlp_processing: bool = True):
        self.forecaster = MusicForecaster(verbose=verbose)
        self.conn = get_db_connection()
        self.verbose = verbose
        self.cached_client = CachedAnthropicClient(verbose=verbose)
        self.preference_forecaster = None
        self.group_forecast = None
        self.ensemble_forecaster = None
        self.use_nlp_processing = use_nlp_processing
        self.lyrics_discovery = None
        self.playlist_discovery = None
        self.candidate_verifier = None
        self.nlp_analyzer = None
        
        # Initialize genre mapper for intelligent genre filtering
        try:
            self.genre_mapper = GenreMapper(verbose=verbose)
            if self.verbose:
                print("🎸 Genre mapper initialized for intelligent filtering")
        except Exception as e:
            if self.verbose:
                print(f"⚠️  Genre mapper initialization failed: {e}")
            self.genre_mapper = None
        
        # Initialize group taste profile for scoring adjustments and LLM context
        self.taste_profile = None
        try:
            self.taste_profile = GroupTasteProfile(verbose=verbose)
            if self.verbose:
                print(f"📊 Group taste profile loaded: {self.taste_profile.stats_summary()}")
        except Exception as e:
            if self.verbose:
                print(f"⚠️  Group taste profile initialization failed: {e}")

        # Initialize dynamic mainstream detector (will be set up after playlist discovery)
        self.mainstream_detector = None
        self.dynamic_detector = None
        
        
        # Initialize historical pattern analysis if requested
        if enable_historical_patterns:
            if self.verbose:
                print("📊 Initializing historical pattern analysis...")
            try:
                self.preference_forecaster = GroupPreferenceForecaster()
                self.preference_forecaster.calculate_voter_influence_scores()
                self.preference_forecaster.build_turnover_impact_model()
                
                # Get current group forecast
                self.group_forecast = self.preference_forecaster.predict_preference_shift()
                
                if self.verbose:
                    tendency = 'conservative' if self.group_forecast['predicted_generosity_shift'] < -0.1 else 'generous' if self.group_forecast['predicted_generosity_shift'] > 0.1 else 'balanced'
                    print(f"   ✅ Historical patterns loaded - Group tendency: {tendency}")
                    print(f"   📈 Confidence: {self.group_forecast['confidence']:.1%}")
            except Exception as e:
                if self.verbose:
                    print(f"   ❌ Historical pattern initialization failed: {e}")
                self.preference_forecaster = None
        
        # Initialize ensemble models (always enabled)
        if True:
            if self.verbose:
                print("🤖 Initializing ensemble prediction models...")
            try:
                self.ensemble_forecaster = EnsembleForecaster()
                if self.verbose:
                    print(f"   ✅ Ensemble models initialized")
                    if enable_historical_patterns:
                        print(f"   🎯 Will attempt ensemble training with historical data")
            except Exception as e:
                if self.verbose:
                    print(f"   ❌ Ensemble model initialization failed: {e}")
                self.ensemble_forecaster = None
        
        # Initialize lyrics-based discovery if requested
        if enable_lyrics_discovery:
            if self.verbose:
                print("🎵 Initializing lyrics-based discovery...")
            try:
                self.lyrics_discovery = LyricsDiscoveryEngine(enable_scraping=True)
                if self.verbose:
                    print(f"   ✅ Lyrics discovery initialized")
            except Exception as e:
                if self.verbose:
                    print(f"   ❌ Lyrics discovery initialization failed: {e}")
                self.lyrics_discovery = None
        
        # Initialize playlist-based discovery if requested
        if enable_playlist_discovery:
            if self.verbose:
                print("📋 Initializing playlist-based discovery...")
            try:
                self.playlist_discovery = SpotifyPlaylistDiscovery()
                if self.verbose:
                    print(f"   ✅ Playlist discovery initialized")
                
                # Initialize mainstream detectors with Spotify client
                try:
                    # Try dynamic detector first (uses live Spotify data)
                    if self.playlist_discovery and hasattr(self.playlist_discovery, 'spotify'):
                        self.dynamic_detector = DynamicMainstreamDetector(
                            spotify_client=self.playlist_discovery.spotify
                        )
                        if self.verbose:
                            print("   📊 Dynamic mainstream detector initialized (using Spotify data)")
                    
                    # Also initialize static detector as fallback
                    self.mainstream_detector = MainstreamDetector(
                        spotify_client=self.playlist_discovery.spotify if self.playlist_discovery else None
                    )
                    if self.verbose and not self.dynamic_detector:
                        print("   🚫 Static mainstream detector initialized (fallback)")
                except Exception as detector_error:
                    if self.verbose:
                        print(f"   ⚠️  Mainstream detector initialization failed: {detector_error}")
                    self.mainstream_detector = None
                    self.dynamic_detector = None
                    
            except Exception as e:
                if self.verbose:
                    print(f"   ❌ Playlist discovery initialization failed: {e}")
                self.playlist_discovery = None
        
        # Initialize candidate verification (always enabled for quality control)
        if self.verbose:
            verification_type = "NLP-based" if use_nlp_processing else "legacy regex"
            print(f"🔍 Initializing {verification_type} candidate verification system...")
        try:
            if use_nlp_processing:
                self.candidate_verifier = NLPCandidateVerifier()
                self.nlp_analyzer = ScoutNLPAnalyzer()
            else:
                # Fallback to old system if NLP disabled
                from candidate_verification import CandidateVerifier
                self.candidate_verifier = CandidateVerifier()
            
            if self.verbose:
                system_type = "NLP" if use_nlp_processing else "legacy"
                print(f"   ✅ {system_type} candidate verification initialized")
        except Exception as e:
            if self.verbose:
                print(f"   ❌ Candidate verification initialization failed: {e}")
                if use_nlp_processing:
                    print("   🔄 Falling back to legacy verification...")
                    try:
                        from candidate_verification import CandidateVerifier
                        self.candidate_verifier = CandidateVerifier()
                        self.use_nlp_processing = False
                        if self.verbose:
                            print("   ✅ Legacy verification initialized as fallback")
                    except Exception as fallback_error:
                        if self.verbose:
                            print(f"   ❌ Fallback also failed: {fallback_error}")
            self.candidate_verifier = None
        
        # Song discovery databases
        self.genre_keywords = {
            'rock': ['rock', 'guitar', 'electric', 'heavy', 'metal', 'punk', 'grunge'],
            'pop': ['pop', 'hit', 'chart', 'radio', 'mainstream', 'catchy'],
            'country': ['country', 'rural', 'farm', 'truck', 'cowboy', 'honky', 'nashville'],
            'hip-hop': ['rap', 'hip', 'hop', 'urban', 'street', 'crew', 'mc'],
            'electronic': ['electronic', 'synth', 'digital', 'techno', 'house', 'edm'],
            'folk': ['folk', 'acoustic', 'traditional', 'storytelling', 'roots'],
            'jazz': ['jazz', 'swing', 'blues', 'improvisation', 'brass'],
            'classical': ['classical', 'symphony', 'orchestra', 'opera', 'chamber']
        }
        
        # Era-based artist pools
        self.era_artists = {
            '60s': ['The Beatles', 'The Rolling Stones', 'Bob Dylan', 'The Beach Boys', 'Aretha Franklin'],
            '70s': ['Led Zeppelin', 'Queen', 'Pink Floyd', 'Fleetwood Mac', 'David Bowie'],
            '80s': ['Madonna', 'Prince', 'Michael Jackson', 'U2', 'Duran Duran'],
            '90s': ['Nirvana', 'Red Hot Chili Peppers', 'Radiohead', 'Alanis Morissette', 'Pearl Jam'],
            '00s': ['Coldplay', 'The White Stripes', 'OutKast', 'Green Day', 'Eminem'],
            '10s': ['Taylor Swift', 'Ed Sheeran', 'Adele', 'Kanye West', 'Arcade Fire'],
            '20s': ['Billie Eilish', 'Harry Styles', 'Dua Lipa', 'The Weeknd', 'Olivia Rodrigo']
        }
        
        # Extremely popular/mainstream songs to exclude when --exclude-mainstream is used
        # These are mega-hits that everyone knows and likely to be submitted by multiple people
        self.mainstream_songs = {
            # All-time mega hits
            ('bohemian rhapsody', 'queen'),
            ('stairway to heaven', 'led zeppelin'),
            ('imagine', 'john lennon'),
            ('like a rolling stone', 'bob dylan'),
            ('smells like teen spirit', 'nirvana'),
            ('billie jean', 'michael jackson'),
            ('hey jude', 'the beatles'),
            ('hotel california', 'eagles'),
            ('sweet child o\' mine', 'guns n\' roses'),
            ('don\'t stop believin\'', 'journey'),
            
            # Modern streaming giants (1B+ streams)
            ('shape of you', 'ed sheeran'),
            ('blinding lights', 'the weeknd'),
            ('someone like you', 'adele'),
            ('uptown funk', 'mark ronson'),
            ('thinking out loud', 'ed sheeran'),
            ('perfect', 'ed sheeran'),
            ('bad guy', 'billie eilish'),
            ('watermelon sugar', 'harry styles'),
            ('drivers license', 'olivia rodrigo'),
            ('good 4 u', 'olivia rodrigo'),
            ('levitating', 'dua lipa'),
            ('as it was', 'harry styles'),
            ('heat waves', 'glass animals'),
            ('stay', 'the kid laroi'),
            ('industry baby', 'lil nas x'),
            ('flowers', 'miley cyrus'),
            ('anti-hero', 'taylor swift'),
            ('unholy', 'sam smith'),
            
            # Classic rock radio staples
            ('don\'t stop me now', 'queen'),
            ('we will rock you', 'queen'),
            ('back in black', 'ac/dc'),
            ('thunderstruck', 'ac/dc'),
            ('sweet caroline', 'neil diamond'),
            ('livin\' on a prayer', 'bon jovi'),
            ('mr. brightside', 'the killers'),
            ('use somebody', 'kings of leon'),
            
            # Top 40 essentials that appear on every list
            ('rolling in the deep', 'adele'),
            ('hello', 'adele'),
            ('shake it off', 'taylor swift'),
            ('blank space', 'taylor swift'),
            ('happy', 'pharrell williams'),
            ('can\'t stop the feeling!', 'justin timberlake'),
            ('closer', 'the chainsmokers'),
            ('despacito', 'luis fonsi'),
            ('old town road', 'lil nas x'),
            ('sunflower', 'post malone'),
            
            # Wedding/party classics
            ('i wanna dance with somebody', 'whitney houston'),
            ('dancing queen', 'abba'),
            ('mr. blue sky', 'electric light orchestra'),
            ('september', 'earth, wind & fire'),
            ('i want it that way', 'backstreet boys'),
            ('everybody', 'backstreet boys'),
            ('since u been gone', 'kelly clarkson'),
            ('i will survive', 'gloria gaynor'),
            ('respect', 'aretha franklin'),
            ('what\'s up?', '4 non blondes')
        }
        
        # Extremely mainstream artists whose biggest hits should be avoided
        self.mainstream_artists = {
            'taylor swift', 'ed sheeran', 'adele', 'drake', 'justin bieber',
            'ariana grande', 'billie eilish', 'post malone', 'the weeknd',
            'dua lipa', 'harry styles', 'olivia rodrigo', 'bad bunny'
        }
        
        # Common theme patterns and associated keywords
        self.theme_patterns = {
            'color': ['red', 'blue', 'green', 'yellow', 'black', 'white', 'purple', 'pink'],
            'emotion': ['love', 'sad', 'happy', 'angry', 'lonely', 'crazy', 'wild', 'calm'],
            'time': ['night', 'day', 'morning', 'evening', 'summer', 'winter', 'spring', 'fall'],
            'place': ['city', 'country', 'home', 'road', 'street', 'town', 'california', 'new york'],
            'action': ['dance', 'run', 'walk', 'drive', 'fly', 'sing', 'play', 'work'],
            'body': ['heart', 'eyes', 'hands', 'face', 'body', 'soul', 'mind', 'skin'],
            'nature': ['rain', 'sun', 'moon', 'stars', 'ocean', 'mountain', 'river', 'fire']
        }

    def discover_candidates(self, theme: str, description: str = "", 
                          era: Optional[str] = None, genre: Optional[str] = None,
                          genre_distance: float = 0.3,
                          exclude_mainstream: bool = False,
                          target_count: int = 50) -> List[Dict[str, Any]]:
        """Discover candidate songs using multiple strategies"""
        
        if self.verbose:
            print(f"🔍 Discovering candidates for theme: '{theme}'")
        
        candidates = []
        seen_songs = set()  # Track (title, artist) pairs to avoid duplicates
        
        # Strategy 1: Historical analysis
        historical_candidates = self._find_historical_matches(theme, description)
        candidates.extend(self._dedupe_candidates(historical_candidates, seen_songs))
        
        # Strategy 2: Keyword-based discovery
        keyword_candidates = self._discover_by_keywords(theme, description, era, genre)
        candidates.extend(self._dedupe_candidates(keyword_candidates, seen_songs))
        
        # Strategy 3: Genre-focused discovery
        if genre:
            genre_candidates = self._discover_by_genre(genre, theme, era)
            candidates.extend(self._dedupe_candidates(genre_candidates, seen_songs))
        
        # Strategy 4: Era-focused discovery
        if era:
            era_candidates = self._discover_by_era(era, theme)
            candidates.extend(self._dedupe_candidates(era_candidates, seen_songs))
        
        # Strategy 5: LLM-powered thematic discovery (NEW!)
        llm_candidates = self._discover_via_llm_knowledge(theme, description, target_count // 3)
        candidates.extend(self._dedupe_candidates(llm_candidates, seen_songs))
        
        # Strategy 6: Spotify search (if available)
        if self.forecaster.spotify:
            spotify_candidates = self._discover_via_spotify(theme, description, target_count // 4)
            candidates.extend(self._dedupe_candidates(spotify_candidates, seen_songs))
        
        # Strategy 7: Theme pattern matching
        pattern_candidates = self._discover_by_patterns(theme, description)
        candidates.extend(self._dedupe_candidates(pattern_candidates, seen_songs))
        
        # Strategy 8: Lyrics-based discovery
        if self.lyrics_discovery:
            lyrics_candidates = self._discover_via_lyrics(theme, description, target_count // 4)
            candidates.extend(self._dedupe_candidates(lyrics_candidates, seen_songs))
        
        # Strategy 9: Playlist-based discovery (NEW!)
        if self.playlist_discovery:
            playlist_candidates = self._discover_via_playlists(theme, description, target_count // 3,
                                                             exclude_mainstream, era, genre)
            candidates.extend(self._dedupe_candidates(playlist_candidates, seen_songs))
        
        # Apply mainstream filtering if requested
        if exclude_mainstream:
            pre_filter_count = len(candidates)
            candidates = self._filter_mainstream_songs(candidates)
            if self.verbose:
                filtered_count = pre_filter_count - len(candidates)
                print(f"   Filtered out {filtered_count} mainstream songs")
        
        # Apply genre filtering if requested
        if genre and self.genre_mapper:
            pre_filter_count = len(candidates)
            filtered_candidates = []
            rejected_by_genre = []
            
            for candidate in candidates:
                artist = candidate.get('artist', '')
                if artist and self.genre_mapper.matches_genre(artist, genre, max_distance=genre_distance):
                    filtered_candidates.append(candidate)
                    if self.verbose:
                        # Get genre info for verbose output
                        artist_genres = self.genre_mapper.get_artist_genres(artist)
                        if artist_genres:
                            print(f"   ✅ Genre match: {artist} ({', '.join(artist_genres[:3])}) → {genre}")
                else:
                    rejected_by_genre.append(candidate)
            
            candidates = filtered_candidates
            
            if self.verbose:
                print(f"   🎸 Genre filter ({genre}, distance≤{genre_distance}):")
                print(f"      Accepted: {len(filtered_candidates)} songs")
                print(f"      Rejected: {len(rejected_by_genre)} songs")
                if rejected_by_genre and len(rejected_by_genre) <= 5:
                    print(f"      Sample rejections:")
                    for rej in rejected_by_genre[:5]:
                        artist = rej.get('artist', '')
                        artist_genres = self.genre_mapper.get_artist_genres(artist) if artist else []
                        genre_str = ', '.join(artist_genres[:3]) if artist_genres else 'unknown'
                        print(f"        ❌ {artist} ({genre_str})")
        
        # Verify theme compliance for structural themes (e.g., "name in title")
        candidates = self._verify_theme_compliance(candidates, theme, description)

        # Apply candidate verification for quality control
        if self.candidate_verifier:
            pre_verification_count = len(candidates)
            if self.use_nlp_processing and hasattr(self.candidate_verifier, 'validate_candidate_list_nlp'):
                candidates = self.candidate_verifier.validate_candidate_list_nlp(
                    candidates, 
                    verify_external=True, 
                    verbose=self.verbose
                )
            else:
                candidates = self.candidate_verifier.validate_candidate_list(
                    candidates, 
                    verify_external=True, 
                    verbose=self.verbose
                )
            if self.verbose and len(candidates) != pre_verification_count:
                removed_count = pre_verification_count - len(candidates)
                print(f"   🔍 Verification removed {removed_count} invalid/duplicate candidates")
        
        # Annotate candidates with artist familiarity data
        if self.taste_profile:
            novel_count = 0
            for candidate in candidates:
                familiarity = self.taste_profile.get_artist_familiarity(candidate.get('artist', ''))
                candidate['is_novel_artist'] = familiarity['is_novel']
                candidate['artist_submission_count'] = familiarity['submission_count']
                candidate['artist_risk_level'] = familiarity['risk_level']
                if familiarity['is_novel']:
                    novel_count += 1
            if self.verbose:
                print(f"   🆕 {novel_count}/{len(candidates)} candidates are by novel (never-submitted) artists")

        if self.verbose:
            print(f"   Found {len(candidates)} verified candidates from all strategies")

            # Debug: Check for problematic artist names in candidates
            problematic_count = 0
            for candidate in candidates:
                artist = candidate.get('artist', '')
                if not artist or len(artist) < 3:
                    problematic_count += 1
                    if problematic_count <= 3:  # Only show first 3 to avoid spam
                        print(f"   🚨 DEBUG CANDIDATE: '{candidate.get('title', '')}' by '{artist}' (len: {len(artist)}) from {candidate.get('source', 'unknown')}")

            if problematic_count > 3:
                print(f"   🚨 DEBUG: Found {problematic_count} total candidates with short/empty artist names")

        return candidates[:target_count]  # Limit to prevent overwhelming the scoring system

    def _filter_mainstream_songs(self, candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Filter out extremely popular/mainstream songs using dynamic or static detector"""
        
        # Fall back to old method if no detectors available
        if not self.dynamic_detector and not self.mainstream_detector:
            return self._filter_mainstream_songs_legacy(candidates)
        
        filtered_candidates = []
        excluded_songs = []
        
        for candidate in candidates:
            title = candidate.get('title', '')
            artist = candidate.get('artist', '')
            spotify_id = candidate.get('spotify_id')
            
            # Try dynamic detector first (uses real Spotify data)
            if self.dynamic_detector:
                is_mainstream, reason, score = self.dynamic_detector.is_mainstream(
                    title, artist, spotify_id=spotify_id, threshold=0.65
                )
                if self.verbose and spotify_id:
                    # Add score to reason for transparency
                    reason = f"{reason} (score: {score:.2f})"
            # Fall back to static detector
            elif self.mainstream_detector:
                is_mainstream, reason = self.mainstream_detector.is_mainstream(
                    title, artist, spotify_id=spotify_id, check_spotify=True
                )
                score = None
            else:
                is_mainstream = False
                reason = "No detector available"
                score = None
            
            if not is_mainstream:
                filtered_candidates.append(candidate)
            else:
                excluded_songs.append((title, artist, reason))
        
        # Report exclusions in verbose mode
        if self.verbose and excluded_songs:
            print(f"\n   🚫 Excluded {len(excluded_songs)} mainstream songs:")
            for title, artist, reason in excluded_songs[:10]:  # Show first 10
                print(f"      • {title} by {artist}")
                print(f"        Reason: {reason}")
            if len(excluded_songs) > 10:
                print(f"      ... and {len(excluded_songs) - 10} more")
        
        return filtered_candidates
    
    def _filter_mainstream_songs_legacy(self, candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Legacy mainstream filtering (fallback)"""
        filtered_candidates = []
        
        for candidate in candidates:
            if not self._is_mainstream_song(candidate['title'], candidate['artist']):
                filtered_candidates.append(candidate)
            elif self.verbose:
                print(f"   Excluded mainstream: {candidate['title']} by {candidate['artist']}")
        
        return filtered_candidates

    def _is_mainstream_song(self, title: str, artist: str) -> bool:
        """Check if a song is considered extremely mainstream"""
        title_lower = title.lower().strip()
        artist_lower = artist.lower().strip()
        
        # Remove common suffixes/prefixes that might interfere with matching
        title_clean = re.sub(r'\s*-\s*(remaster|live|remix|acoustic|demo|single version).*$', '', title_lower)
        title_clean = re.sub(r'^\s*(the\s+)?', '', title_clean)  # Remove leading "the"
        
        # Check against known mainstream songs
        song_key = (title_clean, artist_lower)
        if song_key in self.mainstream_songs:
            return True
        
        # Check against mainstream artists (their biggest hits are likely mainstream)
        if artist_lower in self.mainstream_artists:
            # Additional criteria for mainstream artist songs
            return self._is_likely_mainstream_hit(title_clean, artist_lower)
        
        # Check for streaming/popularity indicators in the title
        mainstream_indicators = [
            '1 billion', 'billion streams', '500 million', 'million views',
            'most popular', 'biggest hit', 'chart topper', 'number one',
            'top 10', 'top 40', 'radio edit', 'single version'
        ]
        
        full_title = title.lower()
        if any(indicator in full_title for indicator in mainstream_indicators):
            return True
        
        return False

    def _is_likely_mainstream_hit(self, title: str, artist: str) -> bool:
        """Check if a song by a mainstream artist is likely their biggest hit"""
        
        # Known biggest hits by mainstream artists
        mainstream_hits = {
            'taylor swift': ['shake it off', 'blank space', 'bad blood', 'anti-hero', 'we are never getting back together'],
            'ed sheeran': ['shape of you', 'thinking out loud', 'perfect', 'photograph', 'castle on the hill'],
            'adele': ['rolling in the deep', 'someone like you', 'hello', 'set fire to the rain', 'when we were young'],
            'drake': ['hotline bling', 'one dance', 'gods plan', 'in my feelings', 'toosie slide'],
            'justin bieber': ['baby', 'sorry', 'love yourself', 'what do you mean', 'stay'],
            'ariana grande': ['thank u, next', '7 rings', 'problem', 'side to side', 'positions'],
            'billie eilish': ['bad guy', 'when the party\'s over', 'lovely', 'everything i wanted', 'happier than ever'],
            'post malone': ['circles', 'sunflower', 'rockstar', 'congratulations', 'white iverson'],
            'the weeknd': ['blinding lights', 'can\'t feel my face', 'the hills', 'starboy', 'earned it'],
            'dua lipa': ['levitating', 'dont start now', 'new rules', 'physical', 'one kiss'],
            'harry styles': ['watermelon sugar', 'as it was', 'golden', 'adore you', 'sign of the times'],
            'olivia rodrigo': ['drivers license', 'good 4 u', 'deja vu', 'vampire', 'brutal']
        }
        
        artist_hits = mainstream_hits.get(artist, [])
        return any(hit in title for hit in artist_hits)

    def _discover_via_llm_knowledge(self, theme: str, description: str, target_count: int) -> List[Dict[str, Any]]:
        """Use LLM's deep musical knowledge to discover thematically appropriate songs"""
        candidates = []
        
        if not self.forecaster.anthropic_client:
            if self.verbose:
                print("   LLM discovery unavailable - no Anthropic API key")
            return candidates
        
        if self.verbose:
            print(f"   🧠 Using LLM musical knowledge for thematic discovery...")
        
        try:
            # Build taste-aware discovery prompt
            taste_context = ""
            if self.taste_profile:
                taste_context = f"""

IMPORTANT -- GROUP TASTE INTELLIGENCE:
{self.taste_profile.generate_llm_context()}

Use the above group data to inform your suggestions. The group values musical discovery above all else.
"""

            prompt = f"""As a music expert with deep knowledge of songs across genres and eras, suggest songs that would fit this Music League theme:

Theme: "{theme}"
Description: "{description}"
{taste_context}
I need songs that fit the ESSENCE and FEELING of this theme, not just literal keyword matches. Consider:

1. **Sonic Characteristics**: What musical elements (rhythm, harmony, instrumentation, production) would match this theme?
2. **Lyrical Themes**: What subject matter, emotions, or narratives align with this theme?
3. **Discovery Value**: Would this be a fresh, surprising pick for a music-savvy group?
4. **Genre Fit**: Based on group preferences above, which genres will resonate?

Please suggest 25-30 diverse songs that genuinely capture the spirit of this theme. Include:
- STRONGLY prefer artists NOT in the group's submission history
- Deeper cuts and thoughtful selections (avoid obvious mega-hits)
- Songs from genres that score well with this group
- Songs that demonstrate sophisticated understanding of the theme

Format your response as a JSON array where each song is an object with:
- "title": song title
- "artist": artist name
- "reasoning": brief explanation of why it fits the theme AND why this group would appreciate it
- "confidence": score from 0.1 to 1.0 for how well it fits

Example format:
[
  {{"title": "Song Name", "artist": "Artist Name", "reasoning": "Brief explanation", "confidence": 0.8}},
  ...
]"""

            # Add timeout to prevent hanging
            start_time = time.time()
            
            try:
                response_text = self.cached_client.create_message_simple(
                    prompt=prompt,
                    model="claude-sonnet-4-5-20250929",  # Use latest Sonnet for sophisticated musical knowledge
                    max_tokens=2000,
                    temperature=0.7
                )
            except Exception as e:
                if self.verbose:
                    print(f"   ❌ LLM discovery failed: {e}")
                return candidates
            
            # Extract JSON from response (handle markdown code blocks)
            
            json_match = re.search(r'```json\s*(\[.*?\])\s*```', response_text, re.DOTALL)
            if json_match:
                json_text = json_match.group(1)
            else:
                # Try to find any JSON array
                json_match = re.search(r'\[.*\]', response_text, re.DOTALL)
                if json_match:
                    json_text = json_match.group(0)
                else:
                    if self.verbose:
                        print("   ❌ No JSON found in LLM response")
                    return candidates
            
            try:
                llm_suggestions = json.loads(json_text)
                
                if self.verbose:
                    print(f"   📝 LLM suggested {len(llm_suggestions)} thematic candidates")
                
                # Convert to our candidate format and check against database
                cursor = self.conn.cursor()
                
                for suggestion in llm_suggestions[:target_count]:
                    song_title = suggestion.get('title', '').strip()
                    artist = suggestion.get('artist', '').strip()
                    reasoning = suggestion.get('reasoning', 'LLM thematic match')
                    confidence = suggestion.get('confidence', 0.7)
                    
                    if not song_title or not artist:
                        continue
                    
                    # Filter out obviously malformed artist names
                    if (len(artist) <= 2 or 
                        artist.startswith('"') or 
                        artist.endswith('"') or
                        any(char in artist for char in ['[', ']', '{', '}'])):
                        if self.verbose:
                            print(f"     ❌ Skipping malformed artist name: '{artist}' for '{song_title}'")
                        continue
                    
                    # Check if this song exists in our database
                    cursor.execute("""
                        SELECT s.title, s.artist, AVG(s.final_score) as avg_score
                        FROM songs s
                        WHERE (LOWER(s.title) LIKE LOWER(?) OR LOWER(s.title) LIKE LOWER(?))
                        AND (LOWER(s.artist) LIKE LOWER(?) OR LOWER(s.artist) LIKE LOWER(?))
                        GROUP BY LOWER(s.title), LOWER(s.artist)
                        LIMIT 1
                    """, (f'%{song_title}%', f'{song_title}%', f'%{artist}%', f'{artist}%'))
                    
                    db_result = cursor.fetchone()
                    
                    if db_result:
                        # Song exists in database - use database version
                        candidates.append({
                            'title': db_result['title'],
                            'artist': db_result['artist'],
                            'source': f'llm_knowledge_db',
                            'confidence': confidence,
                            'reasoning': reasoning
                        })
                        if self.verbose:
                            print(f"     ✅ Found in DB: {db_result['title']} by {db_result['artist']}")
                    else:
                        # Song not in database - add as LLM suggestion for broader discovery
                        candidates.append({
                            'title': song_title,
                            'artist': artist,
                            'source': f'llm_knowledge_external',
                            'confidence': confidence * 0.8,  # Slight penalty for not being in our historical data
                            'reasoning': reasoning
                        })
                        if self.verbose:
                            print(f"     🆕 External suggestion: {song_title} by {artist}")
                
            except json.JSONDecodeError as e:
                if self.verbose:
                    print(f"   ❌ Failed to parse LLM JSON response: {e}")
                    print(f"   📄 Raw JSON text: {json_text[:200]}...")  # Show first 200 chars
                
        except Exception as e:
            if self.verbose:
                print(f"   ❌ LLM discovery failed: {e}")
        
        if self.verbose:
            print(f"   🎵 LLM discovery found {len(candidates)} thematic candidates")
        
        return candidates

    def _discover_via_lyrics(self, theme: str, description: str, target_count: int) -> List[Dict[str, Any]]:
        """Discover candidates through lyrical content analysis"""
        candidates = []
        
        if not self.lyrics_discovery:
            return candidates
            
        try:
            if self.verbose:
                print(f"   🎵 Searching for songs with thematically relevant lyrics...")
            
            # Get lyrical candidates from the discovery engine
            lyrical_candidates = self.lyrics_discovery.get_all_lyrical_candidates(
                theme, description, limit=target_count
            )
            
            if self.verbose:
                print(f"   📝 Lyrics engine found {len(lyrical_candidates)} potential candidates")
            
            # Convert to our candidate format
            for lc in lyrical_candidates:
                candidates.append({
                    'title': lc.title,
                    'artist': lc.artist,
                    'source': f'lyrics_{lc.discovery_method}',
                    'confidence': lc.lyrical_relevance * lc.confidence,
                    'reasoning': f"Lyrical analysis ({', '.join(lc.key_themes[:3])})"
                })
                
                if self.verbose:
                    print(f"     🎯 Lyrical match: {lc.title} by {lc.artist} (relevance: {lc.lyrical_relevance:.2f})")
        
        except Exception as e:
            if self.verbose:
                print(f"   ❌ Lyrics discovery failed: {e}")
        
        if self.verbose:
            print(f"   🎵 Lyrics discovery found {len(candidates)} candidates")
        
        return candidates

    def _discover_via_playlists(self, theme: str, description: str, target_count: int,
                              exclude_mainstream: bool = False, era: str = None, 
                              genre: str = None) -> List[Dict[str, Any]]:
        """Discover candidates through Spotify playlist analysis"""
        candidates = []
        
        if not self.playlist_discovery:
            return candidates
            
        try:
            if self.verbose:
                print(f"   📋 Searching public playlists for theme matches...")
            
            # Build smart search query based on options
            search_query = f"{theme} {description}".strip()
            
            # Modify search query based on options
            if exclude_mainstream:
                # Add underground/alternative terms to search
                search_query += " indie alternative underground deep cuts"
            
            if era:
                # Add era terms to search
                search_query += f" {era}"
                
            if genre:
                # Add genre to search
                search_query += f" {genre}"
            playlist_candidates = self.playlist_discovery.discover_candidates_from_playlists(
                search_query, max_candidates=target_count, max_playlists=5,
                exclude_mainstream=exclude_mainstream, era=era, genre=genre
            )
            
            if self.verbose:
                print(f"   📋 Playlist discovery found {len(playlist_candidates)} candidates")
            
            # Convert to our candidate format  
            for pc in playlist_candidates:
                candidates.append({
                    'title': pc['title'],
                    'artist': pc['artist'],
                    'source': pc['source'],
                    'confidence': 0.8,  # High confidence for human-curated playlists
                    'reasoning': f"Found in curated playlist: {pc['source'].split(':', 1)[1] if ':' in pc['source'] else pc['source']}"
                })
                
                if self.verbose:
                    playlist_name = pc['source'].split(':', 1)[1] if ':' in pc['source'] else pc['source']
                    print(f"     📋 Playlist match: {pc['title']} by {pc['artist']} (from: {playlist_name})")
        
        except Exception as e:
            if self.verbose:
                print(f"   ❌ Playlist discovery failed: {e}")
        
        return candidates

    def _find_historical_matches(self, theme: str, description: str) -> List[Dict[str, Any]]:
        """Find songs that performed well in historically similar themes"""
        candidates = []
        
        # Look for rounds with similar titles or descriptions
        cursor = self.conn.cursor()
        theme_words = re.findall(r'\w+', theme.lower())
        
        for word in theme_words[:3]:  # Use top 3 theme words
            cursor.execute("""
                SELECT s.title, s.artist, s.final_score, r.title as round_title
                FROM songs s
                JOIN rounds r ON s.round_id = r.id
                WHERE (LOWER(r.title) LIKE ? OR LOWER(r.description) LIKE ?)
                AND s.final_score > 8
                ORDER BY s.final_score DESC
                LIMIT 10
            """, (f'%{word}%', f'%{word}%'))
            
            results = cursor.fetchall()
            for result in results:
                candidates.append({
                    'title': result['title'],
                    'artist': result['artist'],
                    'source': f'historical_match_{word}',
                    'confidence': 0.8
                })
        
        return candidates

    def _extract_theme_keywords_with_llm(self, theme: str, description: str = "") -> List[str]:
        """Use LLM to generate comprehensive keywords for theme matching"""
        
        if not self.forecaster.anthropic_client:
            # Fallback to simple extraction if no LLM available
            theme_text = f"{theme} {description}".lower()
            keywords = re.findall(r'\w+', theme_text)
            return [k for k in keywords 
                   if len(k) > 2 and k not in ['song', 'songs', 'about', 'with', 'the', 'what', 'that', 'this', 'have', 'been', 'will', 'they', 'from', 'were', 'not', 'sure', 'didn', 'author']][:15]
        
        try:
            prompt = f"""Given the Music League theme: "{theme}"
{f'Description: "{description}"' if description else ''}

Generate a comprehensive list of keywords that could appear in song titles or lyrics that would strongly suggest the song matches this theme. Include:

1. Direct theme words (e.g., for food themes: "pizza", "hamburger", "jambalaya")
2. Related concepts (e.g., for food: "hungry", "cooking", "restaurant", "feast")
3. Specific items/examples that fit the theme
4. Action words related to the theme
5. Cultural/genre-specific terms if relevant

Provide 15-25 relevant keywords as a JSON array. Focus on words that would actually appear in song titles or lyrics.

Example for "Songs about colors": ["red", "blue", "green", "yellow", "purple", "black", "white", "rainbow", "golden", "silver", "crimson", "azure", "emerald", "violet", "scarlet"]

JSON array of keywords:"""

            response_text = self.cached_client.create_message_simple(
                prompt=prompt,
                model="claude-sonnet-4-5-20250929",
                max_tokens=500,
                temperature=0.5
            ).strip()
            
            # Extract JSON array from response
            json_match = re.search(r'\[.*?\]', response_text, re.DOTALL)
            if json_match:
                keywords_json = json.loads(json_match.group(0))
                if isinstance(keywords_json, list) and all(isinstance(k, str) for k in keywords_json):
                    return [k.lower().strip() for k in keywords_json if k.strip()]
            
        except Exception as e:
            if self.verbose:
                print(f"   ⚠️ LLM keyword generation failed: {e}")
        
        # Fallback to simple extraction
        theme_text = f"{theme} {description}".lower()
        keywords = re.findall(r'\w+', theme_text)
        return [k for k in keywords 
               if len(k) > 2 and k not in ['song', 'songs', 'about', 'with', 'the', 'what', 'that', 'this', 'have', 'been', 'will', 'they', 'from', 'were', 'not', 'sure', 'didn', 'author']][:15]

    def _discover_by_keywords(self, theme: str, description: str, era: Optional[str], 
                            genre: Optional[str]) -> List[Dict[str, Any]]:
        """Discover songs by searching for theme keywords in titles"""
        candidates = []
        
        # Generate comprehensive keywords using NLP or LLM
        if self.use_nlp_processing and self.nlp_analyzer:
            # Use NLP semantic analysis for keyword generation
            theme_analysis = self.nlp_analyzer.analyze_theme_semantically(theme, description)
            meaningful_keywords = self.nlp_analyzer.generate_discovery_keywords_nlp(theme_analysis)
            if self.verbose:
                print(f"   🧠 NLP generated {len(meaningful_keywords)} semantic keywords")
        else:
            # Fallback to LLM keyword generation
            meaningful_keywords = self._extract_theme_keywords_with_llm(theme, description)
            if self.verbose:
                print(f"   🤖 LLM generated {len(meaningful_keywords)} keywords")
        
        cursor = self.conn.cursor()
        
        if self.verbose:
            print(f"   Searching for keywords: {meaningful_keywords[:5]}")
        
        for keyword in meaningful_keywords[:5]:  # Limit to prevent too many results
            # Search in song titles
            cursor.execute("""
                SELECT DISTINCT s.title, s.artist, AVG(s.final_score) as avg_score
                FROM songs s
                WHERE LOWER(s.title) LIKE ?
                GROUP BY LOWER(s.title), LOWER(s.artist)
                HAVING avg_score > 5
                ORDER BY avg_score DESC
                LIMIT 5
            """, (f'%{keyword}%',))
            
            results = cursor.fetchall()
            if self.verbose and results:
                print(f"     Found {len(results)} songs with '{keyword}' in title")
            
            for result in results:
                candidates.append({
                    'title': result['title'],
                    'artist': result['artist'],
                    'source': f'keyword_{keyword}',
                    'confidence': 0.7
                })
            
            # Also search in artist names for this keyword
            cursor.execute("""
                SELECT s.title, s.artist, s.final_score
                FROM songs s
                WHERE LOWER(s.artist) LIKE ?
                ORDER BY s.final_score DESC
                LIMIT 3
            """, (f'%{keyword}%',))
            
            artist_results = cursor.fetchall()
            for result in artist_results:
                candidates.append({
                    'title': result['title'],
                    'artist': result['artist'],
                    'source': f'artist_keyword_{keyword}',
                    'confidence': 0.6
                })
        
        return candidates

    def _discover_by_genre(self, genre: str, theme: str, era: Optional[str]) -> List[Dict[str, Any]]:
        """Discover songs focused on a specific genre"""
        candidates = []
        
        if genre.lower() not in self.genre_keywords:
            return candidates
        
        # Get genre-specific artists from our database
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT s.artist, COUNT(*) as song_count, AVG(s.final_score) as avg_score
            FROM songs s
            GROUP BY LOWER(s.artist)
            HAVING song_count >= 2 AND avg_score > 6
            ORDER BY avg_score DESC, song_count DESC
            LIMIT 20
        """)
        
        popular_artists = cursor.fetchall()
        
        # Filter artists that might fit the genre (basic heuristic)
        genre_artists = []
        for artist_row in popular_artists:
            artist = artist_row['artist']
            # This is a simple heuristic - in a full system, we'd have artist genre data
            genre_artists.append(artist)
        
        # Find actual songs by these artists that might fit the genre/theme
        cursor = self.conn.cursor()
        theme_words = re.findall(r'\w+', theme.lower())
        
        for artist in genre_artists[:10]:
            # Find real songs by this artist
            cursor.execute("""
                SELECT s.title, s.artist, s.final_score
                FROM songs s
                WHERE LOWER(s.artist) LIKE ?
                ORDER BY s.final_score DESC
                LIMIT 2
            """, (f'%{artist.lower()}%',))
            
            results = cursor.fetchall()
            for result in results:
                candidates.append({
                    'title': result['title'],
                    'artist': result['artist'],
                    'source': f'genre_{genre}',
                    'confidence': 0.6
                })
            
            # If no songs found, look for songs with genre keywords in title
            if not results:
                for keyword in self.genre_keywords[genre.lower()][:2]:
                    cursor.execute("""
                        SELECT s.title, s.artist, s.final_score
                        FROM songs s
                        WHERE LOWER(s.title) LIKE ? AND LOWER(s.artist) LIKE ?
                        ORDER BY s.final_score DESC
                        LIMIT 1
                    """, (f'%{keyword}%', f'%{artist.lower()}%'))
                    
                    keyword_results = cursor.fetchall()
                    for result in keyword_results:
                        candidates.append({
                            'title': result['title'],
                            'artist': result['artist'],
                            'source': f'genre_{genre}_keyword',
                            'confidence': 0.5
                        })
        
        return candidates

    def _discover_by_era(self, era: str, theme: str) -> List[Dict[str, Any]]:
        """Discover songs from a specific era"""
        candidates = []
        
        if era not in self.era_artists:
            return candidates
        
        era_artists = self.era_artists[era]
        theme_words = re.findall(r'\w+', theme.lower())
        
        cursor = self.conn.cursor()
        
        for artist in era_artists:
            # Find actual songs by this artist in our database
            cursor.execute("""
                SELECT s.title, s.artist, s.final_score
                FROM songs s
                WHERE LOWER(s.artist) LIKE ?
                ORDER BY s.final_score DESC
                LIMIT 3
            """, (f'%{artist.lower()}%',))
            
            results = cursor.fetchall()
            for result in results:
                candidates.append({
                    'title': result['title'],
                    'artist': result['artist'],
                    'source': f'era_{era}',
                    'confidence': 0.7
                })
        
        return candidates

    def _discover_via_spotify(self, theme: str, description: str, limit: int) -> List[Dict[str, Any]]:
        """Use Spotify search to find theme-related songs"""
        candidates = []
        
        if not self.forecaster.spotify:
            return candidates
        
        try:
            # Extract meaningful search terms (avoid generic words)
            all_text = f"{theme} {description}".lower()
            search_terms = re.findall(r'\w+', all_text)
            # Filter out common words that don't help with music search
            meaningful_terms = [term for term in search_terms 
                              if len(term) > 3 and term not in ['song', 'songs', 'music', 'about', 'with', 'that', 'this', 'what', 'they', 'have', 'been', 'were', 'will']]
            
            for term in meaningful_terms[:3]:
                if self.verbose:
                    print(f"   Searching Spotify for: '{term}'")
                
                results = self.forecaster.spotify.search(q=term, type='track', limit=limit//3)
                
                for track in results['tracks']['items']:
                    # Only include if it's not a generic title
                    track_title = track['name']
                    if not any(generic in track_title.lower() for generic in ['untitled', 'track ', 'song ']):
                        candidates.append({
                            'title': track_title,
                            'artist': track['artists'][0]['name'],
                            'source': f'spotify_{term}',
                            'confidence': 0.6
                        })
                    
        except Exception as e:
            if self.verbose:
                print(f"   Spotify search failed: {e}")
        
        return candidates

    def _discover_by_patterns(self, theme: str, description: str) -> List[Dict[str, Any]]:
        """Discover songs using common theme patterns"""
        candidates = []
        
        theme_lower = f"{theme} {description}".lower()
        
        # Check which theme patterns match
        matching_patterns = []
        for pattern, keywords in self.theme_patterns.items():
            if any(keyword in theme_lower for keyword in keywords):
                matching_patterns.append((pattern, keywords))
        
        cursor = self.conn.cursor()
        
        for pattern, keywords in matching_patterns[:2]:  # Limit patterns
            for keyword in keywords[:3]:  # Limit keywords per pattern
                cursor.execute("""
                    SELECT s.title, s.artist, s.final_score
                    FROM songs s
                    WHERE LOWER(s.title) LIKE ?
                    ORDER BY s.final_score DESC
                    LIMIT 2
                """, (f'%{keyword}%',))
                
                results = cursor.fetchall()
                for result in results:
                    candidates.append({
                        'title': result['title'],
                        'artist': result['artist'],
                        'source': f'pattern_{pattern}_{keyword}',
                        'confidence': 0.5
                    })
        
        return candidates

    def _dedupe_candidates(self, candidates: List[Dict[str, Any]], 
                         seen_songs: set) -> List[Dict[str, Any]]:
        """Remove duplicate songs"""
        unique_candidates = []
        
        for candidate in candidates:
            song_key = (candidate['title'].lower().strip(), candidate['artist'].lower().strip())
            if song_key not in seen_songs:
                seen_songs.add(song_key)
                unique_candidates.append(candidate)
        
        return unique_candidates

    def score_and_rank_with_ensemble(self, theme: str, description: str, candidates: List[Dict[str, Any]],
                                   min_score: float = 0.0, era: str = None) -> List[SongMatch]:
        """Score candidates using ensemble models for enhanced accuracy"""
        
        if not self.ensemble_forecaster:
            # Fallback to regular scoring
            return self.score_and_rank(theme, description, candidates, min_score, era)
        
        if self.verbose:
            print(f"🤖 Scoring {len(candidates)} candidates with ensemble models...")
        
        # Prepare songs for ensemble prediction
        songs = []
        for candidate in candidates:
            songs.append({
                'title': candidate['title'],
                'artist': candidate['artist']
            })
        
        # Filter out previous submissions using UUID-based matching
        songs = self.forecaster.filter_by_spotify_uuid(songs)
        
        # Filter by era if specified
        if era:
            songs = self.forecaster.filter_by_era(songs, era)
        
        if not songs:
            if self.verbose:
                print("   No new candidates remaining after filtering previous submissions")
            return []
        
        
        # Get historical adjustment
        historical_adj = 1.0
        if self.group_forecast:
            predicted_shift = self.group_forecast['predicted_generosity_shift']
            confidence = self.group_forecast['confidence']
            
            if predicted_shift < -0.15 and confidence > 0.7:
                historical_adj = 1.1  # Boost for conservative groups
            elif predicted_shift > 0.15 and confidence > 0.7:
                historical_adj = 0.95  # Slight penalty for generous groups
        
        # Get ensemble predictions
        try:
            ensemble_predictions = self.ensemble_forecaster.train_and_predict(
                songs, theme, description
            )
        except Exception as e:
            if self.verbose:
                print(f"   ❌ Ensemble prediction failed: {e}")
            # Fallback to regular scoring
            return self.score_and_rank(theme, description, candidates, min_score, era)
        
        # Convert to SongMatch format, apply taste adjustments, filter by minimum score
        predictions = []
        for i, pred in enumerate(ensemble_predictions):
            # Apply group taste profile adjustments
            discovery_adj = 0.0
            genre_adj = 0.0
            if self.taste_profile:
                discovery_adj = self.taste_profile.get_discovery_bonus(pred.artist)
                genre_adj = self.taste_profile.get_genre_performance_weight(pred.artist)
            taste_total = max(-0.15, min(0.15, discovery_adj + genre_adj))
            adjusted_score = pred.ensemble_score + taste_total

            if adjusted_score >= min_score:
                # Generate comprehensive reasoning
                reasoning = f"Ensemble: {pred.ensemble_method}, "
                reasoning += f"Base: {pred.ensemble_score:.3f} (conf: {pred.ensemble_confidence:.2f}), "
                reasoning += f"Theme: {pred.theme_match_score:.2f}, Audio: {pred.audio_feature_score:.2f}"

                if pred.lyrical_score > 0:
                    reasoning += f", Lyrics: {pred.lyrical_score:.2f}"

                if abs(pred.historical_adjustment - 1.0) > 0.05:
                    reasoning += f", Historical: {pred.historical_adjustment:.2f}"

                if abs(taste_total) > 0.001:
                    parts = []
                    if abs(discovery_adj) > 0.001:
                        parts.append(f"discovery {discovery_adj:+.3f}")
                    if abs(genre_adj) > 0.001:
                        parts.append(f"genre {genre_adj:+.3f}")
                    reasoning += f", Taste: {taste_total:+.3f} ({', '.join(parts)})"

                predictions.append(SongMatch(
                    song_id=i,
                    title=pred.title,
                    artist=pred.artist,
                    theme_match_score=pred.theme_match_score,
                    audio_feature_score=pred.audio_feature_score,
                    combined_score=adjusted_score,
                    reasoning=reasoning,
                    lyrical_score=pred.lyrical_score,
                    lyrical_analysis=None
                ))
        
        if self.verbose:
            print(f"   Ranked {len(predictions)} candidates with ensemble models (min_score >= {min_score})")
            if predictions:
                best = predictions[0]
                print(f"   🎯 Top pick: {best.title} by {best.artist} (score: {best.combined_score:.3f})")
        
        return predictions

    def score_and_rank(self, theme: str, description: str, candidates: List[Dict[str, Any]],
                      min_score: float = 0.0, era: str = None) -> List[SongMatch]:
        """Score candidates using the forecasting system and rank them"""
        
        if self.verbose:
            print(f"🎯 Scoring {len(candidates)} candidates...")
        
        # Convert candidates to the format expected by forecasting system
        candidate_songs = []
        for candidate in candidates:
            # Estimate theme relevance based on discovery source and confidence
            base_relevance = 0.5
            if 'historical' in candidate.get('source', ''):
                base_relevance = 0.8
            elif 'keyword' in candidate.get('source', ''):
                base_relevance = 0.7
            elif 'pattern' in candidate.get('source', ''):
                base_relevance = 0.6
            
            theme_relevance = base_relevance * candidate.get('confidence', 0.5)
            
            candidate_songs.append({
                'title': candidate['title'],
                'artist': candidate['artist'],
                'theme_relevance': theme_relevance
            })
        
        # Filter out songs that have already been submitted using UUID-based matching
        candidate_songs = self.forecaster.filter_by_spotify_uuid(candidate_songs)
        
        # Filter by era if specified
        if era:
            candidate_songs = self.forecaster.filter_by_era(candidate_songs, era)
        
        if not candidate_songs:
            if self.verbose:
                print("   No new candidates remaining after filtering previous submissions")
            return []
        
        # Analyze theme
        theme_analysis = self.forecaster.analyze_theme_with_llm(theme, description)
        
        # Score each candidate
        predictions = []
        for i, song in enumerate(candidate_songs):
            if self.verbose and i % 10 == 0:
                print(f"   Scoring candidate {i+1}/{len(candidate_songs)}")
            
            # Use theme_relevance if LLM/Spotify not available
            if self.forecaster.anthropic_client is None and self.forecaster.spotify is None:
                theme_score = song.get('theme_relevance', 0.5)
            else:
                theme_score = self.forecaster.calculate_theme_match_score(
                    song['title'], song['artist'], theme_analysis
                )
            
            # Get audio features
            spotify_features = self.forecaster.get_spotify_features(song['title'], song['artist'])
            audio_score = self.forecaster.calculate_audio_feature_score(spotify_features, theme_analysis)
            
            
            # Apply historical pattern adjustments
            historical_adjustment = 1.0
            if self.group_forecast:
                # Adjust scoring based on group tendency prediction
                predicted_shift = self.group_forecast['predicted_generosity_shift']
                confidence = self.group_forecast['confidence']
                
                # Conservative groups: boost high-quality songs, penalize risky ones
                if predicted_shift < -0.15 and confidence > 0.7:
                    # For conservative groups, boost songs with strong theme match
                    if theme_score > 0.8:
                        historical_adjustment = 1.2  # Boost excellent theme matches
                    elif theme_score < 0.5:
                        historical_adjustment = 0.7  # Penalize weak theme matches
                
                # Generous groups: boost creative/interesting songs
                elif predicted_shift > 0.15 and confidence > 0.7:
                    # For generous groups, boost diverse/creative selections
                    if audio_score > 0.7:
                        historical_adjustment = 1.1  # Boost interesting audio features
                
                # Apply confidence scaling
                adjustment_strength = confidence * 0.3  # Max 30% adjustment
                historical_adjustment = 1.0 + (historical_adjustment - 1.0) * adjustment_strength
            
            # Combined score with historical patterns
            # Weight: theme (50%) + audio (35%) + historical (15%)
            base_score = theme_score * 0.5 + audio_score * 0.35
            combined_score = base_score * historical_adjustment

            # Apply group taste profile adjustments
            discovery_adj = 0.0
            genre_adj = 0.0
            if self.taste_profile:
                discovery_adj = self.taste_profile.get_discovery_bonus(song['artist'])
                genre_adj = self.taste_profile.get_genre_performance_weight(song['artist'])
            taste_total = max(-0.15, min(0.15, discovery_adj + genre_adj))
            combined_score += taste_total

            # Apply minimum score filter
            if combined_score >= min_score:
                # Generate reasoning
                reasoning = f"Discovery: {candidates[i].get('source', 'unknown')}, "
                reasoning += f"Theme: {theme_score:.2f}, Audio: {audio_score:.2f}"
                if self.group_forecast and abs(historical_adjustment - 1.0) > 0.05:
                    tendency = 'conservative' if self.group_forecast['predicted_generosity_shift'] < -0.1 else 'generous'
                    reasoning += f", Historical: {historical_adjustment:.2f} ({tendency} group)"
                if abs(taste_total) > 0.001:
                    parts = []
                    if abs(discovery_adj) > 0.001:
                        parts.append(f"discovery {discovery_adj:+.3f}")
                    if abs(genre_adj) > 0.001:
                        parts.append(f"genre {genre_adj:+.3f}")
                    reasoning += f", Taste: {taste_total:+.3f} ({', '.join(parts)})"
                if spotify_features:
                    reasoning += f" (Energy: {spotify_features.energy:.2f}, Valence: {spotify_features.valence:.2f})"
                
                # Debug logging for artist names
                if self.verbose and (not song['artist'] or len(song['artist']) < 3):
                    print(f"   🚨 DEBUG: Short/empty artist name detected!")
                    print(f"       Title: '{song['title']}'")
                    print(f"       Artist: '{song['artist']}' (length: {len(song.get('artist', ''))})")
                    print(f"       Source: {song.get('source', 'unknown')}")
                
                predictions.append(SongMatch(
                    song_id=i,
                    title=song['title'],
                    artist=song['artist'],
                    theme_match_score=theme_score,
                    audio_feature_score=audio_score,
                    combined_score=combined_score,
                    reasoning=reasoning
                ))
        
        # Sort by combined score (descending)
        predictions.sort(key=lambda x: x.combined_score, reverse=True)
        
        if self.verbose:
            print(f"   Ranked {len(predictions)} candidates (min_score >= {min_score})")
        
        return predictions

    def _verify_theme_compliance(self, candidates: List[Dict[str, Any]],
                                  theme: str, description: str) -> List[Dict[str, Any]]:
        """For structural themes, verify candidates actually comply with the requirement.

        Structural themes have hard constraints like "song with a name in the title"
        or "one word title". This uses a single batched LLM call to check compliance.
        Non-structural themes skip this step entirely.
        """
        full_theme = f"{theme} {description}".lower()

        # Detect structural requirements
        structural_patterns = [
            r"song.*with.*in.*title",
            r"title.*contain",
            r"title.*must.*have",
            r"name.*in.*title",
            r"one.word.title",
            r"song.*start.*with",
            r"title.*start",
            r"title.*end",
        ]

        is_structural = any(re.search(p, full_theme) for p in structural_patterns)
        if not is_structural:
            return candidates

        if not self.forecaster.anthropic_client:
            if self.verbose:
                print("   Theme compliance check skipped (no LLM available)")
            return candidates

        if self.verbose:
            print(f"   🔍 Structural theme detected - verifying {len(candidates)} candidates comply...")

        # Batch candidates into groups of 40 for LLM verification
        batch_size = 40
        compliant_candidates = []

        for batch_start in range(0, len(candidates), batch_size):
            batch = candidates[batch_start:batch_start + batch_size]

            song_list = "\n".join(
                f'{i+1}. "{c.get("title", "")}" by {c.get("artist", "")}'
                for i, c in enumerate(batch)
            )

            prompt = f"""Theme requirement: "{theme}"
{f'Description: "{description}"' if description else ''}

For each song below, answer YES or NO: does the song title comply with the theme's structural requirement?
Be strict -- the title must clearly and unambiguously meet the requirement.

{song_list}

Respond with ONLY a JSON array of booleans (true/false), one per song, in order. Example: [true, false, true]"""

            try:
                response_text = self.cached_client.create_message_simple(
                    prompt=prompt,
                    model="claude-3-5-haiku-latest",
                    max_tokens=500,
                    temperature=0.0
                )

                # Parse boolean array
                json_match = re.search(r'\[[\s\S]*?\]', response_text)
                if json_match:
                    compliance = json.loads(json_match.group(0))
                    for i, is_compliant in enumerate(compliance):
                        if i < len(batch) and is_compliant:
                            compliant_candidates.append(batch[i])
                        elif i < len(batch) and self.verbose:
                            print(f"      ❌ Non-compliant: \"{batch[i].get('title', '')}\" by {batch[i].get('artist', '')}")
                else:
                    # If parsing fails, keep all candidates from this batch
                    compliant_candidates.extend(batch)
            except Exception as e:
                if self.verbose:
                    print(f"   ⚠️  Theme compliance check failed: {e}, keeping all candidates")
                compliant_candidates.extend(batch)

        if self.verbose:
            removed = len(candidates) - len(compliant_candidates)
            print(f"   ✅ Theme compliance: {len(compliant_candidates)} passed, {removed} removed")

        return compliant_candidates

    def close(self):
        """Clean up resources and show verification stats"""
        if self.candidate_verifier and self.verbose:
            stats = self.candidate_verifier.get_statistics()
            if stats.get('total_candidates', 0) > 0:
                print(f"\n🔍 Candidate Verification Summary:")
                print(f"   Total candidates processed: {stats.get('total_candidates', 0)}")
                if stats.get('spotify_verified', 0) > 0:
                    print(f"   Spotify verified: {stats.get('spotify_verified', 0)}")
                if stats.get('spotify_corrected', 0) > 0:
                    print(f"   Spotify corrected: {stats.get('spotify_corrected', 0)}")
                if stats.get('duplicates_removed', 0) > 0:
                    print(f"   Duplicates removed: {stats.get('duplicates_removed', 0)}")
                if stats.get('invalid_removed', 0) > 0:
                    print(f"   Invalid candidates removed: {stats.get('invalid_removed', 0)}")
        
        if self.forecaster:
            self.forecaster.close()
        if self.ensemble_forecaster:
            self.ensemble_forecaster.close()
        if self.lyrics_discovery:
            self.lyrics_discovery.close()
        if self.taste_profile:
            self.taste_profile.close()
        if self.conn:
            self.conn.close()

def apply_artist_diversity_filter(recommendations: List[SongMatch], target_count: int, 
                                 allow_duplicates: bool = False, verbose: bool = False) -> List[SongMatch]:
    """Apply artist diversity filter to recommendations"""
    
    if allow_duplicates:
        return recommendations[:target_count]
    
    # Calculate max songs per artist: ceiling(target_count/10)
    max_per_artist = math.ceil(target_count / 10)
    
    if verbose:
        print(f"   Applying artist diversity filter: max {max_per_artist} songs per artist")
    
    artist_counts = {}
    filtered_recommendations = []
    
    for rec in recommendations:
        artist_key = rec.artist.lower().strip()
        current_count = artist_counts.get(artist_key, 0)
        
        if current_count < max_per_artist:
            filtered_recommendations.append(rec)
            artist_counts[artist_key] = current_count + 1
            
            if len(filtered_recommendations) >= target_count:
                break
    
    if verbose and len(filtered_recommendations) != len(recommendations):
        removed_count = len(recommendations) - len(filtered_recommendations)
        print(f"   Filtered out {removed_count} songs to ensure artist diversity")
    
    return filtered_recommendations

def iterative_search_for_recommendations(scout, args, target_count: int, max_iterations: int = 8) -> List[SongMatch]:
    """Iteratively search for recommendations until we have enough, with intelligent over-gathering"""
    
    all_recommendations = []
    iteration = 1
    base_multiplier = 5  # Start with aggressive over-gathering
    
    while len(all_recommendations) < target_count and iteration <= max_iterations:
        remaining_needed = target_count - len(all_recommendations)
        
        if args.verbose:
            print(f"🔄 Search iteration {iteration} (need {remaining_needed} more songs)")
        
        # Intelligent candidate gathering: dramatically over-gather to account for filtering
        if iteration == 1:
            # First iteration: gather many candidates assuming high filtering rate
            search_count = max(remaining_needed * base_multiplier * 4, 200)
        elif iteration <= 3:
            # Early iterations: moderate over-gathering
            search_count = max(remaining_needed * base_multiplier * 2, 100)
        else:
            # Later iterations: cast an even wider net
            search_count = max(remaining_needed * base_multiplier * 6, 300)
        
        if args.verbose:
            print(f"   🎯 Gathering {search_count} candidates (multiplier: {search_count // remaining_needed}x)")
        
        # Discover candidates
        candidates = scout.discover_candidates(
            theme=args.theme,
            description=args.description,
            era=args.era,
            genre=args.genre,
            genre_distance=args.genre_distance if hasattr(args, 'genre_distance') else 0.3,
            exclude_mainstream=args.exclude_mainstream,
            target_count=search_count
        )
        
        if not candidates:
            if args.verbose:
                print(f"   ❌ No new candidates found in iteration {iteration}")
            break
        
        if args.verbose:
            print(f"   📋 Found {len(candidates)} raw candidates")
        
        # Score and rank candidates using ensemble models
        new_recommendations = scout.score_and_rank_with_ensemble(
            theme=args.theme,
            description=args.description,
            candidates=candidates,
            min_score=args.min_score,
            era=args.era
        )
        
        if args.verbose:
            print(f"   📊 Scored candidates → {len(new_recommendations)} passed scoring")
        
        # Filter out songs we already have in this session
        existing_songs = {(rec.title.lower(), rec.artist.lower()) for rec in all_recommendations}
        unique_new_recs = [
            rec for rec in new_recommendations 
            if (rec.title.lower(), rec.artist.lower()) not in existing_songs
        ]
        
        # Add new unique recommendations
        all_recommendations.extend(unique_new_recs)
        
        if args.verbose:
            print(f"   ✅ Added {len(unique_new_recs)} new unique recommendations")
            print(f"   📈 Total progress: {len(all_recommendations)}/{target_count} songs")
        
        # If we're getting very few new results, dramatically increase search scope
        if len(unique_new_recs) < remaining_needed * 0.1:  # Less than 10% of what we need
            base_multiplier += 3
            if args.verbose:
                print(f"   🔍 Low yield detected, increasing search multiplier to {base_multiplier}")
        
        iteration += 1
    
    # Sort all recommendations by score
    all_recommendations.sort(key=lambda x: x.combined_score, reverse=True)
    
    if args.verbose:
        found_count = len(all_recommendations)
        if found_count < target_count:
            print(f"⚠️  Found {found_count} recommendations (requested {target_count})")
        else:
            print(f"✅ Found {found_count} recommendations")
    
    return all_recommendations

def output_recommendations(recommendations: List[SongMatch], output_format: str, 
                         theme: str, verbose: bool = False):
    """Output recommendations in the specified format"""
    
    if output_format == 'json':
        output_data = {
            'theme': theme,
            'recommendations': [asdict(rec) for rec in recommendations],
            'total_count': len(recommendations)
        }
        print(json.dumps(output_data, indent=2))
        
    elif output_format == 'csv':
        fieldnames = ['rank', 'title', 'artist', 'combined_score', 'theme_score', 'audio_score', 'reasoning']
        writer = csv.DictWriter(sys.stdout, fieldnames=fieldnames)
        writer.writeheader()
        
        for i, rec in enumerate(recommendations, 1):
            writer.writerow({
                'rank': i,
                'title': rec.title,
                'artist': rec.artist,
                'combined_score': f"{rec.combined_score:.3f}",
                'theme_score': f"{rec.theme_match_score:.3f}",
                'audio_score': f"{rec.audio_feature_score:.3f}",
                'reasoning': rec.reasoning
            })
            
    else:  # text format
        print(f"\n🎵 MUSIC LEAGUE SCOUT RECOMMENDATIONS")
        print(f"Theme: {theme}")
        print("=" * 60)
        
        for i, rec in enumerate(recommendations, 1):
            print(f"\n{i}. {rec.title} by {rec.artist}")
            print(f"   Combined Score: {rec.combined_score:.3f}")
            print(f"   Theme Match: {rec.theme_match_score:.3f} | Audio Features: {rec.audio_feature_score:.3f}")
            if verbose:
                print(f"   Details: {rec.reasoning}")
        
        if recommendations:
            avg_score = sum(r.combined_score for r in recommendations) / len(recommendations)
            print(f"\n📊 Average Score: {avg_score:.3f}")
            print(f"🎯 Best Pick: {recommendations[0].title} by {recommendations[0].artist}")

def main():
    parser = argparse.ArgumentParser(
        description="Scout: Intelligent Music League song recommendation system",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples (NLP analysis, ensemble models and discovery enabled by default):
  ./scout.py "Songs about travel"
  ./scout.py "Summer songs" --number 15 --era 80s
  ./scout.py "Sad songs" --genre rock --genre-distance 0.2 --min-score 0.5
  ./scout.py "British Invasion" --genre rock --genre-distance 0.15 --verbose
  ./scout.py "Songs with colors" --description "Songs that mention colors" --verbose
  ./scout.py "Love songs" --exclude-mainstream --number 10
  ./scout.py "Epic rock anthems" --genre metal --genre-distance 0.3 --verbose
  ./scout.py "Songs about heartbreak" --verbose  # Lyrics discovery enabled by default
  ./scout.py "Simple search" --no-lyrics-discovery  # Disable lyrics discovery
  ./scout.py "Rock songs" --number 20 --allow-artist-duplicates  # Allow multiple songs per artist
  ./scout.py "Beatles songs" --allow-artist-duplicates  # When you want multiple from same artist
  ./scout.py "Chill vibes" --create-playlist  # Generate recommendations + Spotify playlist
  ./scout.py "Summer hits" --create-playlist --playlist-public --playlist-description "Perfect summer vibes"
        """
    )
    
    parser.add_argument('theme', help='The Music League theme to find songs for')
    parser.add_argument('-n', '--number', type=int, default=10, 
                       help='Number of song recommendations to return (default: 10)')
    parser.add_argument('-d', '--description', default='',
                       help='Additional theme description for better analysis')
    parser.add_argument('--min-score', type=float, default=0.0,
                       help='Minimum prediction score threshold (0.0-1.0, default: 0.0)')
    parser.add_argument('--era', choices=['60s', '70s', '80s', '90s', '00s', '10s', '20s'],
                       help='Focus on songs from a specific era')
    parser.add_argument('--genre', 
                       help='Filter songs by genre (e.g., rock, pop, folk, jazz, punk, metal, etc.)')
    parser.add_argument('--genre-distance', type=float, default=0.3,
                       help='''Maximum genre distance for filtering (0.0-1.0, default: 0.3)
                       0.0 = exact genre match only
                       0.15 = include subgenres (rock → hard rock)
                       0.3 = include related genres (rock → punk, alternative)
                       0.5 = include loosely related (rock → blues)
                       1.0 = no filtering''')
    parser.add_argument('--exclude-artists', 
                       help='Comma-separated list of artists to exclude')
    parser.add_argument('--exclude-mainstream', action='store_true',
                       help='Exclude extremely popular songs (1B+ streams, radio classics, etc.)')
    parser.add_argument('--taste-profile', action='store_true',
                       help='Display the computed group taste profile and exit')
    parser.add_argument('--no-taste-profile', action='store_true',
                       help='Disable group taste profile scoring adjustments')
    parser.add_argument('--historical-patterns', action='store_true',
                       help='Enable historical pattern analysis to adapt recommendations to group evolution')
    parser.add_argument('--no-lyrics-discovery', action='store_true',
                       help='Disable lyrics-based candidate discovery (enabled by default)')
    parser.add_argument('--no-playlist-discovery', action='store_true',
                       help='Disable Spotify playlist-based candidate discovery (enabled by default)')
    parser.add_argument('--allow-artist-duplicates', action='store_true',
                       help='Allow multiple songs from the same artist in recommendations (default: limited to ceiling(N/10) per artist)')
    parser.add_argument('--create-playlist', action='store_true',
                       help='Create a Spotify playlist from the recommendations (requires Spotify user authorization)')
    parser.add_argument('--playlist-public', action='store_true',
                       help='Make the created playlist public (default: private)')
    parser.add_argument('--playlist-description', type=str,
                       help='Custom description for the created playlist')
    parser.add_argument('-v', '--verbose', action='store_true',
                       help='Show detailed discovery and scoring process')
    parser.add_argument('-o', '--output', choices=['text', 'json', 'csv'], default='text',
                       help='Output format (default: text)')
    
    args = parser.parse_args()
    
    # Set up logging
    if args.verbose:
        logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
    else:
        logging.basicConfig(level=logging.WARNING)
    
    scout = None
    try:
        # Initialize scout with historical patterns and discovery options
        enable_historical = args.historical_patterns
        enable_lyrics = not args.no_lyrics_discovery
        enable_playlists = not args.no_playlist_discovery
        scout = SongScout(verbose=args.verbose,
                         enable_historical_patterns=enable_historical,
                         enable_lyrics_discovery=enable_lyrics,
                         enable_playlist_discovery=enable_playlists)

        # Disable taste profile if requested
        if args.no_taste_profile:
            scout.taste_profile = None
            if args.verbose:
                print("   Group taste profile disabled by --no-taste-profile")

        # Handle --taste-profile display mode
        if args.taste_profile:
            if scout.taste_profile:
                scout.taste_profile.display_full_profile()
            else:
                print("Group taste profile not available.")
            return 0

        if args.verbose:
            print(f"🚀 Music League Scout initialized")
            print(f"   Theme: '{args.theme}'")
            if args.description:
                print(f"   Description: '{args.description}'")
            print(f"   Target count: {args.number}")
            if args.era:
                print(f"   Era focus: {args.era}")
            if args.genre:
                print(f"   Genre focus: {args.genre}")
            if args.exclude_mainstream:
                print(f"   Excluding mainstream hits")
            if args.historical_patterns:
                print(f"   Using historical pattern analysis")
            if not args.no_lyrics_discovery:
                print(f"   Using lyrics-based discovery")
            else:
                print(f"   Lyrics discovery disabled")
            if not args.no_playlist_discovery:
                print(f"   Using playlist-based discovery")
            else:
                print(f"   Playlist discovery disabled")
            print(f"   Using NLP-powered analysis and ensemble models")
            if scout.taste_profile:
                print(f"   Group taste profile: {scout.taste_profile.stats_summary()}")
            if not args.allow_artist_duplicates:
                max_per_artist = math.ceil(args.number / 10)
                print(f"   Artist diversity: max {max_per_artist} songs per artist")
            else:
                print(f"   Artist diversity: unlimited (duplicates allowed)")
            print()
        
        # Use iterative search to ensure we get enough recommendations
        all_recommendations = iterative_search_for_recommendations(scout, args, args.number)
        
        if not all_recommendations:
            print("❌ No recommendations found. Try a different theme or lower the minimum score.")
            return 1
        
        # Apply artist diversity filter
        if args.verbose:
            print(f"📊 Applying final filters...")
        
        filtered_recommendations = apply_artist_diversity_filter(
            all_recommendations, 
            args.number, 
            args.allow_artist_duplicates, 
            args.verbose
        )
        
        # Ensure we have the exact number requested (or as close as possible)
        final_recommendations = filtered_recommendations[:args.number]
        
        # Output results
        output_recommendations(final_recommendations, args.output, args.theme, args.verbose)
        
        # Create Spotify playlist if requested
        if args.create_playlist and final_recommendations:
            print(f"\n🎵 Creating Spotify Playlist...")
            try:
                # Initialize playlist creator
                playlist_creator = SpotifyPlaylistCreator()
                
                # Authenticate with Spotify
                print("🔐 Authenticating with Spotify (this will open a browser window)...")
                if playlist_creator.authenticate():
                    print("✅ Spotify authentication successful")
                    
                    # Convert recommendations to format expected by playlist creator
                    playlist_recs = []
                    for rec in final_recommendations:
                        playlist_recs.append({
                            'title': rec.title,
                            'artist': rec.artist
                        })
                    
                    # Create the playlist
                    description = args.playlist_description or f"Scout recommendations for '{args.theme}'"
                    result = playlist_creator.create_playlist_from_recommendations(
                        recommendations=playlist_recs,
                        theme=args.theme,
                        description_suffix=description,
                        public=args.playlist_public
                    )
                    
                    if result.success:
                        print(f"✅ Playlist created successfully!")
                        print(f"   📋 Name: {result.playlist_name}")
                        print(f"   🔗 URL: {result.playlist_url}")
                        print(f"   🎵 Tracks added: {result.tracks_added}/{len(final_recommendations)}")
                        
                        if result.failed_tracks:
                            print(f"   ❌ Tracks not found on Spotify:")
                            for track in result.failed_tracks:
                                print(f"      • {track['title']} by {track['artist']}")
                    else:
                        print(f"❌ Playlist creation failed: {result.error_message}")
                else:
                    print("❌ Spotify authentication failed")
                    
            except Exception as e:
                print(f"❌ Playlist creation error: {e}")
                if args.verbose:
                    traceback.print_exc()
        
        return 0
        
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted by user")
        return 1
    except SystemExit as e:
        # Handle graceful exit from API overload
        if "API overload" in str(e):
            print("\n🚫 Exiting due to API overload")
            print("💡 Tips:")
            print("   • Try again in 10-30 minutes")
            print("   • Run during off-peak hours (early morning/late night)")
            print("   • Use smaller --number values to reduce API calls")
            print("   • Enable caching to reuse previous API responses")
        return 1
    except Exception as e:
        print(f"❌ Error: {e}")
        if args.verbose:
            traceback.print_exc()
        return 1
    finally:
        if scout:
            scout.close()

if __name__ == "__main__":
    sys.exit(main())