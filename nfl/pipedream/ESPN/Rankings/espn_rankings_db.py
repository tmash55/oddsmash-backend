import os
import re
from supabase import create_client
from datetime import datetime
from difflib import SequenceMatcher

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

def fuzzy_match_player(scraped_name, scraped_position, scraped_team, nfl_players, threshold=0.6):
    """
    Stricter, name-first fuzzy match to prevent false positives.
    - Require last-name equality unless full-name similarity is extremely high.
    - Enforce a higher base name similarity before applying small position/team bonuses.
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

    # Thresholds
    BASE_NAME_THRESHOLD = 0.78
    STRONG_NAME_THRESHOLD = 0.92
    FINAL_ACCEPT_THRESHOLD = 0.80
    effective_accept_threshold = max(threshold, FINAL_ACCEPT_THRESHOLD)

    scraped_clean = normalize_name(scraped_name)
    scraped_pos_clean = scraped_position.strip().upper() if scraped_position else ""
    scraped_team_clean = scraped_team.strip().upper() if scraped_team else ""
    scraped_last = last_name(scraped_name)

    best_match = None
    best_score = 0.0

    # Track matches for debugging
    potential_matches = []

    for player in nfl_players:
        db_name_raw = player.get('full_name', '')
        db_name = normalize_name(db_name_raw)
        db_position = player.get('position_abbreviation', '').strip().upper()
        db_team = player.get('team_abbreviation', '').strip().upper()

        if not db_name:
            continue

        db_last = last_name(db_name_raw)
        names_last_equal = scraped_last and db_last and (scraped_last == db_last)

        name_score = SequenceMatcher(None, scraped_clean, db_name).ratio()

        # Require same last name unless the overall name similarity is extremely high
        if not names_last_equal and name_score < STRONG_NAME_THRESHOLD:
            continue

        # Require minimum base similarity regardless
        if name_score < BASE_NAME_THRESHOLD:
            continue

        # Small bonuses
        position_bonus = 0.0
        if scraped_pos_clean and db_position:
            if scraped_pos_clean == db_position:
                position_bonus = 0.05
            elif scraped_pos_clean in ['RB', 'FB'] and db_position in ['RB', 'FB']:
                position_bonus = 0.03

        team_bonus = 0.0
        if scraped_team_clean and db_team and scraped_team_clean == db_team:
            team_bonus = 0.05

        final_score = name_score + position_bonus + team_bonus

        if name_score >= BASE_NAME_THRESHOLD:
            potential_matches.append({
                'name': player.get('full_name', ''),
                'name_score': round(name_score, 3),
                'position_bonus': round(position_bonus, 3),
                'team_bonus': round(team_bonus, 3),
                'final_score': round(final_score, 3),
                'db_pos': db_position,
                'db_team': db_team
            })

        if final_score > best_score:
            best_score = final_score
            best_match = player

    # Final acceptance
    if best_match and best_score >= effective_accept_threshold:
        return best_match, best_score

    # Debug output for unmatched high-profile players
    debug_names = ['saquon barkley', 'christian mccaffrey', 'josh allen', 'jahmyr gibbs', 'ceedee lamb', 'bijan robinson', 'puka nacua']
    if not best_match and (scraped_clean in debug_names or any(name in scraped_clean for name in ['saquon', 'barkley', 'bijan', 'jahmyr', 'gibbs', 'ceedee', 'lamb', 'puka', 'nacua'])):
        print(f"\n🔍 DEBUG - No match for '{scraped_name}' ({scraped_pos_clean}, {scraped_team_clean})")
        print(f"   Cleaned search: '{scraped_clean}'")
        print(f"   Database has {len(nfl_players)} players loaded")
        print("   Top potential matches:")
        for match in sorted(potential_matches, key=lambda x: x['final_score'], reverse=True)[:5]:
            print(f"     {match['name']} - Score: {match['final_score']} (name: {match['name_score']}, pos: {match['position_bonus']}, team: {match['team_bonus']}) [{match['db_pos']}, {match['db_team']}]")
        exact_matches = [p for p in nfl_players if normalize_name(p.get('full_name', '')) == scraped_clean]
        if exact_matches:
            print(f"   ⚠️ FOUND EXACT NAME MATCH: {exact_matches[0]['full_name']} ({exact_matches[0].get('position_abbreviation', 'N/A')}, {exact_matches[0].get('team_abbreviation', 'N/A')})")
        else:
            print(f"   ❌ No exact name match found for '{scraped_clean}'")

    return None, 0.0

def fetch_nfl_players():
    """
    Fetch all NFL players from the database for fuzzy matching
    Include position and team for enhanced matching
    """
    try:
        print("🔍 Fetching NFL players from database...")
        # Use pagination to ensure we get ALL players (Supabase has limits)
        all_players = []
        page_size = 1000
        offset = 0
        
        while True:
            response = supabase.table('nfl_players').select(
                'player_id, full_name, position_abbreviation, team_abbreviation'
            ).range(offset, offset + page_size - 1).execute()
            
            if not response.data:
                break
                
            all_players.extend(response.data)
            
            # If we got less than page_size records, we're done
            if len(response.data) < page_size:
                break
                
            offset += page_size
        
        response.data = all_players
        
        if response.data:
            print(f"✅ Loaded {len(response.data)} NFL players for matching")
            print(f"   Sample: {response.data[0].get('full_name', 'N/A')} ({response.data[0].get('position_abbreviation', 'N/A')}, {response.data[0].get('team_abbreviation', 'N/A')})")
            
            # Debug: Check if our problem players are in the loaded data
            test_names = ['Jahmyr Gibbs', 'CeeDee Lamb']
            for test_name in test_names:
                found = [p for p in response.data if p['full_name'] == test_name]
                if found:
                    print(f"   ✅ Found test player: {found[0]['full_name']} ({found[0].get('position_abbreviation', 'N/A')}, {found[0].get('team_abbreviation', 'N/A')})")
                else:
                    print(f"   ❌ Missing test player: {test_name}")
            
            return response.data
        else:
            print("⚠️ No NFL players found in database")
            return []
            
    except Exception as e:
        print(f"❌ Error fetching NFL players: {e}")
        return []

def insert_adp_data(matched_data, batch_size=50):
    """
    Insert matched ADP data into the fantasy_values table for historical tracking
    Each run creates new records to track daily changes
    """
    try:
        print(f"\n💾 Starting database insertion of {len(matched_data)} records...")
        
        # Prepare data for database insertion
        db_records = []
        for record in matched_data:
            db_record = {
                "player_id": record["player_id"],
                "platform_id": record["platform_id"],
                "overall_rank": record["overall_rank"],
                "position_rank": record["position_rank"],
                "platform_adp": record.get("platform_adp"),  # May be None
                "season": record["season"],
                "source_url": record["source_url"],
                "note": record["note"]
                # created_at and updated_at will be handled by database defaults
            }
            db_records.append(db_record)
        
        # Insert in batches to avoid timeouts
        total_inserted = 0
        total_updated = 0
        
        for i in range(0, len(db_records), batch_size):
            batch = db_records[i:i + batch_size]
            batch_num = (i // batch_size) + 1
            total_batches = (len(db_records) + batch_size - 1) // batch_size
            
            print(f"   📦 Processing batch {batch_num}/{total_batches} ({len(batch)} records)...")
            
            # Simple insert for historical tracking - each run creates new records
            # This allows us to see how ADP changes over time
            response = supabase.table('fantasy_values').insert(batch).execute()
            
            if response.data:
                batch_inserted = len(response.data)
                total_inserted += batch_inserted
                print(f"   ✅ Batch {batch_num} completed: {batch_inserted} records processed")
            else:
                print(f"   ⚠️ Batch {batch_num} returned no data (might still be successful)")
                total_inserted += len(batch)  # Assume success if no error
        
        print(f"\n✅ Database insertion completed!")
        print(f"   📊 Total records processed: {total_inserted}")
        print(f"   🔄 Batch size: {batch_size}")
        print(f"   📈 Success rate: 100%")
        
        return {
            "success": True,
            "total_processed": total_inserted,
            "batch_size": batch_size,
            "total_batches": (len(db_records) + batch_size - 1) // batch_size
        }
        
    except Exception as e:
        print(f"❌ Error inserting data: {e}")
        return {
            "success": False,
            "error": str(e),
            "total_attempted": len(matched_data)
        }

def handler(pd):
    try:
        # Debug: Show all available steps first
        if hasattr(pd.steps, 'keys'):
            available_steps = list(pd.steps.keys())
        else:
            available_steps = [attr for attr in dir(pd.steps) if not attr.startswith('_')]
        print("🔍 Available step names:", available_steps)
        
        # Try the new step name first (primary)
        possible_names = [
            'ESPN_Rankings'
        ]
        scraper_step = None
        used_name = None
        
        # First, try our expected names
        for name in possible_names:
            if name in pd.steps:
                scraper_step = pd.steps[name]
                used_name = name
                print(f"✅ Found step with name: {name}")
                break
        
        # If no match found, try to find any step that contains "ESPN" or "scraper"
        if not scraper_step:
            print("🔍 No exact match found, searching for ESPN-related steps...")
            for step_name in available_steps:
                if any(keyword in step_name.lower() for keyword in ['espn', 'scraper', 'adp']):
                    scraper_step = pd.steps[step_name]
                    used_name = step_name
                    print(f"✅ Found ESPN-related step: {step_name}")
                    break
        
        # If still no match, just use the first available step (assuming single-step workflow)
        if not scraper_step and len(available_steps) == 1:
            step_name = available_steps[0]
            scraper_step = pd.steps[step_name]
            used_name = step_name
            print(f"✅ Using single available step: {step_name}")
        
        if not scraper_step:
            print("❌ No ESPN scraper step found with expected names")
            return {
                "error": "ESPN scraper step not found",
                "available_steps": available_steps,
                "expected_names": possible_names
            }
        
        # Access the return value
        if '$return_value' in scraper_step:
            puppeteer_step = scraper_step['$return_value']
        else:
            print(f"🔍 Step '{used_name}' contents:", list(scraper_step.keys()) if hasattr(scraper_step, 'keys') else str(scraper_step))
            puppeteer_step = scraper_step
        
        # Check if scraping was successful
        if not puppeteer_step.get("success", False):
            print("❌ ESPN scraper step failed")
            print(f"🔍 Scraper response: {puppeteer_step}")
            print(f"🔍 Error details: {puppeteer_step.get('error', 'No error details')}")
            print(f"🔍 Success flag: {puppeteer_step.get('success', 'No success flag')}")
            return {
                "error": "ESPN scraping failed",
                "details": puppeteer_step.get("error", "Unknown error"),
                "full_response": puppeteer_step
            }
        
        # Extract the raw data array
        raw_data = puppeteer_step["data"]
        
        print(f"✅ Received {len(raw_data)} records from ESPN scraper step.")
        
        # Fetch NFL players for fuzzy matching
        nfl_players = fetch_nfl_players()
        
        if not nfl_players:
            return {
                "success": False,
                "error": "Could not fetch NFL players from database",
                "raw_data_count": len(raw_data)
            }
        
        # Process each scraped player and find matches
        print("🔍 Starting fuzzy matching process...")
        print(f"   Sample scraped player: {raw_data[0] if raw_data else 'No data'}")
        matched_data = []
        unmatched_players = []
        match_stats = {"exact": 0, "fuzzy": 0, "enhanced": 0, "unmatched": 0}
        
        for i, scraped_player in enumerate(raw_data):
            if i % 50 == 0:  # Progress indicator
                print(f"   Processing player {i+1}/{len(raw_data)}...")
            
            scraped_name = scraped_player.get('full_name', '')
            if not scraped_name:
                print(f"⚠️ Skipping player with missing name: {scraped_player}")
                continue
            
            # Try fuzzy matching with position and team data
            scraped_position = scraped_player.get('Position', '')
            scraped_team = scraped_player.get('Team', '')
            matched_player, score = fuzzy_match_player(scraped_name, scraped_position, scraped_team, nfl_players)
            
            if matched_player:
                # Normalize rank fields from scraper (supports ESPN_New shape)
                overall_rank_val = scraped_player.get('overall_rank')
                if overall_rank_val is None:
                    overall_rank_val = scraped_player.get('playerRank')
                # Coerce overall_rank to int if string
                try:
                    if isinstance(overall_rank_val, str):
                        overall_rank_val = int(re.search(r"\d+", overall_rank_val).group())
                except Exception:
                    overall_rank_val = None

                position_rank_val = scraped_player.get('position_rank')
                if position_rank_val is None:
                    position_rank_val = scraped_player.get('positionRank')
                # Extract numeric portion from strings like "WR1"
                try:
                    if isinstance(position_rank_val, str):
                        num_match = re.search(r"\d+", position_rank_val)
                        position_rank_val = int(num_match.group()) if num_match else None
                except Exception:
                    position_rank_val = None

                # Create database-ready record
                db_record = {
                    "player_id": matched_player['player_id'],
                    "platform_id": scraped_player.get('platform_id', 1),  # ESPN platform ID
                    "overall_rank": overall_rank_val,
                    "position_rank": position_rank_val,
                    "platform_adp": None,  # Not provided by ESPN projections
                    "season": scraped_player.get('season', 2025),
                    "source_url": scraped_player.get('source_url'),
                    "note": scraped_player.get('note', 'ESPN projections'),
                    # Keep original data for reference
                    "scraped_name": scraped_name,
                    "matched_name": matched_player['full_name'],
                    "match_score": round(score, 3),
                    "position": scraped_player.get('Position'),
                    "team": scraped_player.get('Team')
                }
                
                matched_data.append(db_record)
                
                # Track match quality
                if score >= 0.95:
                    match_stats["exact"] += 1
                elif score >= 0.85:
                    match_stats["enhanced"] += 1  # Good matches with position/team boost
                else:
                    match_stats["fuzzy"] += 1
                    
            else:
                unmatched_players.append({
                    "scraped_name": scraped_name,
                    "position": scraped_player.get('Position'),
                    "team": scraped_player.get('Team'),
                    "overall_rank": scraped_player.get('overall_rank')
                })
                match_stats["unmatched"] += 1
        
        print(f"\n📊 ESPN Matching Results:")
        print(f"   ✅ Exact matches (95%+): {match_stats['exact']}")
        print(f"   🚀 Enhanced matches (85-95%): {match_stats['enhanced']}")
        print(f"   🔍 Fuzzy matches (70-85%): {match_stats['fuzzy']}")
        print(f"   ❌ Unmatched: {match_stats['unmatched']}")
        print(f"   📈 Total processed: {len(matched_data)} ready for database")
        
        # Show sample matched data
        print(f"\n📋 Sample matched data:")
        for player in matched_data[:3]:
            print(f"   {player['scraped_name']} → {player['matched_name']} (ID: {player['player_id']}, Score: {player['match_score']})")
        
        # Show unmatched players for review
        if unmatched_players:
            print(f"\n⚠️ Unmatched players (first 5):")
            for player in unmatched_players[:5]:
                print(f"   {player['scraped_name']} ({player['position']}, {player['team']}, Rank: {player['overall_rank']})")
        
        # Insert matched data into database
        insertion_result = None
        if matched_data:
            insertion_result = insert_adp_data(matched_data)
        else:
            print("\n⚠️ No matched data to insert into database")
        
        # Return comprehensive results
        return {
            "success": True,
            "platform": "ESPN",
            "total_scraped": len(raw_data),
            "total_matched": len(matched_data),
            "total_unmatched": len(unmatched_players),
            "match_stats": match_stats,
            "database_insertion": insertion_result,
            "matched_data": matched_data[:5],  # Sample for verification (reduced for performance)
            "unmatched_players": unmatched_players,  # For manual review
            "summary": puppeteer_step.get("summary", {}),
            "processed_at": datetime.utcnow().isoformat()
        }
        
    except (KeyError, AttributeError) as e:
        print(f"❌ Error accessing steps: {e}")
        
        # Debug: Show available steps
        try:
            if hasattr(pd.steps, 'keys'):
                available_steps = list(pd.steps.keys())
            else:
                available_steps = [attr for attr in dir(pd.steps) if not attr.startswith('_')]
            print("🔍 Available steps:", available_steps)
            
            # Try to access scraper step for debugging
            if 'ESPN_New' in pd.steps:
                print("🔍 ESPN scraper step found")
                scraper_data = pd.steps['ESPN_New']
                print("🔍 Scraper data type:", type(scraper_data))
                print("🔍 Scraper keys:", list(scraper_data.keys()) if hasattr(scraper_data, 'keys') else 'No keys method')
        except Exception as debug_error:
            print(f"🔍 Debug error: {debug_error}")
        
        return {
            "error": f"Error accessing steps: {e}",
            "debug_tip": "Check that the previous step is named 'ESPN_New' and completed successfully"
        }
    
    except Exception as e:
        print(f"❌ Error: {e}")
        return {
            "error": str(e),
            "error_type": type(e).__name__
        }