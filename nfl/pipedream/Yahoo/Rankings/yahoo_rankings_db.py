import os
import re
from supabase import create_client
from datetime import datetime
from difflib import SequenceMatcher

# Environment
SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)


def fuzzy_match_player(scraped_name, scraped_position, scraped_team, nfl_players, threshold=0.6):
    """Stricter, name-first fuzzy matching to prevent false positives.
    - Require same last name unless full-name similarity is extremely high.
    - Enforce a higher base name similarity before small position/team bonuses.
    - Keep bonuses small so they cannot override weak name matches.
    """

    def normalize_name(n: str) -> str:
        n = (n or '').strip().lower()
        n = re.sub(r"[\'\.,-]", " ", n)
        n = re.sub(r"\s+", " ", n).strip()
        return n

    def last_name(n: str) -> str:
        n = normalize_name(n)
        if not n:
            return ''
        parts = n.split()
        return parts[-1] if parts else ''

    # Thresholds aligned with ESPN/Sleeper loaders
    BASE_NAME_THRESHOLD = 0.78
    STRONG_NAME_THRESHOLD = 0.92
    FINAL_ACCEPT_THRESHOLD = 0.80
    effective_accept_threshold = max(threshold, FINAL_ACCEPT_THRESHOLD)

    name_clean = normalize_name(scraped_name)
    pos_clean = (scraped_position or "").strip().upper()
    team_clean = (scraped_team or "").strip().upper()
    scraped_last = last_name(scraped_name)

    best_match = None
    best_score = 0.0

    for player in nfl_players:
        db_name_raw = player.get("full_name", "")
        db_name = normalize_name(db_name_raw)
        db_pos = player.get("position_abbreviation", "").strip().upper()
        db_team = player.get("team_abbreviation", "").strip().upper()

        if not db_name:
            continue

        db_last = last_name(db_name_raw)
        names_last_equal = scraped_last and db_last and (scraped_last == db_last)

        name_score = SequenceMatcher(None, name_clean, db_name).ratio()

        # Guard: last names must match unless overall similarity is extremely high
        if not names_last_equal and name_score < STRONG_NAME_THRESHOLD:
            continue

        # Require minimum base similarity regardless
        if name_score < BASE_NAME_THRESHOLD:
            continue

        # Small bonuses
        position_bonus = 0.0
        if pos_clean and db_pos:
            if pos_clean == db_pos:
                position_bonus = 0.05
            elif pos_clean in ["RB", "FB"] and db_pos in ["RB", "FB"]:
                position_bonus = 0.03

        team_bonus = 0.0
        if team_clean and db_team and team_clean == db_team:
            team_bonus = 0.05

        final_score = name_score + position_bonus + team_bonus

        if final_score > best_score:
            best_score = final_score
            best_match = player

    if best_match and best_score >= effective_accept_threshold:
        return best_match, best_score
    return None, 0.0


def fetch_nfl_players():
    """Load all nfl_players to support matching (with pagination)."""
    try:
        all_players = []
        page_size = 1000
        offset = 0
        while True:
            resp = (
                supabase
                .table("nfl_players")
                .select("player_id, full_name, position_abbreviation, team_abbreviation")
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
    except Exception as e:
        print(f"❌ Error fetching nfl_players: {e}")
        return []


def insert_fantasy_values(records, batch_size=50):
    """Insert rows into fantasy_values in batches."""
    try:
        total = 0
        for i in range(0, len(records), batch_size):
            batch = records[i:i+batch_size]
            print(f"📦 Inserting batch {(i // batch_size) + 1} ({len(batch)} rows)...")
            resp = supabase.table("fantasy_values").insert(batch).execute()
            total += len(resp.data or batch)
        print(f"✅ Inserted {total} rows into fantasy_values")
        return {"success": True, "inserted": total}
    except Exception as e:
        print(f"❌ Insert error: {e}")
        return {"success": False, "error": str(e)}


def handler(pd):
    try:
        # 1) Find the Yahoo scraper step
        available = list(pd.steps.keys()) if hasattr(pd.steps, "keys") else [a for a in dir(pd.steps) if not a.startswith("_")]
        step_name = None
        step = None
        preferred = ["Yahoo_Rankings"]
        for name in preferred:
            if name in available:
                step_name = name
                step = pd.steps[name]
                break
        if not step:
            for name in available:
                if "yahoo" in name.lower():
                    step_name = name
                    step = pd.steps[name]
                    break
        if not step:
            return {"success": False, "error": "Yahoo scraper step not found", "available_steps": available}

        payload = step.get("$return_value", step)
        if not payload.get("success"):
            return {"success": False, "error": "Yahoo scraper returned failure", "payload": payload}

        raw = payload.get("data", [])
        # Debug: show sample of incoming shape (first 2 rows)
        try:
            print("🔎 Sample raw row:", raw[0])
            if len(raw) > 1:
                print("🔎 Sample raw row 2:", raw[1])
        except Exception:
            pass
        scoring = payload.get("scoring") or payload.get("summary", {}).get("scoring_format")
        print(f"✅ Loaded {len(raw)} Yahoo rows from step '{step_name}'")

        # 2) Load players for matching
        nfl_players = fetch_nfl_players()
        if not nfl_players:
            return {"success": False, "error": "Could not fetch nfl_players"}

        # 3) Match and build fantasy_values rows
        matched_rows = []
        unmatched = []
        skipped_special = 0
        for i, row in enumerate(raw):
            if i % 50 == 0:
                print(f"   Processing {i+1}/{len(raw)}...")

            # Accept multiple key variants from the scraper
            full_name = (row.get("full_name") or row.get("name") or "").strip()
            if not full_name:
                # Track as unmatched due to missing name
                unmatched.append({"reason": "missing_name", "row_index": i, "raw": row})
                continue
            position = (row.get("Position") or row.get("position") or "").strip().upper()
            team = (row.get("Team") or row.get("team") or "").strip().upper()

            # Skip K and DEF/DST per requirements
            if position in {"K", "DEF", "DST", "D/ST"}:
                skipped_special += 1
                continue
            match, score = fuzzy_match_player(full_name, position, team, nfl_players)
            if not match:
                unmatched.append({"full_name": full_name, "Position": position, "Team": team, "overall_rank": row.get("overall_rank")})
                continue

            # Normalize numeric ranks
            overall_rank = row.get("overall_rank") or row.get("rank")
            try:
                if isinstance(overall_rank, str):
                    overall_rank = int(re.search(r"\d+", overall_rank).group())
            except Exception:
                overall_rank = None

            position_rank = row.get("position_rank") or row.get("positionRank") or row.get("pos_rank")
            try:
                if isinstance(position_rank, str):
                    m = re.search(r"\d+", position_rank)
                    position_rank = int(m.group()) if m else None
            except Exception:
                position_rank = None

            rec = {
                "player_id": match["player_id"],
                "platform_id": row.get("platform_id", 2),
                "overall_rank": overall_rank,
                "position_rank": position_rank,
                "season": 2025,
                "source_url": "yahoo",
                "note": "yahoo",
            }

            matched_rows.append(rec)

        print(f"📊 Yahoo matched rows: {len(matched_rows)}; unmatched: {len(unmatched)}; skipped (K/DEF): {skipped_special}")

        # 4) Insert into fantasy_values
        result = insert_fantasy_values(matched_rows) if matched_rows else {"success": True, "inserted": 0}

        return {
            "success": True,
            "platform": "Yahoo",
            "total_scraped": len(raw),
            "total_matched": len(matched_rows),
            "total_unmatched": len(unmatched),
            "database_insertion": result,
            "sample_matched": matched_rows[:5],
            "unmatched": unmatched[:10],
            "processed_at": datetime.utcnow().isoformat(),
        }

    except Exception as e:
        return {"success": False, "error": str(e), "error_type": type(e).__name__}


