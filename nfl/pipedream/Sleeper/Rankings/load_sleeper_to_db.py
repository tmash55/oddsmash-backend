import os
import re
import argparse
from datetime import datetime
from difflib import SequenceMatcher

from supabase import create_client


# ------- Config -------
DEFAULT_INPUT = os.path.join(os.path.dirname(__file__), 'sleeper_rankings_top_300.txt')
DEFAULT_SEASON = 2025
DEFAULT_PLATFORM_ID = 3  # Sleeper
DEFAULT_SOURCE = 'sleeper'
DEFAULT_NOTE = 'Sleeper Top 300'


# ------- Supabase Client -------
# Hardcoded per request
SUPABASE_URL = 'https://mcnbnrpaqretktdiglqd.supabase.co'
SUPABASE_KEY = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Im1jbmJucnBhcXJldGt0ZGlnbHFkIiwicm9sZSI6ImFub24iLCJpYXQiOjE3NDUyNjY0NDIsImV4cCI6MjA2MDg0MjQ0Mn0.p00Rdp73AiS8wlNtwSYnxBOJ-gIQkW7InuaWV-XaxfI'

supabase = create_client(SUPABASE_URL, SUPABASE_KEY)


# ------- Matching Helpers (same approach as ESPN/Yahoo loaders) -------
def fuzzy_match_player(scraped_name: str, scraped_position: str, scraped_team: str, nfl_players: list):
    """Return best matching player and score with stricter, name-first logic.

    Rules:
    - Compare last names; require exact last-name match unless the overall name match is very strong
      (guards against e.g. "Kyle Shurmur" matching "Kyler Murray").
    - Only add position/team bonuses after a minimum base name similarity is met.
    - Keep bonuses small so they cannot overpower a weak name match.
    """

    def normalize_name(n: str) -> str:
        n = (n or '').strip().lower()
        # Remove punctuation commonly found in names (apostrophes, periods, commas, hyphens)
        n = re.sub(r"[\'\.,-]", " ", n)
        # Collapse whitespace
        n = re.sub(r"\s+", " ", n).strip()
        return n

    SUFFIX_TOKENS = {"jr", "sr", "ii", "iii", "iv", "v"}

    def remove_suffix_tokens(n: str) -> str:
        n = normalize_name(n)
        if not n:
            return n
        parts = n.split()
        # Remove one or more trailing generational suffix tokens
        while parts and parts[-1] in SUFFIX_TOKENS:
            parts.pop()
        return " ".join(parts)

    def last_name(n: str) -> str:
        n = remove_suffix_tokens(n)
        if not n:
            return ''
        parts = n.split()
        return parts[-1] if parts else ''

    # Thresholds tuned to avoid false positives while keeping legit matches
    BASE_NAME_THRESHOLD = 0.78  # minimum name similarity to even consider a candidate
    STRONG_NAME_THRESHOLD = 0.92  # allow different last names only if extremely strong overall match
    FINAL_ACCEPT_THRESHOLD = 0.80  # final score required to accept best match

    # Compare names with suffixes removed to avoid false negatives like
    # "Luther Burden" vs "Luther Burden III"
    name_clean = remove_suffix_tokens(scraped_name)
    pos_clean = (scraped_position or '').strip().upper()
    team_clean = (scraped_team or '').strip().upper()
    scraped_last = last_name(scraped_name)

    best_match = None
    best_score = 0.0

    for player in nfl_players:
        db_name_raw = player.get('full_name') or ''
        db_name = remove_suffix_tokens(db_name_raw)
        db_pos = (player.get('position_abbreviation') or '').strip().upper()
        db_team = (player.get('team_abbreviation') or '').strip().upper()

        if not db_name:
            continue

        db_last = last_name(db_name_raw)
        names_last_equal = scraped_last and db_last and (scraped_last == db_last)

        name_score = SequenceMatcher(None, name_clean, db_name).ratio()

        # Guard: if last names differ, only consider if the name match is extremely strong
        if not names_last_equal and name_score < STRONG_NAME_THRESHOLD:
            continue

        # Require a minimum base name similarity regardless
        if name_score < BASE_NAME_THRESHOLD:
            continue

        # Small bonuses that cannot dominate weak name similarity
        position_bonus = 0.0
        if pos_clean and db_pos:
            if pos_clean == db_pos:
                position_bonus = 0.05
            elif pos_clean in ['RB', 'FB'] and db_pos in ['RB', 'FB']:
                position_bonus = 0.03

        team_bonus = 0.0
        if team_clean and db_team and team_clean == db_team:
            team_bonus = 0.05

        final_score = name_score + position_bonus + team_bonus

        if final_score > best_score:
            best_score = final_score
            best_match = player

    # Final acceptance check
    if best_match and best_score >= FINAL_ACCEPT_THRESHOLD:
        return best_match, best_score
    return None, 0.0


def fetch_nfl_players():
    all_players = []
    page_size = 1000
    offset = 0
    while True:
        resp = (
            supabase
            .table('nfl_players')
            .select('player_id, full_name, position_abbreviation, team_abbreviation')
            .range(offset, offset + page_size - 1)
            .execute()
        )
        if not resp.data:
            break
        all_players.extend(resp.data)
        if len(resp.data) < page_size:
            break
        offset += page_size
    return all_players


# ------- Parsing -------
STATUS_TOKENS = {'QUES', 'PUP', 'SUS'}


def parse_line(line: str):
    """Parse a single text line like: 1. Ja'Marr Chase (CIN) - WR Ques
    Returns dict with overall_rank, full_name, Team, Position
    """
    # Remove leading/trailing spaces
    s = line.strip()
    if not s:
        return None

    # Overall rank prefix "1. "
    m = re.match(r'^(\d+)\.\s+(.*)$', s)
    if not m:
        return None
    overall_rank = int(m.group(1))
    rest = m.group(2)

    # Extract name, team in parens, position after hyphen
    # Name may contain spaces, apostrophes and punctuation; team can be empty parens
    m2 = re.match(r"^(.*?)\s*\(([^)]*)\)\s*-\s*(.+)$", rest)
    if not m2:
        # If no team parens, try without team
        m3 = re.match(r"^(.*?)\s*-\s*(.+)$", rest)
        if not m3:
            return None
        full_name = m3.group(1).strip()
        team = ''
        pos_part = m3.group(2).strip()
    else:
        full_name = m2.group(1).strip()
        team = (m2.group(2) or '').strip().upper()
        pos_part = m2.group(3).strip()

    # Position is first token of pos_part (discard status tokens)
    pos_tokens = pos_part.split()
    position = pos_tokens[0].upper() if pos_tokens else ''

    # Clean known status suffixes from name or after position
    # e.g., "WR Ques" -> position=WR; ignore remaining

    return {
        'overall_rank': overall_rank,
        'full_name': full_name,
        'Team': team,
        'Position': position,
    }


def parse_file(path: str):
    rows = []
    with open(path, 'r', encoding='utf-8') as f:
        for line in f:
            parsed = parse_line(line)
            if parsed:
                rows.append(parsed)
    return rows


# ------- Build and Insert fantasy_values -------
def insert_fantasy_values(records, batch_size=50):
    total = 0
    for i in range(0, len(records), batch_size):
        batch = records[i:i+batch_size]
        resp = supabase.table('fantasy_values').insert(batch).execute()
        total += len(resp.data or batch)
    return total


def main():
    parser = argparse.ArgumentParser(description='Load Sleeper Top 300 text rankings into fantasy_values')
    parser.add_argument('--input', default=DEFAULT_INPUT, help='Path to sleeper_rankings_top_300.txt')
    parser.add_argument('--season', type=int, default=DEFAULT_SEASON)
    parser.add_argument('--platform-id', type=int, default=DEFAULT_PLATFORM_ID)
    args = parser.parse_args()

    print(f"📄 Reading: {args.input}")
    parsed_rows = parse_file(args.input)
    if not parsed_rows:
        print('❌ No rows parsed from input file')
        return
    print(f"✅ Parsed {len(parsed_rows)} rows")

    # Build position_rank counters
    pos_counts = {}

    # Fetch players for matching
    print('🔍 Loading nfl_players for matching...')
    nfl_players = fetch_nfl_players()
    print(f"✅ Loaded {len(nfl_players)} nfl_players")

    matched = []
    unmatched = []
    skipped_special = 0

    for i, row in enumerate(parsed_rows, start=1):
        if i % 50 == 0:
            print(f"   Processing {i}/{len(parsed_rows)}...")

        full_name = row['full_name']
        position = row['Position']
        team = row['Team']
        overall_rank = row['overall_rank']

        # Skip DEF and K per requirements
        if position in { 'K', 'DEF', 'DST', 'D/ST' }:
            skipped_special += 1
            continue

        # Compute position_rank (sequential per position)
        pos_counts[position] = pos_counts.get(position, 0) + 1
        position_rank = pos_counts[position]

        match, score = fuzzy_match_player(full_name, position, team, nfl_players)
        if not match:
            unmatched.append({
                'full_name': full_name,
                'Position': position,
                'Team': team,
                'overall_rank': overall_rank,
            })
            continue

        rec = {
            'player_id': match['player_id'],
            'platform_id': args.platform_id,
            'overall_rank': overall_rank,
            'position_rank': position_rank,
            'platform_adp': None,
            'season': args.season,
            'source_url': DEFAULT_SOURCE,
            'note': DEFAULT_NOTE,
        }
        matched.append(rec)

    print(f"📊 Matched: {len(matched)}  |  Unmatched: {len(unmatched)}  |  Skipped (K/DEF): {skipped_special}")
    if unmatched:
        print('   Sample unmatched:')
        for u in unmatched[:10]:
            print(f"   - {u['overall_rank']}. {u['full_name']} ({u['Team']}) - {u['Position']}")

    if matched:
        print('💾 Inserting into fantasy_values...')
        total = insert_fantasy_values(matched)
        print(f"✅ Inserted {total} rows into fantasy_values")
    else:
        print('⚠️ Nothing to insert')

    print('✅ Done:', datetime.utcnow().isoformat())


if __name__ == '__main__':
    main()


