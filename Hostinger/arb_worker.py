#!/usr/bin/env python3
import os
import json
from datetime import datetime, timezone
import redis
from dotenv import load_dotenv

# Load environment variables
load_dotenv("/opt/oddsmash/.env")

UPSTASH_URL   = os.environ["UPSTASH_REDIS_REST_URL"]
UPSTASH_TOKEN = os.environ["UPSTASH_REDIS_REST_TOKEN"]

OUTPUT_KEY    = "feature:arbitrage_opportunities"
TTL_SECONDS   = 3 * 3600  # 3 hours
MIN_ARB_PCT   = 0.5        # minimum % to track

# Pagination/size controls to avoid Upstash 10MB request limit
# We'll keep a trimmed TOP-N at OUTPUT_KEY for backward compatibility
# and store full results paginated under OUTPUT_KEY+":v2" with an index key
MAX_LEGACY_ITEMS = int(os.getenv("ARB_MAX_LEGACY_ITEMS", "300"))
CHUNK_ITEMS      = int(os.getenv("ARB_CHUNK_ITEMS", "400"))
V2_BASE_KEY      = OUTPUT_KEY + ":v2"

SPORT_PATTERNS = ("odds:mlb:*", "odds:wnba:*", "odds:ncaaf:*", "odds:nfl:*")

# Redis client
redis_client = redis.Redis(
    host=UPSTASH_URL.replace("https://", "").split(":")[0],
    port=6379,
    password=UPSTASH_TOKEN,
    ssl=True,
    decode_responses=True,
)

def to_decimal(odds: float) -> float:
    return (odds / 100 + 1) if odds > 0 else (100 / abs(odds) + 1)

def calculate_arb(over_odds: float, under_odds: float):
    over_dec = to_decimal(over_odds)
    under_dec = to_decimal(under_odds)
    over_prob = 1 / over_dec
    under_prob = 1 / under_dec
    total_prob = over_prob + under_prob
    if total_prob < 1:
        profit_pct = ((1 - total_prob) / total_prob) * 100
        over_pct   = (1 / over_dec) / total_prob * 100
        under_pct  = (1 / under_dec) / total_prob * 100
        return profit_pct, over_pct, under_pct
    return 0, 0, 0

def scan_and_get(pattern, chunk_size=500):
    """Yield (key, value) for all keys matching pattern using batched MGET."""
    cursor = 0
    while True:
        cursor, keys = redis_client.scan(cursor=cursor, match=pattern, count=chunk_size)
        if keys:
            values = redis_client.mget(keys)
            yield from zip(keys, values)
        if cursor == 0:
            break

def load_old_snapshot():
    """Load previous feature key and index by pointer for history merge."""
    old = {}
    existing_raw = redis_client.get(OUTPUT_KEY)
    if existing_raw:
        try:
            for row in json.loads(existing_raw):
                ptr = row.get("pointer")
                if ptr:
                    old[ptr] = row
        except Exception:
            pass
    return old

def get_book_entry_for_line(obj, line, book_name, side):
    """
    Handles both player props (no 'sportsbooks' layer) and game lines (with 'sportsbooks').
    Returns (sid, link) tuple or (None, None) if not found.
    """
    books_for_line = (obj.get("lines", {}) or {}).get(line, {})

    # Detect structure
    if isinstance(books_for_line, dict) and "sportsbooks" in books_for_line:
        books_dict = books_for_line.get("sportsbooks", {})
    else:
        books_dict = books_for_line

    # Case-insensitive match for book_name
    book_entry = None
    if book_name:
        for bname, bdata in books_dict.items():
            if bname.lower() == book_name.lower():
                book_entry = bdata
                break

    # Fallback: first available book
    if not book_entry and books_dict:
        book_entry = next(iter(books_dict.values()))

    if not book_entry:
        return None, None

    side_entry = book_entry.get(side) or {}
    return side_entry.get("sid"), side_entry.get("link")

def find_arb_opportunities():
    now_iso = datetime.now(timezone.utc).isoformat()
    old_data = load_old_snapshot()
    opportunities = []

    for pattern in SPORT_PATTERNS:
        for key, raw in scan_and_get(pattern):
            if not raw:
                continue
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue

            lines = data.get('lines')
            if not isinstance(lines, dict):
                continue
            sport = pattern.split(":")[1].upper()
            description = data.get('description')

            for line, books in lines.items():
                if not isinstance(books, dict):
                    continue
                best_over  = {'odds': float('-inf'), 'book': None, 'sid': None, 'link': None}
                best_under = {'odds': float('-inf'), 'book': None, 'sid': None, 'link': None}

                for book, odds in books.items():
                    if not isinstance(odds, dict):
                        continue
                    over_data = odds.get('over')
                    if isinstance(over_data, dict) and over_data.get('price') is not None:
                        if over_data['price'] > best_over['odds']:
                            best_over.update({
                                'odds': over_data['price'],
                                'book': book,
                                'sid': over_data.get('sid'),
                                'link': over_data.get('link')
                            })
                    under_data = odds.get('under')
                    if isinstance(under_data, dict) and under_data.get('price') is not None:
                        if under_data['price'] > best_under['odds']:
                            best_under.update({
                                'odds': under_data['price'],
                                'book': book,
                                'sid': under_data.get('sid'),
                                'link': under_data.get('link')
                            })

                if best_over['odds'] == float('-inf') or best_under['odds'] == float('-inf'):
                    continue

                arb_pct, over_pct, under_pct = calculate_arb(best_over['odds'], best_under['odds'])
                if arb_pct < MIN_ARB_PCT:
                    continue

                prev = old_data.get(key)
                found_at = prev["found_at"] if prev and "found_at" in prev else now_iso

                opportunities.append({
                    'sport': sport,
                    'event_id': data.get('event_id'),
                    'description': description,
                    'market_key': data.get('market') or data.get('market_key'),
                    'line': line,
                    'arb_percentage': round(arb_pct, 2),
                    'over_book': best_over['book'],
                    'over_odds': best_over['odds'],
                    'over_sid': best_over['sid'],
                    'over_link': best_over['link'],
                    'over_stake_pct': round(over_pct, 2),
                    'under_book': best_under['book'],
                    'under_odds': best_under['odds'],
                    'under_sid': best_under['sid'],
                    'under_link': best_under['link'],
                    'under_stake_pct': round(under_pct, 2),
                    'game': f"{data.get('away_team')} @ {data.get('home_team')}",
                    'start_time': data.get('commence_time'),
                    'pointer': key,
                    'found_at': found_at,
                    'last_seen': now_iso
                })

    return opportunities

def save_opportunities(opportunities):
    # Sort descending by arbitrage percentage
    opportunities.sort(key=lambda x: x.get('arb_percentage', 0), reverse=True)

    # 1) Backward-compatible trimmed list at the legacy key
    legacy_payload = opportunities[:MAX_LEGACY_ITEMS]
    redis_client.set(OUTPUT_KEY, json.dumps(legacy_payload), ex=TTL_SECONDS)

    # 2) Full payload, paginated per sport into pages of CHUNK_ITEMS
    by_sport = {}
    for opp in opportunities:
        sport = (opp.get('sport') or 'UNKNOWN')
        by_sport.setdefault(sport, []).append(opp)

    index = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "ttl": TTL_SECONDS,
        "pages": []  # list of { key, sport, count }
    }

    total_pages = 0
    for sport, items in by_sport.items():
        # chunk
        page_num = 0
        for i in range(0, len(items), CHUNK_ITEMS):
            chunk = items[i:i+CHUNK_ITEMS]
            page_key = f"{V2_BASE_KEY}:{sport}:{page_num}"
            redis_client.set(page_key, json.dumps(chunk), ex=TTL_SECONDS)
            index["pages"].append({
                "key": page_key,
                "sport": sport,
                "count": len(chunk),
            })
            page_num += 1
            total_pages += 1

    # 3) Write index last (small)
    index_key = f"{V2_BASE_KEY}:index"
    redis_client.set(index_key, json.dumps(index), ex=TTL_SECONDS)

    print(f"Saved {len(legacy_payload)} (legacy) to {OUTPUT_KEY} and {total_pages} pages indexed at {index_key}")

def main():
    try:
        redis_client.ping()
        print("✅ Connected to Redis")
        opps = find_arb_opportunities()
        save_opportunities(opps)
    except redis.ConnectionError:
        print("❌ Redis connection failed")
    except Exception as e:
        print(f"❌ Error: {e}")

if __name__ == "__main__":
    main()