#!/usr/bin/env python3
"""
NBA Injury Report Ingestor

Scrapes the official NBA injury report PDF and updates player injury status.
PDF URL pattern: https://ak-static.cms.nba.com/referee/injury/Injury-Report_YYYY-MM-DD_HHAM.pdf

Usage:
    python ingest_injury_report.py              # Use latest available report
    python ingest_injury_report.py --dry-run   # Preview without writing
    python ingest_injury_report.py --hour 08   # Specific hour (08, 09, etc.)
"""

import os
import sys
import argparse
import tempfile
import re
from typing import Dict, List, Any, Optional, Tuple
from datetime import datetime, timezone, timedelta
from io import BytesIO

import requests
import pdfplumber
from loguru import logger
from supabase import create_client, Client
from dotenv import load_dotenv
from rapidfuzz import fuzz, process

# Load environment
load_dotenv("/opt/oddsmash/.env", override=False)

# Base URL pattern - format: Injury-Report_2025-11-29_11PM.pdf
# NBA publishes every hour with AM/PM (no leading zero, no minutes)
PDF_BASE_URL = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_{date}_{time}.pdf"

# Status mapping from PDF to our database
STATUS_MAP = {
    "out": "Out",
    "questionable": "Questionable", 
    "doubtful": "Doubtful",
    "probable": "Probable",
    "available": "Available",
}

TEAM_FULL_NAMES = [
    "Boston Celtics", "Brooklyn Nets", "New York Knicks", "Philadelphia 76ers", "Toronto Raptors",
    "Chicago Bulls", "Cleveland Cavaliers", "Detroit Pistons", "Indiana Pacers", "Milwaukee Bucks",
    "Atlanta Hawks", "Charlotte Hornets", "Miami Heat", "Orlando Magic", "Washington Wizards",
    "Denver Nuggets", "Minnesota Timberwolves", "Oklahoma City Thunder", "Portland Trail Blazers", "Utah Jazz",
    "Golden State Warriors", "Los Angeles Clippers", "Los Angeles Lakers", "Phoenix Suns", "Sacramento Kings",
    "Dallas Mavericks", "Houston Rockets", "Memphis Grizzlies", "New Orleans Pelicans", "San Antonio Spurs"
]

TEAM_LOOKUP = {re.sub(r"\s+", "", name): name for name in TEAM_FULL_NAMES}

# Name aliases for players with different names on injury reports
# Format: "PDF Name" -> "Database Name"
NAME_ALIASES = {
    # Truncated hyphenated names
    "Trayce Davis": "Trayce Jackson-Davis",
    "Shai Alexander": "Shai Gilgeous-Alexander",
    
    # Nicknames / shortened names
    "Nic Claxton": "Nicolas Claxton",
    "Mo Bamba": "Mohamed Bamba",
    "PJ Washington": "P.J. Washington",
    "Herb Jones": "Herbert Jones",
    
    # Missing Jr./Sr. suffix
    "Kenyon Martin": "Kenyon Martin Jr.",
    "Gary Trent": "Gary Trent Jr.",
    "Jabari Smith": "Jabari Smith Jr.",
    "Tim Hardaway": "Tim Hardaway Jr.",
    "Wendell Carter": "Wendell Carter Jr.",
    "Larry Nance": "Larry Nance Jr.",
    "Kelly Oubre": "Kelly Oubre Jr.",
    "Ron Harper": "Ron Harper Jr.",
    "Marcus Morris": "Marcus Morris Sr.",
    "Otto Porter": "Otto Porter Jr.",
    "Jaren Jackson": "Jaren Jackson Jr.",
    "Michael Porter": "Michael Porter Jr.",
    "Kevin Porter": "Kevin Porter Jr.",
    "Craig Porter": "Craig Porter Jr.",
    "Scottie Pippen": "Scotty Pippen Jr.",
    "Scotty Pippen": "Scotty Pippen Jr.",
    "Jaime Jaquez": "Jaime Jaquez Jr.",
    "Dennis Schroder": "Dennis Schröder",
    
    # ASCII versions of special characters
    "Nikola Djurisic": "Nikola Đurišić",
    "Nikola Durisic": "Nikola Đurišić",
    "Luka Doncic": "Luka Dončić",
    "Nikola Jokic": "Nikola Jokić",
    "Bojan Bogdanovic": "Bojan Bogdanović",
    "Bogdan Bogdanovic": "Bogdan Bogdanović",
    "Jusuf Nurkic": "Jusuf Nurkić",
    "Dario Saric": "Dario Šarić",
    "Goran Dragic": "Goran Dragić",
    "Vlatko Cancar": "Vlatko Čančar",
    "Vasilije Micic": "Vasilije Micić",
    "Aleksej Pokusevski": "Aleksej Pokusevski",
    "Sandro Mamukelashvili": "Sandro Mamukelashvili",
    "Karlo Matkovic": "Karlo Matković",
    "Kasparas Jakucionis": "Kasparas Jakučionis",
}


def normalize_name_for_matching(name: str) -> str:
    """
    Normalize a name for fuzzy matching.
    Removes accents, periods, and standardizes spacing.
    """
    import unicodedata
    
    if not name:
        return ""
    
    # Remove accents/diacritics (Đurišić -> Durisic)
    normalized = unicodedata.normalize('NFKD', name)
    normalized = ''.join(c for c in normalized if not unicodedata.combining(c))
    
    # Lowercase
    normalized = normalized.lower().strip()
    
    # Remove periods (P.J. -> PJ)
    normalized = normalized.replace(".", "")
    
    # Remove apostrophes (O'Neal -> ONeal)
    normalized = normalized.replace("'", "")
    
    # Standardize hyphens (Jackson-Davis -> Jackson Davis)
    normalized = normalized.replace("-", " ")
    
    # Normalize whitespace
    normalized = " ".join(normalized.split())
    
    return normalized


def get_supabase_client() -> Client:
    """Initialize Supabase client."""
    url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_KEY") or os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
    
    if not url or not key:
        raise RuntimeError("Supabase credentials missing")
    
    logger.info(f"Supabase client initialized: {url[:50]}...")
    return create_client(url, key)


def generate_pdf_url(target_date: datetime, hour_24: int) -> str:
    """
    Generate the PDF URL for the injury report.
    
    Args:
        target_date: The date of the report
        hour_24: Hour in 24-hour format (0-23)
    
    Format: Injury-Report_2025-11-29_11PM.pdf (no leading zero, no minutes)
    """
    date_str = target_date.strftime("%Y-%m-%d")
    
    # Convert to 12-hour format with AM/PM
    if hour_24 == 0:
        hour_12 = 12
        am_pm = "AM"
    elif hour_24 < 12:
        hour_12 = hour_24
        am_pm = "AM"
    elif hour_24 == 12:
        hour_12 = 12
        am_pm = "PM"
    else:
        hour_12 = hour_24 - 12
        am_pm = "PM"
    
    # Format: 01PM, 12AM, 05PM (NB: NBA sometimes prefixes a zero)
    hour_str = f"{hour_12:02d}" if hour_12 != 12 else "12"
    time_str = f"{hour_str}{am_pm}"
    
    url = PDF_BASE_URL.format(date=date_str, time=time_str)
    return url


def download_pdf(url: str) -> Optional[bytes]:
    """Download PDF from URL."""
    logger.info(f"Downloading: {url}")
    
    try:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "application/pdf",
        }
        response = requests.get(url, headers=headers, timeout=30)
        
        if response.status_code == 200:
            logger.info(f"✅ Downloaded {len(response.content)} bytes")
            return response.content
        elif response.status_code == 404:
            logger.warning(f"⚠️ PDF not found (404): {url}")
            return None
        else:
            logger.error(f"❌ Failed to download: HTTP {response.status_code}")
            return None
            
    except Exception as e:
        logger.error(f"❌ Download error: {e}")
        return None


def find_latest_pdf() -> Tuple[Optional[bytes], str]:
    """
    Try to find the latest available PDF by checking recent hours.
    NBA publishes every hour with format: Injury-Report_2025-11-29_11PM.pdf
    Returns (pdf_content, url) or (None, "") if not found.
    """
    from zoneinfo import ZoneInfo
    et = ZoneInfo("America/New_York")
    now = datetime.now(et)
    
    logger.info(f"Current Eastern Time: {now.strftime('%Y-%m-%d %I:%M %p')}")
    
    # Try each hour going back up to 24 hours
    for hours_back in range(25):  # 0 to 24 hours back
        check_time = now - timedelta(hours=hours_back)
        check_date = check_time.date()
        check_hour = check_time.hour
        
        # Create a datetime for this hour
        check_datetime = datetime.combine(check_date, datetime.min.time())
        url = generate_pdf_url(check_datetime, check_hour)
        
        content = download_pdf(url)
        if content:
            return content, url
    
    return None, ""


def _parse_using_tables(pdf_content: bytes, inspect_lower: Optional[str]) -> List[Dict[str, Any]]:
    injuries: List[Dict[str, Any]] = []
    def clean_name(name_raw: str) -> str:
        if not name_raw:
            return ""
        name_raw = name_raw.replace("\n", " ").strip()
        if "," in name_raw:
            parts = [p.strip() for p in name_raw.split(",", 1)]
            first = parts[1] if len(parts) > 1 else ""
            last = parts[0]
            name = f"{first} {last}".strip()
        else:
            name = name_raw.strip()
        name = re.sub(r'([a-z])(II|III|IV|Jr|Sr)\.?(\s|$)', r'\1 \2\3', name)
        name = re.sub(r'([a-z])(Jr\.|Sr\.)(\s|$)', r'\1 \2\3', name)
        alias = NAME_ALIASES.get(name)
        return alias or name

    def clean_status(status_raw: str) -> str:
        if not status_raw:
            return ""
        status_raw = status_raw.strip()
        return STATUS_MAP.get(status_raw.lower(), status_raw.title())

    def clean_reason(reason_raw: str) -> str:
        if not reason_raw:
            return "-"
        reason_raw = reason_raw.replace("\n", " ")
        reason_raw = reason_raw.replace(" - ", " — ").replace("-", " - ").replace(";", "; ")
        reason_raw = re.sub(r"\s+", " ", reason_raw).strip()
        return reason_raw

    try:
        with pdfplumber.open(BytesIO(pdf_content)) as pdf:
            current_game_date = ""
            current_game_time = ""
            current_matchup = ""
            current_team = ""

            for page in pdf.pages:
                tables = page.extract_tables({
                    "vertical_strategy": "lines",
                    "horizontal_strategy": "text",
                    "snap_tolerance": 1,
                    "join_tolerance": 1,
                    "intersection_tolerance": 0.5,
                    "min_words_vertical": 1,
                    "min_words_horizontal": 1,
                })

                for table in tables:
                    for row in table:
                        if not row:
                            continue

                        cells = [
                            cell.strip() if isinstance(cell, str) else cell
                            for cell in row
                        ]
                        cells += [None] * (7 - len(cells))
                        game_date, game_time, matchup, team, player_name_raw, status_raw, reason_raw = cells[:7]

                        row_text = " ".join([c for c in cells if isinstance(c, str)]).upper()
                        if "NOT YET SUBMITTED" in row_text:
                            continue

                        if game_date:
                            current_game_date = game_date
                        if game_time:
                            current_game_time = game_time
                        if matchup:
                            current_matchup = matchup
                        if team:
                            current_team = team

                        if not player_name_raw or player_name_raw.strip() == "":
                            continue

                        player_name = clean_name(player_name_raw)
                        if not player_name:
                            continue

                        status = clean_status(status_raw or "")
                        reason = clean_reason(reason_raw or "-")

                        normalized_team = current_team
                        compact_team = re.sub(r"\s+", "", normalized_team)
                        normalized_team = TEAM_LOOKUP.get(compact_team, normalized_team)

                        entry = {
                            "player_name": player_name,
                            "team": normalized_team,
                            "status": status,
                            "reason": reason,
                            "game_date": current_game_date,
                            "game_time": current_game_time,
                            "matchup": current_matchup,
                        }
                        injuries.append(entry)

                        if inspect_lower and inspect_lower in player_name.lower():
                            logger.warning(
                                "[inspect] Parsed %s (%s): %s - %s",
                                player_name,
                                normalized_team,
                                status,
                                reason,
                            )

        logger.info(f"✅ Parsed {len(injuries)} injury entries")
        return injuries

    except Exception as e:
        logger.error(f"❌ Failed to parse PDF: {e}")
        return []


def _parse_using_text(pdf_content: bytes, inspect_lower: Optional[str]) -> List[Dict[str, Any]]:
    injuries: List[Dict[str, Any]] = []
    try:
        with pdfplumber.open(BytesIO(pdf_content)) as pdf:
            all_text = ""
            for page in pdf.pages:
                text = page.extract_text()
                if text:
                    all_text += text + "\n"

            statuses = ["Questionable", "Out", "Probable", "Doubtful", "Available"]
            status_pattern = "|".join(statuses)
            player_pattern = re.compile(
                rf'([A-Z][a-zA-Z]+(?:Jr\.|Sr\.|II|III|IV)?\.?,\s*[A-Z][a-z]+(?:\s+[A-Z]\.)?)\s+({status_pattern})\s+(.+)',
                re.IGNORECASE,
            )

            current_team = ""
            current_entry: Optional[Dict[str, Any]] = None

            def finalize_entry(entry: Dict[str, Any]) -> None:
                reason = " ".join(entry.pop("reason_parts")).strip()
                reason = re.sub(r"\s+", " ", reason)
                entry["reason"] = reason
                injuries.append(entry)
                if inspect_lower and inspect_lower in entry["player_name"].lower():
                    logger.warning(f"[inspect] Finalized {entry['player_name']}: {entry['status']} - {reason}")

            lines = all_text.split("\n")
            for raw_line in lines:
                line = raw_line.strip()
                if not line or "NOT YET SUBMITTED" in line or "Page" in line:
                    continue
                if "GameDate" in line or "Injury Report:" in line:
                    continue

                compact = re.sub(r"\s+", "", line)
                for key, full_name in TEAM_LOOKUP.items():
                    if key in compact:
                        current_team = full_name
                        break

                match = player_pattern.search(line)
                if match:
                    if current_entry:
                        finalize_entry(current_entry)

                    name_raw = match.group(1)
                    status = match.group(2).title()
                    reason_fragment = match.group(3)

                    if "," in name_raw:
                        parts = name_raw.split(",")
                        first = parts[1].strip() if len(parts) > 1 else ""
                        last = parts[0].strip()
                        player_name = f"{first} {last}"
                    else:
                        player_name = name_raw

                    player_name = re.sub(r'([a-z])(II|III|IV|Jr|Sr)\.?(\s|$)', r'\1 \2\3', player_name)
                    player_name = re.sub(r'([a-z])(Jr\.|Sr\.)(\s|$)', r'\1 \2\3', player_name)

                    reason_fragment = reason_fragment.replace("-", " - ").replace(";", "; ")
                    reason_fragment = re.sub(r"\s+", " ", reason_fragment).strip()

                    status_clean = STATUS_MAP.get(status.lower(), status.title())
                    current_entry = {
                        "player_name": player_name.strip(),
                        "team": current_team,
                        "status": status_clean,
                        "reason_parts": [reason_fragment],
                    }
                    if inspect_lower and inspect_lower in player_name.lower():
                        logger.warning(f"[inspect] Parsed {player_name.strip()}: {status_clean} - {reason_fragment}")
                else:
                    if current_entry:
                        current_entry["reason_parts"].append(line)

            if current_entry:
                finalize_entry(current_entry)

        return injuries

    except Exception as e:
        logger.error(f"❌ Failed to parse PDF via text fallback: {e}")
        return []


def parse_injury_pdf(pdf_content: bytes, inspect_player: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Parse the injury report PDF, preferring table extraction with a text-based fallback.
    """
    inspect_lower = inspect_player.lower() if inspect_player else None

    table_entries = _parse_using_tables(pdf_content, inspect_lower)
    if len(table_entries) >= 10:
        logger.info(f"✅ Parsed {len(table_entries)} injury entries via tables")
        return table_entries

    logger.warning(f"Table parser produced {len(table_entries)} entries; falling back to text parser")
    text_entries = _parse_using_text(pdf_content, inspect_lower)
    logger.info(f"✅ Parsed {len(text_entries)} injury entries via text fallback")
    return text_entries


def fetch_all_players(client: Client) -> List[Dict]:
    """Fetch all players from database."""
    logger.info("Fetching players from database...")
    
    all_players = []
    batch_size = 1000
    offset = 0
    
    while True:
        response = client.table("nba_players_hr") \
            .select("nba_player_id, name, team_id, injury_status, injury_notes") \
            .range(offset, offset + batch_size - 1) \
            .execute()
        
        if not response.data:
            break
        
        all_players.extend(response.data)
        
        if len(response.data) < batch_size:
            break
        
        offset += batch_size
    
    logger.info(f"✅ Loaded {len(all_players)} players")
    return all_players


def match_injuries_to_players(
    injuries: List[Dict],
    players: List[Dict],
    threshold: int = 80,  # Lowered from 85 to catch more edge cases
    inspect_player: Optional[str] = None,
) -> List[Dict]:
    """
    Match injury report names to database players using multiple strategies:
    1. Exact match
    2. Name alias lookup
    3. Normalized name match (removes accents, standardizes format)
    4. Fuzzy match with token_sort_ratio
    5. Fuzzy match with partial_ratio (for truncated names)
    
    Returns list of updates to apply.
    """
    logger.info("Matching injuries to players...")
    
    # Build multiple lookup dictionaries
    player_names = {p["name"]: p for p in players if p.get("name")}
    name_list = list(player_names.keys())
    
    # Build normalized name lookup
    normalized_lookup = {}
    for name, player in player_names.items():
        normalized = normalize_name_for_matching(name)
        if normalized not in normalized_lookup:
            normalized_lookup[normalized] = player
    
    updates = []
    unmatched = []
    inspect_lower = inspect_player.lower() if inspect_player else None
    
    for injury in injuries:
        injury_name = injury["player_name"]
        matched = False
        injury_lower = injury_name.lower()
        inspect_hit = bool(inspect_lower and inspect_lower in injury_lower)
        
        # Strategy 1: Exact match
        if injury_name in player_names:
            player = player_names[injury_name]
            updates.append({
                "nba_player_id": player["nba_player_id"],
                "name": player["name"],
                "injury_status": injury["status"],
                "injury_notes": injury["reason"],
            })
            matched = True
            if inspect_hit:
                logger.warning(f"[inspect] Exact match → {player['name']}: {injury['status']} - {injury['reason']}")
            continue
        
        # Strategy 2: Name alias lookup
        if injury_name in NAME_ALIASES:
            alias_name = NAME_ALIASES[injury_name]
            if alias_name in player_names:
                player = player_names[alias_name]
                logger.debug(f"  Alias matched: '{injury_name}' → '{alias_name}'")
                updates.append({
                    "nba_player_id": player["nba_player_id"],
                    "name": player["name"],
                    "matched_from": injury_name,
                    "injury_status": injury["status"],
                    "injury_notes": injury["reason"],
                })
                matched = True
                if inspect_hit:
                    logger.warning(f"[inspect] Alias match {injury_name} → {alias_name}")
                continue
        
        # Strategy 3: Normalized name match (handles accents like Đurišić -> Durisic)
        normalized_injury = normalize_name_for_matching(injury_name)
        if normalized_injury in normalized_lookup:
            player = normalized_lookup[normalized_injury]
            logger.debug(f"  Normalized matched: '{injury_name}' → '{player['name']}'")
            updates.append({
                "nba_player_id": player["nba_player_id"],
                "name": player["name"],
                "matched_from": injury_name,
                "injury_status": injury["status"],
                "injury_notes": injury["reason"],
            })
            matched = True
            if inspect_hit:
                logger.warning(f"[inspect] Normalized match {injury_name} → {player['name']}")
            continue
        
        # Strategy 4: Fuzzy match with token_sort_ratio
        match = process.extractOne(
            injury_name,
            name_list,
            scorer=fuzz.token_sort_ratio
        )
        
        if match and match[1] >= threshold:
            matched_name = match[0]
            player = player_names[matched_name]
            
            logger.debug(f"  Fuzzy matched: '{injury_name}' → '{matched_name}' (score: {match[1]})")
            
            updates.append({
                "nba_player_id": player["nba_player_id"],
                "name": player["name"],
                "matched_from": injury_name,
                "injury_status": injury["status"],
                "injury_notes": injury["reason"],
            })
            matched = True
            if inspect_hit:
                logger.warning(f"[inspect] Fuzzy match {injury_name} → {matched_name} (score {match[1]})")
            continue
        
        # Strategy 5: Fuzzy match with partial_ratio (for truncated names like "Trayce Davis")
        match = process.extractOne(
            normalized_injury,
            list(normalized_lookup.keys()),
            scorer=fuzz.partial_ratio
        )
        
        if match and match[1] >= 90:  # Higher threshold for partial matches
            player = normalized_lookup[match[0]]
            logger.debug(f"  Partial matched: '{injury_name}' → '{player['name']}' (score: {match[1]})")
            
            updates.append({
                "nba_player_id": player["nba_player_id"],
                "name": player["name"],
                "matched_from": injury_name,
                "injury_status": injury["status"],
                "injury_notes": injury["reason"],
            })
            matched = True
            if inspect_hit:
                logger.warning(f"[inspect] Partial match {injury_name} → {player['name']} (score {match[1]})")
            continue
        
        if not matched:
            unmatched.append(injury)
    
    logger.info(f"✅ Matched {len(updates)} players")
    
    if unmatched:
        logger.warning(f"⚠️ {len(unmatched)} players could not be matched:")
        for u in unmatched[:10]:
            logger.warning(f"   - {u['player_name']} ({u['team']})")
        if len(unmatched) > 10:
            logger.warning(f"   ... and {len(unmatched) - 10} more")
    
    return updates


def apply_injury_updates(
    client: Client,
    updates: List[Dict],
    dry_run: bool = False
) -> int:
    """Apply injury updates to database."""
    if not updates:
        return 0
    
    if dry_run:
        logger.info(f"[DRY RUN] Would update {len(updates)} players")
        for u in updates[:10]:
            logger.info(f"   - {u['name']}: {u['injury_status']} - {u['injury_notes']}")
        return len(updates)
    
    logger.info(f"Updating {len(updates)} players...")
    
    success = 0
    for update in updates:
        try:
            # Lowercase the status to match enum values
            status = update["injury_status"].lower() if update["injury_status"] else None
            
            client.table("nba_players_hr") \
                .update({
                    "injury_status": status,
                    "injury_notes": update["injury_notes"],
                    "injury_updated_at": datetime.now(timezone.utc).isoformat(),
                }) \
                .eq("nba_player_id", update["nba_player_id"]) \
                .execute()
            success += 1
        except Exception as e:
            logger.error(f"Failed to update {update['name']}: {e}")
    
    logger.info(f"✅ Updated {success} players")
    return success


def clear_old_injuries(
    client: Client,
    updated_player_ids: List[int],
    dry_run: bool = False
) -> int:
    """
    Clear injury status for players NOT in the current report.
    This handles players who have recovered.
    """
    if dry_run:
        logger.info("[DRY RUN] Would clear old injury statuses")
        return 0
    
    logger.info("Clearing old injury statuses for recovered players...")
    
    try:
        # Get players with injury status who are not in today's report
        response = client.table("nba_players_hr") \
            .update({
                "injury_status": None,
                "injury_notes": None,
            }) \
            .not_.is_("injury_status", "null") \
            .not_.in_("nba_player_id", updated_player_ids) \
            .execute()
        
        # Count how many were cleared (Supabase doesn't return count easily)
        logger.info("✅ Cleared injury status for recovered players")
        return 0
        
    except Exception as e:
        logger.error(f"Failed to clear old injuries: {e}")
        return 0


def main():
    parser = argparse.ArgumentParser(description="Ingest NBA injury report from PDF")
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing")
    parser.add_argument("--hour", type=int, help="Specific hour to fetch (e.g., 08)")
    parser.add_argument("--clear-old", action="store_true", help="Clear injury status for recovered players")
    parser.add_argument(
        "--log-level",
        default="INFO",
        help="Logging level (DEBUG, INFO, WARNING, ERROR)",
    )
    parser.add_argument(
        "--inspect-player",
        help="Case-insensitive name fragment to inspect a specific player flow",
    )
    args = parser.parse_args()

    logger.remove()
    logger.add(sys.stderr, level=args.log_level.upper())
    
    logger.info("=" * 70)
    logger.info("NBA Injury Report Ingestor")
    logger.info("=" * 70)
    logger.info(f"Mode: {'DRY RUN' if args.dry_run else 'LIVE UPDATE'}")
    logger.info(f"Time: {datetime.now(timezone.utc).isoformat()}")
    logger.info("=" * 70)
    
    # Initialize
    client = get_supabase_client()
    
    # Find and download PDF
    if args.hour is not None:
        from zoneinfo import ZoneInfo
        et = ZoneInfo("America/New_York")
        now = datetime.now(et)
        url = generate_pdf_url(now, args.hour)
        pdf_content = download_pdf(url)
    else:
        pdf_content, url = find_latest_pdf()
    
    if not pdf_content:
        logger.error("❌ Could not find any injury report PDF")
        sys.exit(1)
    
    logger.info(f"Using report: {url}")
    
    # Parse PDF
    injuries = parse_injury_pdf(pdf_content, inspect_player=args.inspect_player)
    
    if not injuries:
        logger.warning("No injuries found in PDF")
        return
    
    # Show sample
    logger.info("\n📋 Sample injuries parsed:")
    for inj in injuries[:5]:
        logger.info(f"   - {inj['player_name']} ({inj['team']}): {inj['status']} - {inj['reason'][:50]}")
    
    # Fetch players and match
    players = fetch_all_players(client)
    inspect_key = args.inspect_player.lower() if args.inspect_player else None
    updates = match_injuries_to_players(injuries, players, inspect_player=inspect_key)
    
    # Apply updates
    success = apply_injury_updates(client, updates, args.dry_run)
    
    # Optionally clear old injuries
    if args.clear_old and updates:
        updated_ids = [u["nba_player_id"] for u in updates]
        clear_old_injuries(client, updated_ids, args.dry_run)
    
    # Summary
    logger.info("\n" + "=" * 70)
    logger.info("SUMMARY")
    logger.info("=" * 70)
    logger.info(f"Injuries in report: {len(injuries)}")
    logger.info(f"Players matched: {len(updates)}")
    logger.info(f"Players updated: {success}")
    logger.info("=" * 70)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.warning("\n⚠️ Interrupted by user")
        sys.exit(1)
    except Exception as exc:
        logger.exception(f"❌ Failed: {exc}")
        sys.exit(1)

