#!/usr/bin/env python3
import os
import json
import redis
from datetime import datetime, timezone
from dotenv import load_dotenv

# ------------------ Config ------------------

# Load environment variables (adjust path if needed)
load_dotenv("/opt/oddsmash/.env")

UPSTASH_URL   = os.environ["UPSTASH_REDIS_REST_URL"]
UPSTASH_TOKEN = os.environ["UPSTASH_REDIS_REST_TOKEN"]

OUTPUT_KEY   = "feature:high_ev_pct"
TTL_SECONDS  = 3 * 3600
EV_THRESHOLD = 3.0  # % edge cutoff

# Pagination/size controls to avoid Upstash 10MB request limit
# Keep a trimmed TOP-N at OUTPUT_KEY for backward compatibility
# Store full results paginated under OUTPUT_KEY+":v2" with a small index
MAX_LEGACY_ITEMS = int(os.getenv("EV_MAX_LEGACY_ITEMS", "300"))
CHUNK_ITEMS      = int(os.getenv("EV_CHUNK_ITEMS", "400"))
V2_BASE_KEY      = OUTPUT_KEY + ":v2"

# ------------------ Redis client ------------------

redis_client = redis.Redis(
    host=UPSTASH_URL.replace("https://", "").split(":")[0],
    port=6379,
    password=UPSTASH_TOKEN,
    ssl=True,
    decode_responses=True,
)

# ------------------ Helpers ------------------

def scan_and_get(pattern, chunk_size=500):
    """
    Efficiently scan Redis keys matching a pattern and MGET them in chunks.
    Yields (key, value) tuples.
    """
    cursor = 0
    while True:
        cursor, keys = redis_client.scan(
            cursor=cursor, match=pattern, count=chunk_size
        )
        if keys:
            values = redis_client.mget(keys)
            yield from zip(keys, values)
        if cursor == 0:
            break

# ------------------ Main logic ------------------

def build_high_ev_list():
    now_iso = datetime.now(timezone.utc).isoformat()

    # Load previous snapshot for found_at timestamps
    old_by_pointer = {}
    existing_raw = redis_client.get(OUTPUT_KEY)
    if existing_raw:
        try:
            for row in json.loads(existing_raw):
                ptr = row.get("pointer")
                if ptr:
                    old_by_pointer[ptr] = row
        except Exception:
            pass  # ignore parse errors; rebuild cleanly

    high_ev = []

    # Scan each sport's odds keys
    for pattern in (
        "odds:mlb:*",
        "odds:wnba:*",
        "odds:nfl:*",
        "odds:ncaaf:*",
    ):
        for key, raw in scan_and_get(pattern):
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue

            sport         = key.split(":", 2)[1]
            pid           = obj.get("player_id")
            desc          = obj.get("description")
            team          = obj.get("team")
            market        = obj.get("market")
            market_type   = obj.get("market_type")
            home_team     = obj.get("home_team")
            away_team     = obj.get("away_team")
            event_id      = obj.get("event_id")
            commence_time = obj.get("commence_time")
            metrics       = obj.get("metrics", {})

            for line, sides in metrics.items():
                if not isinstance(sides, dict):
                    continue
                for side, m in sides.items():
                    if not isinstance(m, dict):
                        continue
                    ev = m.get("ev_pct")
                    if ev is None or ev < EV_THRESHOLD:
                        continue

                    prev = old_by_pointer.get(key)
                    found_at = (
                        prev["found_at"]
                        if prev and "found_at" in prev
                        else now_iso
                    )

                    # For game markets (spreads, moneyline), map side key to team name
                    side_out = side
                    if side in ("home", "away"):
                        side_out = home_team if side == "home" else away_team

                    # Resolve best book details (sid/link) from underlying lines if available
                    best_book = m.get("best_book")
                    sid_val = None
                    link_val = None
                    try:
                        books = (obj.get("lines", {}) or {}).get(line, {}).get("sportsbooks", {})
                        book_entry = books.get(best_book) or {}
                        side_entry = book_entry.get(side) or {}
                        sid_val = side_entry.get("sid")
                        link_val = side_entry.get("link")
                    except Exception:
                        pass

                    high_ev.append({
                        "sport": sport,
                        "player_id": pid,
                        "description": desc,
                        "team": team,
                        "market": market,
                        "market_type": market_type,
                        "home_team": home_team,
                        "away_team": away_team,
                        "line": line,
                        "side": side_out,
                        "ev_pct": ev,
                        "fair_odds": m.get("fair_odds"),
                        "best_book": best_book,
                        "best_price": m.get("best_price"),
                        "sid": sid_val,
                        "link": link_val,
                        "event_id": event_id,
                        "commence_time": commence_time,
                        "pointer": key,
                        "found_at": found_at,
                        "last_seen": now_iso,
                    })

    # Sort by highest EV%
    high_ev.sort(key=lambda r: r["ev_pct"], reverse=True)

    # 1) Backward-compatible trimmed list at the legacy key
    legacy_payload = high_ev[:MAX_LEGACY_ITEMS]
    redis_client.set(OUTPUT_KEY, json.dumps(legacy_payload, separators=(",", ":")), ex=TTL_SECONDS)

    # 2) Full payload, paginated per sport into pages of CHUNK_ITEMS
    by_sport = {}
    for row in high_ev:
        sport = (row.get("sport") or "UNKNOWN")
        by_sport.setdefault(sport, []).append(row)

    index = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "ttl": TTL_SECONDS,
        "pages": []  # list of { key, sport, count }
    }

    total_pages = 0
    pipe = redis_client.pipeline()
    for sport, items in by_sport.items():
        page_num = 0
        for i in range(0, len(items), CHUNK_ITEMS):
            chunk = items[i:i+CHUNK_ITEMS]
            page_key = f"{V2_BASE_KEY}:{sport}:{page_num}"
            pipe.set(page_key, json.dumps(chunk, separators=(",", ":")), ex=TTL_SECONDS)
            index["pages"].append({
                "key": page_key,
                "sport": sport,
                "count": len(chunk),
            })
            page_num += 1
            total_pages += 1
    # write pages
    pipe.execute()

    # 3) Write index last (small)
    index_key = f"{V2_BASE_KEY}:index"
    redis_client.set(index_key, json.dumps(index, separators=(",", ":")), ex=TTL_SECONDS)

    print(
        f"Wrote {len(legacy_payload)} (legacy) to {OUTPUT_KEY} and {total_pages} pages indexed at {index_key}"
    )

# ------------------ Entry point ------------------

if __name__ == "__main__":
    build_high_ev_list()