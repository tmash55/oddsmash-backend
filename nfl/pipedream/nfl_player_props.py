import os
import requests
import unicodedata
import re
import json
from datetime import datetime, timezone, timedelta
from supabase import create_client

# ENV VARS
SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]
ODDS_API_KEY = os.environ["ODDS_API_KEY"]
ODDS_API_BASE_URL = os.environ["ODDS_API_BASE_URL"]
UPSTASH_URL = os.environ.get("UPSTASH_REDIS_REST_URL")
UPSTASH_TOKEN = os.environ.get("UPSTASH_REDIS_REST_TOKEN")

# INIT CLIENTS
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

# Initialize Redis client if available
redis_client = None
if UPSTASH_URL and UPSTASH_TOKEN:
    import redis
    redis_client = redis.Redis(
        host=UPSTASH_URL.replace("https://", "").split(":")[0],
        port=6379,
        password=UPSTASH_TOKEN,
        ssl=True
    )
    print("Redis client initialized for game mapping lookup and current odds storage")

# SETTINGS
SPORT_KEY = "americanfootball_nfl"
REDIS_SPORT_KEY = "nfl"
SPORTSBOOKS = "draftkings,fanduel,betmgm,williamhill_us,espnbet,fanatics,hardrockbet,betrivers,novig,ballybet,pinnacle"
# Start with just TD markets for testing since those work in your smaller script
MARKETS = "player_anytime_td,player_1st_td,player_last_td"

# Full markets list (uncomment after TD markets are working)
# MARKETS = ",".join([
#     "player_passing_yards",
#     "player_passing_yards_alternate",
#     "player_rushing_yards", 
#     "player_rushing_yards_alternate",
#     "player_receiving_yards",
#     "player_receiving_yards_alternate",
#     "player_passing_touchdowns",
#     "player_passing_touchdowns_alternate",
#     "player_rushing_touchdowns",
#     "player_rushing_touchdowns_alternate", 
#     "player_receiving_touchdowns",
#     "player_receiving_touchdowns_alternate",
#     "player_anytime_td",
#     "player_1st_td",
#     "player_last_td",
#     "player_receptions",
#     "player_receptions_alternate",
#     "player_completions",
#     "player_completions_alternate",
#     "player_pass_attempts",
#     "player_pass_attempts_alternate",
#     "player_carries",
#     "player_carries_alternate",
#     "player_targets",
#     "player_targets_alternate",
#     "player_interceptions_thrown",
#     "player_interceptions_thrown_alternate",
#     "player_sacks_taken",
#     "player_sacks_taken_alternate"
# ])

# Map API markets to our standardized market names
MARKET_NAME_MAP = {
    "player_passing_yards": "Passing Yards",
    "player_passing_yards_alternate": "Passing Yards",
    "player_rushing_yards": "Rushing Yards",
    "player_rushing_yards_alternate": "Rushing Yards",
    "player_receiving_yards": "Receiving Yards",
    "player_receiving_yards_alternate": "Receiving Yards",
    "player_passing_touchdowns": "Passing Touchdowns",
    "player_passing_touchdowns_alternate": "Passing Touchdowns",
    "player_rushing_touchdowns": "Rushing Touchdowns",
    "player_rushing_touchdowns_alternate": "Rushing Touchdowns",
    "player_receiving_touchdowns": "Receiving Touchdowns",
    "player_receiving_touchdowns_alternate": "Receiving Touchdowns",
    "player_anytime_td": "Anytime Touchdown",
    "player_1st_td": "First Touchdown",
    "player_last_td": "Last Touchdown",
    "player_receptions": "Receptions",
    "player_receptions_alternate": "Receptions",
    "player_completions": "Completions",
    "player_completions_alternate": "Completions",
    "player_pass_attempts": "Pass Attempts",
    "player_pass_attempts_alternate": "Pass Attempts",
    "player_carries": "Carries",
    "player_carries_alternate": "Carries",
    "player_targets": "Targets",
    "player_targets_alternate": "Targets",
    "player_interceptions_thrown": "Interceptions Thrown",
    "player_interceptions_thrown_alternate": "Interceptions Thrown",
    "player_sacks_taken": "Sacks Taken",
    "player_sacks_taken_alternate": "Sacks Taken"
}


# Determine if a market is alternative based on name
ALTERNATIVE_MARKETS = {
    "player_passing_yards_alternate",
    "player_rushing_yards_alternate",
    "player_receiving_yards_alternate",
    "player_passing_touchdowns_alternate",
    "player_rushing_touchdowns_alternate",
    "player_receiving_touchdowns_alternate",
    "player_receptions_alternate",
    "player_completions_alternate",
    "player_pass_attempts_alternate",
    "player_carries_alternate",
    "player_targets_alternate",
    "player_interceptions_thrown_alternate",
    "player_sacks_taken_alternate"
}

# Define markets that use Yes/No instead of Over/Under
YES_NO_MARKETS = {
    "player_anytime_td",
    "player_1st_td", 
    "player_last_td"
}


ODDS_FORMAT = "american"

def normalize_name(name):
    """Normalize player name for consistent matching"""
    if not name:
        return ""
    
    name = unicodedata.normalize('NFKD', name)
    name = ''.join(c for c in name if not unicodedata.combining(c))
    name = name.encode('ascii', 'ignore').decode('ascii').lower()
    
    # Remove suffixes like Jr., Sr., II, III
    name = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", "", name)
    
    # Remove punctuation and whitespace normalization
    name = re.sub(r"[^\w\s]", "", name)  # removes periods, commas, hyphens
    name = re.sub(r"\s+", " ", name).strip()
    
    return name

def build_player_lookup():
    """Build lookup for player names to player_id and team info"""
    # Try a simpler approach - use limit with high number
    print(f"🔍 DEBUG - Attempting to fetch all players...")
    
    try:
        # First, get the total count
        count_result = supabase.from_("nfl_players").select("player_id", count="exact").execute()
        total_count = count_result.count
        print(f"🔍 DEBUG - Total players in database: {total_count}")
        
        # Fetch all records with a high limit
        all_players = (
            supabase
            .from_("nfl_players")
            .select("player_id, full_name, team_abbreviation, team_id")
            .order("player_id")
            .limit(5000)  # Set a high limit to get all records
            .execute()
            .data
        )
        
        print(f"🔍 DEBUG - Actually fetched: {len(all_players)} players")
        
        # Check for D/ST records specifically
        dst_players = [p for p in all_players if 'D/ST' in p.get('full_name', '')]
        print(f"🔍 DEBUG - D/ST players found: {len(dst_players)}")
        if dst_players:
            print(f"  Sample D/ST: {[p['full_name'] for p in dst_players[:3]]}")
            
    except Exception as e:
        print(f"❌ Error fetching players: {e}")
        # Fallback to pagination if limit approach fails
        all_players = []
        page_size = 1000
        offset = 0
        
        while True:
            batch = (
                supabase
                .from_("nfl_players")
                .select("player_id, full_name, team_abbreviation, team_id")
                .order("player_id")
                .range(offset, offset + page_size - 1)
                .execute()
                .data
            )
            
            if not batch:
                break
                
            all_players.extend(batch)
            print(f"🔍 DEBUG - Fallback batch: {len(batch)} players (total: {len(all_players)})")
            
            if len(batch) < page_size:
                break
                
            offset += page_size
    
    # Get team names separately to avoid any JOIN filtering issues
    teams = (
        supabase
        .from_("nfl_teams")
        .select("team_id, team_name")
        .execute()
        .data
    )
    
    # Create team lookup
    team_lookup = {t["team_id"]: t["team_name"] for t in teams}
    players = all_players
    lookup = {}
    debug_names = []  # For debugging specific players
    
    for p in players:
        name = normalize_name(p["full_name"])
        team_name = team_lookup.get(p["team_id"], "Unknown Team")
        lookup[name] = {
            "player_id": p["player_id"],
            "team_abbreviation": p["team_abbreviation"],
            "team_id": p["team_id"],
            "team_name": team_name,
            "full_name": p["full_name"]  # Add original name for debugging
        }
        
        # Debug specific problematic players
        if any(target in p["full_name"].lower() for target in ["saquon", "jalen hurts", "aj brown", "ceedee"]):
            debug_names.append(f"'{p['full_name']}' -> normalized: '{name}'")
    
    # Print debug info for specific players
    if debug_names:
        print(f"🔍 DEBUG - Problematic players in DB:")
        for debug_name in debug_names:
            print(f"  {debug_name}")
    
    print(f"🔍 DEBUG - Lookup built: {len(players)} players from DB -> {len(lookup)} in lookup")
    print(f"🔍 DEBUG - Teams loaded: {len(teams)} teams")
    
    # Test lookups for our problematic players and D/ST
    test_names = ["jalen hurts", "ceedee lamb", "saquon barkley", "aj brown", "carolina panthers dst", "new york giants dst"]
    print(f"🔍 DEBUG - Testing key lookups:")
    for test_name in test_names:
        found = test_name in lookup
        print(f"  '{test_name}': {'✅ FOUND' if found else '❌ NOT FOUND'}")
    
    # Check if any D/ST records were loaded
    dst_count = sum(1 for key in lookup.keys() if 'dst' in key)
    print(f"🔍 DEBUG - D/ST records in lookup: {dst_count}")
    
    return lookup

def match_player(name, lookup):
    """Match player name to our database record"""
    n = normalize_name(name)
    match = lookup.get(n)
    
    if not match:
        # Try fuzzy matching for common variations
        match = fuzzy_match_player(name, n, lookup)
    
    return match

def fuzzy_match_player(original_name, normalized_name, lookup):
    """Try fuzzy matching for player names with common variations"""
    # Try common name variations
    variations = generate_name_variations(normalized_name)
    
    for variation in variations:
        if variation in lookup:
            print(f"✅ Fuzzy matched '{original_name}' -> '{variation}' (found: {lookup[variation]['full_name']})")
            return lookup[variation]
    
    # Log failed matches with similar names for debugging
    similar_names = find_similar_names(normalized_name, lookup, max_results=3)
    if similar_names:
        print(f"❌ No match for '{original_name}' (normalized: '{normalized_name}')")
        print(f"   Similar names in DB: {', '.join(similar_names)}")
    else:
        print(f"❌ No match for '{original_name}' (normalized: '{normalized_name}') - no similar names found")
    
    return None

def generate_name_variations(normalized_name):
    """Generate common name variations for matching"""
    variations = set([normalized_name])
    
    # Handle initials - both directions
    # AJ -> A.J. and A.J. -> AJ
    words = normalized_name.split()
    if len(words) >= 2:
        # Check if first word is initials (2 chars, all letters)
        first_word = words[0]
        if len(first_word) == 2 and first_word.isalpha():
            # Add version with periods: "aj brown" -> "a j brown"
            spaced_initials = " ".join(first_word) + " " + " ".join(words[1:])
            variations.add(spaced_initials)
            
        # Handle space-separated initials: "a j brown" -> "aj brown"
        if len(words) >= 3 and len(words[0]) == 1 and len(words[1]) == 1:
            combined = words[0] + words[1] + " " + " ".join(words[2:])
            variations.add(combined)
    
    # Handle common nickname patterns and variations
    nickname_map = {
        # Common NFL player nickname mappings
        "ceedee": "cd",
        "cd": "ceedee",
        "saquon": "saquan",  # common misspelling
        "saquan": "saquon",
        # A.J. Brown variations
        "aj": "a j",
        "a j": "aj",
        # Common first name variations
        "jalen": "jaylen",
        "jaylen": "jalen",
    }
    
    for word in words:
        if word in nickname_map:
            alt_name = normalized_name.replace(word, nickname_map[word])
            variations.add(alt_name)
    
    return list(variations)

def find_similar_names(target_name, lookup, max_results=3):
    """Find similar names in the lookup for debugging"""
    target_words = set(target_name.split())
    similar_names = []
    
    for db_name, player_data in lookup.items():
        db_words = set(db_name.split())
        
        # Calculate word overlap
        common_words = target_words.intersection(db_words)
        if common_words:
            similarity_score = len(common_words) / max(len(target_words), len(db_words))
            if similarity_score > 0.3:  # At least 30% word overlap
                similar_names.append((player_data['full_name'], similarity_score))
    
    # Sort by similarity and return top results
    similar_names.sort(key=lambda x: x[1], reverse=True)
    return [name for name, score in similar_names[:max_results]]

def fetch_nfl_events():
    """Fetch upcoming NFL events from the odds API"""
    url = f"{ODDS_API_BASE_URL}/sports/{SPORT_KEY}/events?apiKey={ODDS_API_KEY}"
    response = requests.get(url)
    response.raise_for_status()
    return response.json()

def fetch_props_for_event(event_id):
    """Fetch prop odds for a specific event"""
    url = f"{ODDS_API_BASE_URL}/sports/{SPORT_KEY}/events/{event_id}/odds"
    params = {
        "apiKey": ODDS_API_KEY,
        "markets": MARKETS,
        "oddsFormat": ODDS_FORMAT,
        "bookmakers": SPORTSBOOKS,
        "includeSids": "true",
        "includeLinks": "true"
    }
    
    # Debug: Print the actual URL being requested
    print(f"🔗 API URL: {url}")
    print(f"📋 Markets param: {MARKETS}")
    
    try:
        response = requests.get(url, params=params)
        print(f"📊 Response status: {response.status_code}")
        
        if response.status_code == 422:
            print(f"❌ 422 Error response: {response.text}")
            print(f"🔗 Full URL with params: {response.url}")
        
        response.raise_for_status()
        return response.json()
    except requests.exceptions.HTTPError as e:
        print(f"❌ HTTP Error: {e}")
        print(f"🔗 Request URL: {response.url}")
        if hasattr(response, 'text'):
            print(f"📄 Response body: {response.text}")
        raise

def american_to_prob(o):
    """American → implied probability."""
    return (100.0/(o+100.0)) if o>0 else (-o/(-o+100.0))

def am_to_dec(o):
    """American → decimal odds."""
    return (1 + o/100.0) if o>0 else (1 + 100.0/abs(o))

def determine_primary_line(lines_data, has_alternates):
    """Determine primary line from all available lines"""
    if not lines_data:
        return None
        
    line_values = [float(x) for x in lines_data.keys()]
    
    if has_alternates:
        # When we have alternates, the primary is usually the most commonly offered
        line_book_counts = {}
        for line_str, sportsbooks in lines_data.items():
            count = 0
            for book_data in sportsbooks.values():
                if book_data.get('over') or book_data.get('under'):
                    count += 1
            line_book_counts[line_str] = count
        
        # Return line with most sportsbook coverage
        if line_book_counts:
            most_common = max(line_book_counts.items(), key=lambda x: x[1])
            return most_common[0]
    else:
        # For standard markets, just pick the most common line
        line_book_counts = {}
        for line_str, sportsbooks in lines_data.items():
            count = len([book for book, data in sportsbooks.items() 
                        if data.get('over') or data.get('under')])
            line_book_counts[line_str] = count
        
        if line_book_counts:
            most_common = max(line_book_counts.items(), key=lambda x: x[1])
            return most_common[0]
    
    return str(line_values[0]) if line_values else None

def store_current_odds_in_redis(records):
    """
    Store current odds in Redis with:
      - avg_price & avg_decimal if ≥1 book has that side
      - fair_odds & ev_pct if ≥2 books have both sides
    """
    if not redis_client:
        print("⚠️ No Redis client—skipping current odds storage")
        return

    print(f"📊 Processing {len(records)} records for Redis storage…")

    # Group records by player_id + market
    grouped = {}
    for rec in records:
        key = f"{rec['player_id']}_{rec['market']}"
        g = grouped.setdefault(key, {
            'player_id':      rec['player_id'],
            'description':    rec['full_name'],
            'team':           rec['team_abbreviation'],
            'team_name':      rec['team_name'],
            'market':         rec['market'],
            'event_id':       rec['vendor_event_id'],
            'home_team':      rec['home_team'],
            'away_team':      rec['away_team'],
            'commence_time':  rec['commence_time'],
            'lines':          {},
            'has_alternates': False,
        })
        if rec['is_alternative']:
            g['has_alternates'] = True

        line = str(rec['line'])
        books = g['lines'].setdefault(line, {})
        books.setdefault(rec['sportsbook'], {'over': None, 'under': None})

        if rec.get('over_price') is not None:
            books[rec['sportsbook']]['over'] = {
                'price':       rec['over_price'],
                'link':        rec['over_link'],
                'sid':         rec['over_sid'],
                'last_update': rec['updated_at'],
            }
        if rec.get('under_price') is not None:
            books[rec['sportsbook']]['under'] = {
                'price':       rec['under_price'],
                'link':        rec['under_link'],
                'sid':         rec['under_sid'],
                'last_update': rec['updated_at'],
            }

    # Write back with metrics
    count = 0
    for data in grouped.values():
        data['primary_line'] = determine_primary_line(data['lines'], data['has_alternates'])
        data['last_updated'] = datetime.now(timezone.utc).isoformat()

        metrics = {}
        for line, books in data['lines'].items():
            # full_books = those with BOTH over & under
            full_books = {
                b: books[b] for b in books
                if books[b].get('over') and books[b].get('under')
                   and books[b]['over']['price'] is not None
                   and books[b]['under']['price'] is not None
            }

            # fair probabilities only if ≥2 full books
            if len(full_books) >= 2:
                over_ps   = [american_to_prob(full_books[b]['over']['price']) for b in full_books]
                under_ps  = [american_to_prob(full_books[b]['under']['price']) for b in full_books]
                p_mean    = sum(over_ps) / len(over_ps)
                q_mean    = sum(under_ps) / len(under_ps)
                vig_sum   = p_mean + q_mean
                fair_over = p_mean / vig_sum
                fair_under= q_mean / vig_sum
            else:
                fair_over = fair_under = None

            # helper to convert probability back to American odds
            def to_american(p):
                if p is None or p in (0,1): return None
                return round(-100 * (p/(1-p))) if p > 0.5 else round(100 * ((1-p)/p))

            fo = to_american(fair_over)
            fu = to_american(fair_under)

            metrics[line] = {}
            for side, fair_p, fair_odds in (
                ('over',  fair_over,  fo),
                ('under', fair_under, fu)
            ):
                # gather side prices
                side_prices = [
                    (b, books[b][side]['price'])
                    for b in books
                    if books[b].get(side) and books[b][side]['price'] is not None
                ]
                if not side_prices:
                    continue

                # 1) compute decimal odds list
                decs = [am_to_dec(p) for _, p in side_prices]

                # 2) average decimal
                avg_decimal = sum(decs) / len(decs)

                # 3) convert back to American, handling positive/negative properly
                if avg_decimal <= 2.0:  # If implied probability > 50%
                    avg_american = round(-100 / (avg_decimal - 1))
                else:  # If implied probability <= 50%
                    avg_american = round(100 * (avg_decimal - 1))

                # best price/book - for positive odds, higher is better; for negative odds, closer to zero is better
                def compare_odds(x, y):
                    x_price = x[1]
                    y_price = y[1]
                    # If both positive or both negative, simple comparison
                    if (x_price > 0 and y_price > 0) or (x_price < 0 and y_price < 0):
                        return x_price > y_price
                    # If mixed signs, positive is always better
                    return x_price > 0

                best_book, best_price = max(side_prices, key=lambda x: x[1])

                # EV only if fair_p exists
                if fair_p is not None:
                    profit = (best_price/100.0) if best_price > 0 else (100.0/abs(best_price))
                    ev_pct = (fair_p * profit - (1 - fair_p)) * 100.0
                else:
                    ev_pct = None

                # value_pct calculation using decimal odds
                best_dec = am_to_dec(best_price)
                value_pct = (best_dec / avg_decimal - 1) * 100.0

                metrics[line][side] = {
                    'avg_decimal':    avg_decimal,
                    'avg_price':      avg_american,  # Changed from avg_american for consistency
                    'fair_odds':      fair_odds,
                    'ev_pct':         ev_pct,
                    'best_book':      best_book,
                    'best_price':     best_price,
                    'value_pct':      value_pct,
                }

        data['metrics'] = metrics

        # push to Redis
        redis_key = f"odds:{REDIS_SPORT_KEY}:{data['player_id']}:{data['market'].lower()}"
        try:
            redis_client.setex(redis_key, 3*3600, json.dumps(data))
            count += 1
        except Exception as e:
            print(f"❌ Error storing {redis_key}: {e}")

    print(f"✅ Stored {count} player+market odds with metrics in Redis")


def process_yesno_market(outcome, market_key, market_display_name, sportsbook, vendor_event_id, 
                        home_team, away_team, commence_time, player_lookup, current_time):
    """Process a single Yes/No market outcome (like TD markets)"""
    full_name = outcome.get("description", "")
    player_match = match_player(full_name, player_lookup)
    
    if not player_match or not player_match.get("player_id"):
        # Detailed logging is now handled in match_player function
        return None
    
    player_id = player_match["player_id"]
    team_abbreviation = player_match.get("team_abbreviation")
    team_name = player_match.get("team_name")
    
    # Skip if no team info
    if not team_abbreviation or not team_name:
        print(f"⚠️ Skipping {full_name} - missing team info")
        return None
    
    side = outcome.get("name", "").lower()  # "yes" or "no"
    price = outcome.get("price")
    link = outcome.get("link")
    sid = outcome.get("sid")
    
    if not side or price is None:
        return None
    
    # For Yes/No markets, we use a standardized line value
    line = 0.5
    
    record = {
        "vendor_event_id": vendor_event_id,
        "vendor_name": "the-odds-api",
        "player_id": player_id,
        "full_name": full_name,
        "player_name": full_name,
        "market": market_display_name,
        "line": line,
        "sportsbook": sportsbook,
        "over_price": None,
        "under_price": None,
        "over_link": None,
        "under_link": None,
        "over_sid": None,
        "under_sid": None,
        "is_alternative": False,  # TD markets are typically not alternative
        "home_team": home_team,
        "away_team": away_team,
        "team_abbreviation": team_abbreviation,
        "team_name": team_name,
        "commence_time": commence_time,
        "sport_key": SPORT_KEY,
        "created_at": current_time,
        "updated_at": current_time
    }
    
    # Map Yes/No to Over/Under for consistency with storage format
    if side == "yes":
        record["over_price"] = price
        record["over_link"] = link
        record["over_sid"] = sid
    elif side == "no":
        record["under_price"] = price
        record["under_link"] = link
        record["under_sid"] = sid
    
    return record

def process_event_odds(event_props, player_lookup):
    """Process odds for a single event and return records for Redis storage"""
    vendor_event_id = event_props.get("id")
    home_team = event_props.get("home_team")
    away_team = event_props.get("away_team")
    commence_time = event_props.get("commence_time")
    
    print(f"PROCESSING event {vendor_event_id}: {away_team} @ {home_team}")
    
    records = []
    current_time = datetime.now(timezone.utc).isoformat()
    
    # Process each bookmaker's odds
    for bookmaker in event_props.get("bookmakers", []):
        sportsbook = bookmaker.get("title", "").lower()
        
        for market in bookmaker.get("markets", []):
            market_key = market.get("key")
            market_display_name = MARKET_NAME_MAP.get(market_key, market_key)
            is_alternative = market_key in ALTERNATIVE_MARKETS
            
            # Handle Yes/No markets differently
            if market_key in YES_NO_MARKETS:
                for outcome in market.get("outcomes", []):
                    yesno_record = process_yesno_market(
                        outcome, market_key, market_display_name, sportsbook,
                        vendor_event_id, home_team, away_team, commence_time,
                        player_lookup, current_time
                    )
                    if yesno_record:
                        # Check if we already have a record for this player/market/sportsbook
                        existing_record = None
                        for record in records:
                            if (record["player_id"] == yesno_record["player_id"] and 
                                record["market"] == yesno_record["market"] and
                                record["line"] == yesno_record["line"] and
                                record["sportsbook"] == yesno_record["sportsbook"]):
                                existing_record = record
                                break
                        
                        if existing_record:
                            # Update existing record with new side data
                            if yesno_record["over_price"] is not None:
                                existing_record["over_price"] = yesno_record["over_price"]
                                existing_record["over_link"] = yesno_record["over_link"]
                                existing_record["over_sid"] = yesno_record["over_sid"]
                            if yesno_record["under_price"] is not None:
                                existing_record["under_price"] = yesno_record["under_price"]
                                existing_record["under_link"] = yesno_record["under_link"]
                                existing_record["under_sid"] = yesno_record["under_sid"]
                        else:
                            # Add new record
                            records.append(yesno_record)
                            
            else:
                # Handle regular Over/Under markets
                for outcome in market.get("outcomes", []):
                    full_name = outcome.get("description", "")
                    player_match = match_player(full_name, player_lookup)
                    
                    if not player_match or not player_match.get("player_id"):
                        # Detailed logging is now handled in match_player function
                        continue
                    
                    player_id = player_match["player_id"]
                    team_abbreviation = player_match.get("team_abbreviation")
                    team_name = player_match.get("team_name")
                    
                    # Skip if no team info (shouldn't happen with NFL data)
                    if not team_abbreviation or not team_name:
                        print(f"⚠️ Skipping {full_name} - missing team info")
                        continue
                    
                    line = outcome.get("point")
                    over_under = outcome.get("name", "").lower()
                    price = outcome.get("price")
                    link = outcome.get("link")
                    sid = outcome.get("sid")
                    
                    if not over_under or price is None or line is None:
                        continue
                    
                    # Find or create record for this player/market/line/sportsbook combination
                    existing_record = None
                    for record in records:
                        if (record["player_id"] == player_id and 
                            record["market"] == market_display_name and
                            record["line"] == float(line) and
                            record["sportsbook"] == sportsbook):
                            existing_record = record
                            break
                    
                    if not existing_record:
                        existing_record = {
                            "vendor_event_id": vendor_event_id,
                            "vendor_name": "the-odds-api",
                            "player_id": player_id,
                            "full_name": full_name,
                            "player_name": full_name,
                            "market": market_display_name,
                            "line": float(line),
                            "sportsbook": sportsbook,
                            "over_price": None,
                            "under_price": None,
                            "over_link": None,
                            "under_link": None,
                            "over_sid": None,
                            "under_sid": None,
                            "is_alternative": is_alternative,
                            "home_team": home_team,
                            "away_team": away_team,
                            "team_abbreviation": team_abbreviation,
                            "team_name": team_name,
                            "commence_time": commence_time,
                            "sport_key": SPORT_KEY,
                            "created_at": current_time,
                            "updated_at": current_time
                        }
                        records.append(existing_record)
                    
                    # Update the record with over/under data
                    if over_under == "over":
                        existing_record["over_price"] = price
                        existing_record["over_link"] = link
                        existing_record["over_sid"] = sid
                    elif over_under == "under":
                        existing_record["under_price"] = price
                        existing_record["under_link"] = link
                        existing_record["under_sid"] = sid
    
    print(f"SUCCESS: Processed {len(records)} odds records for event {vendor_event_id}")
    return records

def main():
    print("STARTING NFL odds import...")
    
    # Build player lookup table
    player_lookup = build_player_lookup()
    print(f"Loaded {len(player_lookup)} NFL players")
    
    # Fetch upcoming events from odds API
    events = fetch_nfl_events()
    print(f"FETCHED: {len(events)} total events from API")
    
    now = datetime.now(timezone.utc)
    print(f"CURRENT TIME: {now.isoformat()}")
    
    # Debug: Show first few events and their times
    if events:
        print("SAMPLE EVENTS:")
        for i, event in enumerate(events[:3]):
            commence_time = event.get("commence_time", "")
            print(f"  {i+1}. {event.get('away_team', '')} @ {event.get('home_team', '')} - {commence_time}")
    
    # Filter for events within next 7 days (more flexible during offseason)
    future_events = [
        e for e in events
        if now <= datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00")) <= now + timedelta(days=7)
    ]
    
    # If no events in next 7 days, process all available events (useful during offseason testing)
    if not future_events and events:
        print("⚠️ No events in next 7 days, processing all available events for testing...")
        future_events = events[:5]  # Limit to first 5 for testing
        
    print(f"TARGET: Processing {len(future_events)} upcoming events")
    
    all_records = []
    success_count = 0
    
    for i, event in enumerate(future_events, 1):
        try:
            print(f"[{i}/{len(future_events)}] Processing event {event['id']}...")
            
            # Fetch props for this event
            event_odds = fetch_props_for_event(event["id"])
            
            # Process into records for Redis
            records = process_event_odds(event_odds, player_lookup)
            
            # Add to collection
            all_records.extend(records)
            success_count += 1
            
        except Exception as e:
            print(f"WARNING: Failed to process event {event['id']}: {e}")
    
    # Store current odds in Redis
    if all_records:
        store_current_odds_in_redis(all_records)
        print(f"SUCCESS: Processed current odds for Redis storage")
    else:
        print("WARNING: No odds records to store")
    
    print(f"COMPLETED! Processed {success_count}/{len(future_events)} events")

if __name__ == "__main__":
    main() 