#!/usr/bin/env python3
"""
NBA Injury Report Parser (Local Version)

Downloads and parses the official NBA injury report PDF, saves to CSV.
Run this locally to verify PDF parsing before deploying to VPS.

Usage:
    python ingest_injury_report_local.py
    python ingest_injury_report_local.py --hour 08
    python ingest_injury_report_local.py --output injuries.csv
"""

import argparse
import csv
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime, timedelta
from io import BytesIO

import requests

try:
    import pdfplumber
except ImportError:
    print("❌ pdfplumber not installed. Run: pip install pdfplumber")
    exit(1)

# Base URL pattern
PDF_BASE_URL = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_{date}_{hour}AM.pdf"

# Status mapping
STATUS_MAP = {
    "out": "Out",
    "questionable": "Questionable", 
    "doubtful": "Doubtful",
    "probable": "Probable",
    "available": "Available",
}

# NBA team names for detection
NBA_TEAMS = [
    "Celtics", "Nets", "Knicks", "76ers", "Raptors",
    "Bulls", "Cavaliers", "Pistons", "Pacers", "Bucks",
    "Hawks", "Hornets", "Heat", "Magic", "Wizards",
    "Nuggets", "Timberwolves", "Thunder", "Trail Blazers", "Jazz",
    "Warriors", "Clippers", "Lakers", "Suns", "Kings",
    "Mavericks", "Rockets", "Grizzlies", "Pelicans", "Spurs"
]


def generate_pdf_url(target_date: datetime = None, hour: int = None) -> str:
    """Generate the PDF URL for the injury report."""
    try:
        from zoneinfo import ZoneInfo
        et = ZoneInfo("America/New_York")
    except ImportError:
        # Fallback for older Python
        import pytz
        et = pytz.timezone("America/New_York")
    
    if target_date is None:
        target_date = datetime.now(et)
    
    if hour is None:
        hour = target_date.hour
    
    date_str = target_date.strftime("%Y-%m-%d")
    hour_str = f"{hour:02d}"
    
    return PDF_BASE_URL.format(date=date_str, hour=hour_str)


def download_pdf(url: str) -> Optional[bytes]:
    """Download PDF from URL."""
    print(f"📥 Downloading: {url}")
    
    try:
        response = requests.get(url, timeout=30)
        
        if response.status_code == 200:
            print(f"✅ Downloaded {len(response.content):,} bytes")
            return response.content
        elif response.status_code == 404:
            print(f"⚠️ PDF not found (404)")
            return None
        else:
            print(f"❌ Failed: HTTP {response.status_code}")
            return None
            
    except Exception as e:
        print(f"❌ Download error: {e}")
        return None


def find_latest_pdf() -> Tuple[Optional[bytes], str]:
    """Try to find the latest available PDF."""
    try:
        from zoneinfo import ZoneInfo
        et = ZoneInfo("America/New_York")
    except ImportError:
        import pytz
        et = pytz.timezone("America/New_York")
    
    now = datetime.now(et)
    print(f"🕐 Current time (ET): {now.strftime('%Y-%m-%d %I:%M %p')}")
    
    # Try current hour, then go back
    for hours_back in range(13):
        check_time = now - timedelta(hours=hours_back)
        url = generate_pdf_url(check_time, check_time.hour)
        
        content = download_pdf(url)
        if content:
            return content, url
    
    return None, ""


def parse_injury_pdf(pdf_content: bytes, debug: bool = False) -> List[Dict[str, Any]]:
    """Parse the injury report PDF using text extraction."""
    injuries = []
    
    print("\n📄 Parsing PDF...")
    
    try:
        with pdfplumber.open(BytesIO(pdf_content)) as pdf:
            print(f"   Pages: {len(pdf.pages)}")
            
            # Collect all text from all pages
            all_text = ""
            for page_num, page in enumerate(pdf.pages, 1):
                print(f"   Processing page {page_num}...")
                text = page.extract_text()
                if text:
                    all_text += text + "\n"
            
            if debug:
                print(f"\n   --- FULL TEXT (first 2000 chars) ---")
                print(all_text[:2000])
                print("   --- END TEXT ---\n")
            
            # Parse using regex patterns
            # Pattern: PlayerName Status Reason
            # Names are like: "Brown,Jaylen" or "HarperJr.,Ron" or "PaytonII,Gary"
            
            import re
            
            # Status keywords
            statuses = ["Questionable", "Out", "Probable", "Doubtful", "Available"]
            status_pattern = "|".join(statuses)
            
            # Team mapping for context
            team_abbr_to_name = {
                "BOS": "Boston Celtics", "MIN": "Minnesota Timberwolves",
                "TOR": "Toronto Raptors", "CHA": "Charlotte Hornets",
                "CHI": "Chicago Bulls", "IND": "Indiana Pacers",
                "BKN": "Brooklyn Nets", "MIL": "Milwaukee Bucks",
                "DET": "Detroit Pistons", "MIA": "Miami Heat",
                "NOP": "New Orleans Pelicans", "GSW": "Golden State Warriors",
                "DEN": "Denver Nuggets", "PHX": "Phoenix Suns",
                "DAL": "Dallas Mavericks", "LAC": "LA Clippers",
                "HOU": "Houston Rockets", "UTA": "Utah Jazz",
                "ATL": "Atlanta Hawks", "PHI": "Philadelphia 76ers",
                "CLE": "Cleveland Cavaliers", "OKC": "Oklahoma City Thunder",
                "POR": "Portland Trail Blazers", "NYK": "New York Knicks",
                "SAS": "San Antonio Spurs", "MEM": "Memphis Grizzlies",
                "SAC": "Sacramento Kings", "LAL": "Los Angeles Lakers",
                "ORL": "Orlando Magic", "WAS": "Washington Wizards",
            }
            
            current_team = ""
            current_matchup = ""
            
            # Split by lines and process
            lines = all_text.split('\n')
            
            for line in lines:
                line = line.strip()
                if not line or "NOTYETSUBMITTED" in line or "Page" in line:
                    continue
                if "GameDate" in line or "Injury Report:" in line:
                    continue
                
                # Check for matchup pattern (e.g., "BOS@MIN")
                matchup_match = re.search(r'([A-Z]{3})@([A-Z]{3})', line)
                if matchup_match:
                    current_matchup = matchup_match.group(0)
                
                # Check for team names in line
                for team in NBA_TEAMS:
                    if team in line:
                        # Extract full team name
                        for full_team in ["BostonCeltics", "MinnesotaTimberwolves", "TorontoRaptors",
                                         "CharlotteHornets", "ChicagoBulls", "IndianaPacers",
                                         "BrooklynNets", "MilwaukeeBucks", "DetroitPistons",
                                         "MiamiHeat", "NewOrleansPelicans", "GoldenStateWarriors",
                                         "DenverNuggets", "PhoenixSuns", "DallasMavericks",
                                         "LAClippers", "HoustonRockets", "UtahJazz",
                                         "AtlantaHawks", "Philadelphia76ers", "ClevelandCavaliers",
                                         "OklahomaCityThunder", "PortlandTrailBlazers", "NewYorkKnicks",
                                         "SanAntonioSpurs", "MemphisGrizzlies", "SacramentoKings",
                                         "LosAngelesLakers", "OrlandoMagic", "WashingtonWizards"]:
                            if full_team in line:
                                # Add spaces
                                spaced = re.sub(r'([a-z])([A-Z])', r'\1 \2', full_team)
                                spaced = re.sub(r'(\d+)', r' \1', spaced)
                                current_team = spaced
                                break
                        break
                
                # Pattern for player entries:
                # Name,First Status Reason
                # Examples:
                #   Brown,Jaylen Questionable Injury/Illness-LowBack;Spasms
                #   HarperJr.,Ron Out GLeague-Two-Way
                #   PaytonII,Gary Probable Injury/Illness-LeftAnkle;Sprain
                
                # Match pattern: Word with comma, then status, then reason
                player_pattern = rf'([A-Z][a-zA-Z]+(?:Jr\.|Sr\.|II|III|IV)?\.?,\s*[A-Z][a-z]+(?:\s+[A-Z]\.)?)\s+({status_pattern})\s+(.+)'
                match = re.search(player_pattern, line)
                
                if match:
                    name_raw = match.group(1)
                    status = match.group(2)
                    reason = match.group(3)
                    
                    # Clean up name - convert "Last,First" to "First Last"
                    if "," in name_raw:
                        parts = name_raw.split(",")
                        first = parts[1].strip() if len(parts) > 1 else ""
                        last = parts[0].strip()
                        player_name = f"{first} {last}"
                    else:
                        player_name = name_raw
                    
                    # Clean up reason - add spaces
                    reason = re.sub(r'([a-z])([A-Z])', r'\1 \2', reason)
                    reason = reason.replace("-", " - ").replace(";", "; ")
                    reason = re.sub(r'\s+', ' ', reason).strip()
                    
                    injuries.append({
                        "player_name_original": name_raw,
                        "player_name": player_name.strip(),
                        "team": current_team,
                        "matchup": current_matchup,
                        "status": status,
                        "reason": reason,
                    })
                    
                    if debug:
                        print(f"   ✓ Found: {player_name} - {status} - {reason[:40]}")
        
        print(f"\n✅ Parsed {len(injuries)} injury entries")
        return injuries
        
    except Exception as e:
        print(f"❌ Failed to parse PDF: {e}")
        import traceback
        traceback.print_exc()
        return []


def save_to_csv(injuries: List[Dict], output_path: str):
    """Save injuries to CSV file."""
    if not injuries:
        print("⚠️ No injuries to save")
        return
    
    fieldnames = ["player_name", "player_name_original", "team", "matchup", "status", "reason"]
    
    with open(output_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(injuries)
    
    print(f"\n💾 Saved to: {output_path}")


def main():
    parser = argparse.ArgumentParser(description="Parse NBA injury report PDF (local)")
    parser.add_argument("--hour", type=int, help="Specific hour to fetch (e.g., 08)")
    parser.add_argument("--output", "-o", default="injury_report.csv", help="Output CSV file")
    parser.add_argument("--debug", "-d", action="store_true", help="Show debug output")
    args = parser.parse_args()
    
    print("=" * 60)
    print("NBA Injury Report Parser (Local)")
    print("=" * 60)
    print(f"Output: {args.output}")
    print("=" * 60)
    
    # Download PDF
    if args.hour is not None:
        try:
            from zoneinfo import ZoneInfo
            et = ZoneInfo("America/New_York")
        except ImportError:
            import pytz
            et = pytz.timezone("America/New_York")
        now = datetime.now(et)
        url = generate_pdf_url(now, args.hour)
        pdf_content = download_pdf(url)
        if not pdf_content:
            print("\n❌ Could not download PDF for specified hour")
            return
    else:
        pdf_content, url = find_latest_pdf()
        if not pdf_content:
            print("\n❌ Could not find any injury report PDF")
            return
    
    print(f"\n📋 Using report: {url}")
    
    # Parse PDF
    injuries = parse_injury_pdf(pdf_content, debug=args.debug)
    
    if injuries:
        # Print sample
        print("\n" + "=" * 60)
        print("SAMPLE RESULTS")
        print("=" * 60)
        for i, inj in enumerate(injuries[:15], 1):
            status_emoji = {
                "Out": "🔴",
                "Questionable": "🟡",
                "Doubtful": "🟠",
                "Probable": "🟢",
                "Available": "✅",
            }.get(inj["status"], "⚪")
            
            print(f"{i:2}. {status_emoji} {inj['player_name']:<25} {inj['status']:<15} {inj['reason'][:40]}")
        
        if len(injuries) > 15:
            print(f"    ... and {len(injuries) - 15} more")
        
        # Save to CSV
        save_to_csv(injuries, args.output)
        
        # Summary
        print("\n" + "=" * 60)
        print("SUMMARY")
        print("=" * 60)
        
        # Count by status
        status_counts = {}
        for inj in injuries:
            status_counts[inj["status"]] = status_counts.get(inj["status"], 0) + 1
        
        for status, count in sorted(status_counts.items(), key=lambda x: -x[1]):
            print(f"  {status}: {count}")
        
        print(f"\n  Total: {len(injuries)}")
    else:
        print("\n⚠️ No injuries found in PDF")


if __name__ == "__main__":
    main()

