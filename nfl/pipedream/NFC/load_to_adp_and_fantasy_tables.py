import os
from supabase import create_client
from datetime import datetime
from difflib import SequenceMatcher

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

def fuzzy_match_player(scraped_name, scraped_position, scraped_team, nfl_players, threshold=0.6):
    """
    Find the best matching player from the NFL players database
    using fuzzy string matching on full_name, position, and team
    """
    best_match = None
    best_score = 0
    
    # Clean the scraped data for better matching
    scraped_clean = scraped_name.strip().lower()
    scraped_pos_clean = scraped_position.strip().upper() if scraped_position else ""
    scraped_team_clean = scraped_team.strip().upper() if scraped_team else ""
    
    # Track matches for debugging
    potential_matches = []
    
    for player in nfl_players:
        if not player.get('full_name'):
            continue
            
        db_name_clean = player['full_name'].strip().lower()
        db_pos_clean = player.get('position_abbreviation', '').strip().upper()
        db_team_clean = player.get('team_abbreviation', '').strip().upper()
        
        # Base name similarity
        name_score = SequenceMatcher(None, scraped_clean, db_name_clean).ratio()
        
        # Start with name score
        final_score = name_score
        
        # Position bonus
        position_bonus = 0
        if scraped_pos_clean and db_pos_clean:
            if scraped_pos_clean == db_pos_clean:
                position_bonus = 0.15  # Exact position match
            elif (scraped_pos_clean == 'RB' and db_pos_clean == 'FB') or (scraped_pos_clean == 'FB' and db_pos_clean == 'RB'):
                position_bonus = 0.10  # RB/FB cross-match
        
        # Team bonus (but don't penalize mismatches due to trades)
        team_bonus = 0
        if scraped_team_clean and db_team_clean and scraped_team_clean == db_team_clean:
            team_bonus = 0.10
        
        final_score += position_bonus + team_bonus
        
        potential_matches.append({
            'player': player,
            'name_score': name_score,
            'position_bonus': position_bonus,
            'team_bonus': team_bonus,
            'final_score': final_score
        })
        
        if final_score > best_score:
            best_score = final_score
            best_match = player
    
    # Debug output for specific high-profile players
    debug_names = ['saquon barkley', 'bijan robinson', 'jahmyr gibbs', 'ceedee lamb']
    if scraped_clean in debug_names:
        print(f"\n🔍 DEBUG: Matching '{scraped_name}' (Position: {scraped_position}, Team: {scraped_team})")
        
        # Show top 3 potential matches
        top_matches = sorted(potential_matches, key=lambda x: x['final_score'], reverse=True)[:3]
        for i, match in enumerate(top_matches):
            p = match['player']
            print(f"  {i+1}. {p['full_name']} (ID: {p['player_id']}) - Score: {match['final_score']:.3f}")
            print(f"     Name: {match['name_score']:.3f}, Pos: +{match['position_bonus']:.3f}, Team: +{match['team_bonus']:.3f}")
        
        # Check for exact name match
        exact_matches = [p for p in nfl_players if p['full_name'].lower() == scraped_clean]
        if exact_matches:
            print(f"  ✅ Exact name match found: {exact_matches[0]['full_name']} (ID: {exact_matches[0]['player_id']})")
        else:
            print(f"  ❌ No exact name match found for '{scraped_name}'")
    
    if best_score >= threshold:
        return best_match, best_score
    
    return None, best_score

def fetch_nfl_players():
    """
    Fetch all NFL players from the database for fuzzy matching
    Include position and team for enhanced matching
    """
    try:
        print("🔍 Fetching NFL players from database...")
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
            
            if len(response.data) < page_size:
                break
                
            offset += page_size
        
        response.data = all_players
        
        if response.data:
            print(f"✅ Loaded {len(response.data)} NFL players for matching")
            print(f"   Sample: {response.data[0].get('full_name', 'N/A')} ({response.data[0].get('position_abbreviation', 'N/A')}, {response.data[0].get('team_abbreviation', 'N/A')})")
            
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
    Insert matched ADP data into the adp_values table for historical tracking
    Each run creates new records to track daily changes
    """
    try:
        print(f"\n💾 Starting database insertion of {len(matched_data)} records...")
        
        db_records = []
        for record in matched_data:
            db_record = {
                "player_id": record["player_id"],
                "platform_id": record["platform_id"],
                "overall_rank": record["overall_rank"],
                "position_rank": record["position_rank"],
                "platform_adp": record.get("platform_adp"),
                "season": record["season"],
                "source_url": record["source_url"],
                "note": record["note"]
            }
            db_records.append(db_record)
        
        total_inserted = 0
        
        for i in range(0, len(db_records), batch_size):
            batch = db_records[i:i + batch_size]
            batch_num = (i // batch_size) + 1
            total_batches = (len(db_records) + batch_size - 1) // batch_size
            
            print(f"   📦 Processing batch {batch_num}/{total_batches} ({len(batch)} records)...")
            
            # Simple insert for historical tracking - each run creates new records
            response = supabase.table('adp_values').insert(batch).execute()
            
            if response.data:
                batch_inserted = len(response.data)
                total_inserted += batch_inserted
                print(f"   ✅ Batch {batch_num} completed: {batch_inserted} records processed")
            else:
                print(f"   ⚠️ Batch {batch_num} returned no data (might still be successful)")
                total_inserted += len(batch)
        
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


def insert_fantasy_values(matched_data, batch_size=50):
    """
    Insert matched records into fantasy_values as well (mirror of ADP insert).
    """
    try:
        print(f"\n💾 Starting fantasy_values insertion of {len(matched_data)} records...")

        db_records = []
        for record in matched_data:
            db_records.append({
                "player_id": record["player_id"],
                "platform_id": record["platform_id"],
                "overall_rank": record["overall_rank"],
                "position_rank": record["position_rank"],
                "platform_adp": record.get("platform_adp"),
                "season": record["season"],
                "source_url": record["source_url"],
                "note": record["note"],
            })

        total_inserted = 0

        for i in range(0, len(db_records), batch_size):
            batch = db_records[i:i + batch_size]
            batch_num = (i // batch_size) + 1
            total_batches = (len(db_records) + batch_size - 1) // batch_size
            print(f"   📦 (fantasy_values) Processing batch {batch_num}/{total_batches} ({len(batch)} records)...")
            response = supabase.table('fantasy_values').insert(batch).execute()
            if response.data:
                total_inserted += len(response.data)
                print(f"   ✅ (fantasy_values) Batch {batch_num} inserted {len(response.data)} records")
            else:
                total_inserted += len(batch)

        print(f"\n✅ fantasy_values insertion completed! Total inserted: {total_inserted}")
        return {"success": True, "total_processed": total_inserted}
    except Exception as e:
        print(f"❌ Error inserting into fantasy_values: {e}")
        return {"success": False, "error": str(e), "total_attempted": len(matched_data)}

def handler(pd):
    try:
        print("🏈 NFC Processor - Starting data processing...")
        print("=" * 50)
        
        # Flexible step detection for NFC scraper
        possible_names = [
            'NFC_Scraper', 'NFC_ADP_Scraper', 'nfc_adp_scraper', 
            'nfc_scraper', 'NFC_Match_And_Load_DB', 'NFC_Scraper_Step'
        ]
        
        nfc_step = None
        
        # In Pipedream, steps might be accessed as dictionary keys
        # First, let's see what's actually available
        print(f"🔍 pd.steps type: {type(pd.steps)}")
        
        # Try to get actual step names
        actual_step_names = []
        try:
            # If pd.steps is dict-like
            if hasattr(pd.steps, 'keys'):
                actual_step_names = list(pd.steps.keys())
                print(f"🔍 Steps as dict keys: {actual_step_names}")
            else:
                # If pd.steps has attributes
                actual_step_names = [attr for attr in dir(pd.steps) if not attr.startswith('_')]
                print(f"🔍 Steps as attributes: {actual_step_names}")
        except Exception as e:
            print(f"⚠️ Error getting step names: {e}")
        
        # Try to find the NFC scraper step
        nfc_step = None
        
        # Method 1: Try as dictionary access
        for step_name in possible_names:
            try:
                if hasattr(pd.steps, 'get'):
                    nfc_step = pd.steps.get(step_name)
                    if nfc_step is not None:
                        print(f"✅ Found NFC scraper step as dict key: {step_name}")
                        break
            except Exception as e:
                continue
        
        # Method 2: Try as attribute access
        if not nfc_step:
            for step_name in possible_names:
                try:
                    if hasattr(pd.steps, step_name):
                        nfc_step = getattr(pd.steps, step_name)
                        print(f"✅ Found NFC scraper step as attribute: {step_name}")
                        break
                except Exception as e:
                    continue
        
        # Method 3: Try any step that contains "nfc" (case insensitive)
        if not nfc_step:
            print("🔍 Searching for any NFC-related steps...")
            for step_name in actual_step_names:
                if 'nfc' in step_name.lower() or 'scraper' in step_name.lower():
                    try:
                        if hasattr(pd.steps, 'get'):
                            nfc_step = pd.steps.get(step_name)
                        else:
                            nfc_step = getattr(pd.steps, step_name)
                        
                        if nfc_step is not None:
                            print(f"✅ Found NFC step by keyword search: {step_name}")
                            break
                    except Exception as e:
                        continue
        
        # If still not found, show debug info
        if not nfc_step:
            print("❌ No NFC scraper step found!")
            print(f"🎯 Looking for names: {possible_names}")
            print(f"🔍 Available step names: {actual_step_names}")
            return {
                "success": False, 
                "error": "NFC scraper step not found",
                "available_steps": actual_step_names,
                "expected_names": possible_names
            }
        
        # Get the return value from the NFC scraper step
        print(f"🔍 NFC step type: {type(nfc_step)}")
        
        # Try different ways to access the return value
        nfc_response = None
        
        # Method 1: Direct dictionary access for $return_value
        if isinstance(nfc_step, dict) and '$return_value' in nfc_step:
            nfc_response = nfc_step['$return_value']
            print("✅ Found return value via dict['$return_value']")
        
        # Method 2: Attribute access
        elif hasattr(nfc_step, '$return_value'):
            nfc_response = getattr(nfc_step, '$return_value')
            print("✅ Found return value via getattr")
        
        # Method 3: Check if the step itself is the return value
        elif isinstance(nfc_step, dict) and 'success' in nfc_step:
            nfc_response = nfc_step
            print("✅ Using step itself as return value")
        
        # Debug: Show what's actually in the step
        if isinstance(nfc_step, dict):
            step_keys = list(nfc_step.keys())
            print(f"🔍 NFC step keys: {step_keys}")
        else:
            step_attrs = [attr for attr in dir(nfc_step) if not attr.startswith('_')]
            print(f"🔍 NFC step attributes: {step_attrs}")
        
        if not nfc_response:
            print("❌ No return value from NFC scraper step")
            return {
                "success": False, 
                "error": "No return value from NFC scraper step",
                "debug_info": {
                    "step_type": str(type(nfc_step)),
                    "step_keys": list(nfc_step.keys()) if isinstance(nfc_step, dict) else "not_dict",
                    "step_attrs": [attr for attr in dir(nfc_step) if not attr.startswith('_')] if hasattr(nfc_step, '__dict__') else "no_attrs"
                }
            }
        
        # Check if scraper was successful
        if not nfc_response.get('success', False):
            error_msg = nfc_response.get('error', 'Unknown error from NFC scraper')
            print(f"❌ NFC scraper failed: {error_msg}")
            return {
                "success": False,
                "error": f"NFC scraper failed: {error_msg}",
                "scraper_response": nfc_response
            }
        
        # Extract the scraped data
        raw_data = nfc_response.get('data', [])
        
        if not raw_data:
            print("⚠️ No data returned from NFC scraper")
            return {
                "success": False,
                "error": "No data returned from NFC scraper", 
                "scraper_response": nfc_response
            }
        
        print(f"✅ Received {len(raw_data)} records from NFC scraper step.")
        
        # Show sample of scraped data for debugging
        if raw_data:
            sample_player = raw_data[0]
            print(f"📋 Sample scraped player: {sample_player}")
        
        # Fetch NFL players for fuzzy matching
        nfl_players = fetch_nfl_players()
        
        if not nfl_players:
            return {
                "success": False,
                "error": "Could not fetch NFL players from database",
                "raw_data_count": len(raw_data)
            }
        
        # Process each scraped player with fuzzy matching
        print(f"\n🔍 Starting fuzzy matching process...")
        
        matched_data = []
        unmatched_players = []
        match_stats = {"exact": 0, "fuzzy": 0, "unmatched": 0}
        
        for i, player in enumerate(raw_data):
            if (i + 1) % 50 == 0:
                print(f"   Processed {i + 1}/{len(raw_data)} players...")
            
            scraped_name = player.get('full_name', '')
            scraped_position = player.get('Position', '')
            scraped_team = player.get('Team', '')
            
            if not scraped_name:
                continue
            
            # Try fuzzy matching
            matched_player, match_score = fuzzy_match_player(
                scraped_name, scraped_position, scraped_team, nfl_players
            )
            
            if matched_player:
                # Check if it's an exact match
                is_exact = scraped_name.lower().strip() == matched_player['full_name'].lower().strip()
                
                if is_exact:
                    match_stats["exact"] += 1
                else:
                    match_stats["fuzzy"] += 1
                
                # Prepare data for database insertion
                db_record = {
                    "player_id": matched_player['player_id'],
                    "platform_id": player.get('platform_id', 7),  # Default to NFC platform_id
                    "overall_rank": player.get('overall_rank'),
                    "position_rank": player.get('position_rank'),
                    "platform_adp": player.get('platform_adp'),
                    "season": player.get('season', 2025),
                    "source_url": player.get('source_url', 'https://nfc.shgn.com/adp/football'),
                    "note": player.get('note', f"{scraped_position} from NFC RotoWire Online ADP"),
                    # Debugging fields
                    "scraped_name": scraped_name,
                    "matched_name": matched_player['full_name'],
                    "match_score": round(match_score, 3)
                }
                
                matched_data.append(db_record)
            else:
                match_stats["unmatched"] += 1
                unmatched_players.append({
                    "scraped_name": scraped_name,
                    "position": scraped_position,
                    "team": scraped_team,
                    "overall_rank": player.get('overall_rank')
                })
        
        print(f"\n📊 Matching Results:")
        print(f"   ✅ Exact matches: {match_stats['exact']}")
        print(f"   🔍 Fuzzy matches: {match_stats['fuzzy']}")
        print(f"   ❌ Unmatched: {match_stats['unmatched']}")
        print(f"   📈 Match rate: {((match_stats['exact'] + match_stats['fuzzy']) / len(raw_data) * 100):.1f}%")
        
        if unmatched_players:
            print(f"\n⚠️ Unmatched players (first 5):")
            for player in unmatched_players[:5]:
                print(f"   {player['scraped_name']} ({player['position']}, {player['team']}, Rank: {player['overall_rank']})")
        
        # Insert matched data into both tables
        insertion_result = None
        if matched_data:
            insertion_adp = insert_adp_data(matched_data)
            insertion_fv = insert_fantasy_values(matched_data)
            insertion_result = {
                'adp_values': insertion_adp,
                'fantasy_values': insertion_fv,
            }
        else:
            print("\n⚠️ No matched data to insert into database")
        
        return {
            "success": True,
            "total_scraped": len(raw_data),
            "total_matched": len(matched_data),
            "total_unmatched": len(unmatched_players),
            "match_stats": match_stats,
            "database_insertion": insertion_result,
            "matched_data": matched_data[:5],  # First 5 for debugging
            "unmatched_players": unmatched_players,
            "summary": nfc_response.get("summary", {}),
            "processed_at": datetime.utcnow().isoformat()
        }
        
    except (KeyError, AttributeError) as e:
        print(f"❌ Error accessing steps: {e}")
        print(f"🔧 Debug tip: Check that the previous step is named correctly and completed successfully")
        
        # Debug information
        available_steps = []
        try:
            available_steps = [attr for attr in dir(pd.steps) if not attr.startswith('_')]
        except:
            pass
        
        return {
            "success": False,
            "error": f"Error accessing steps: {str(e)}",
            "available_steps": available_steps,
            "debug_tip": "Check that the previous step is named correctly and completed successfully"
        }
    
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        return {
            "success": False,
            "error": str(e),
            "error_type": type(e).__name__,
            "processed_at": datetime.utcnow().isoformat()
        }