
import os
from supabase import create_client
from datetime import datetime
from collections import defaultdict
import statistics

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

# Platform mapping - Only using ESPN, Sleeper, Yahoo, and CBS for consensus
PLATFORMS = {
    1: "ESPN",
    2: "Yahoo", 
    3: "Sleeper"
}

CONSENSUS_PLATFORM_ID = 8

def fetch_latest_values_data():
    """
    Fetch the most recent records for each player from all platforms
    using the fantasy_values table (replaces adp_values).
    """
    try:
        print("🔍 Fetching latest fantasy_values data from all platforms...")
        
        # Get today's date for filtering
        today = datetime.now().date()
        
        # Fetch all records from today across all platforms
        response = supabase.table('fantasy_values').select(
            'player_id, platform_id, overall_rank, position_rank, platform_adp, created_at'
        ).gte('created_at', today.isoformat()).execute()
        
        if not response.data:
            print("⚠️ No ADP data found for today")
            return {}
        
        print(f"✅ Found {len(response.data)} total records from today (fantasy_values)")
        
        # Group by player_id and platform_id to get the latest record
        player_platform_data = defaultdict(dict)
        
        for record in response.data:
            player_id = record['player_id']
            platform_id = record['platform_id']
            
            # Only include our target platforms
            if platform_id not in PLATFORMS:
                continue
            
            # Keep the most recent record for each player-platform combination
            created_at = datetime.fromisoformat(record['created_at'].replace('Z', '+00:00'))
            
            if platform_id not in player_platform_data[player_id]:
                player_platform_data[player_id][platform_id] = record
            else:
                existing_time = datetime.fromisoformat(
                    player_platform_data[player_id][platform_id]['created_at'].replace('Z', '+00:00')
                )
                if created_at > existing_time:
                    player_platform_data[player_id][platform_id] = record
        
        print(f"✅ Processed data for {len(player_platform_data)} unique players")
        return player_platform_data
        
    except Exception as e:
        print(f"❌ Error fetching fantasy_values data: {e}")
        return {}

def calculate_consensus_rankings(player_platform_data):
    """
    Calculate consensus rankings by averaging across available platforms
    """
    print("\n🧮 Calculating consensus rankings...")
    
    consensus_data = []
    
    for player_id, platform_data in player_platform_data.items():
        if not platform_data:
            continue
        
        # Extract ranks from all available platforms
        overall_ranks = []
        position_ranks = []
        platform_adps = []
        available_platforms = list(platform_data.keys())
        
        for platform_id, data in platform_data.items():
            if data.get('overall_rank'):
                overall_ranks.append(data['overall_rank'])
            if data.get('position_rank'):
                position_ranks.append(data['position_rank'])
            if data.get('platform_adp'):
                platform_adps.append(data['platform_adp'])
        
        # Calculate averages with decimal precision
        consensus_overall_rank = None
        consensus_position_rank = None
        consensus_adp = None
        
        if overall_ranks:
            consensus_overall_rank = round(statistics.mean(overall_ranks), 2)  # 2 decimal places
        
        if position_ranks:
            consensus_position_rank = round(statistics.mean(position_ranks), 2)  # 2 decimal places
        
        if platform_adps:
            consensus_adp = round(statistics.mean(platform_adps), 2)
        
        # Create consensus record
        if consensus_overall_rank or consensus_position_rank:
            platform_names = [PLATFORMS[pid] for pid in available_platforms]
            consensus_record = {
                "player_id": player_id,
                "platform_id": CONSENSUS_PLATFORM_ID,
                "overall_rank": consensus_overall_rank,
                "position_rank": consensus_position_rank,
                "platform_adp": consensus_adp,
                "season": 2025,
                "source_url": "consensus_calculation",
                "note": f"Consensus from {len(available_platforms)} platforms: {', '.join(platform_names)}"
            }
            consensus_data.append(consensus_record)
    
    print(f"✅ Calculated consensus for {len(consensus_data)} players")
    return consensus_data

def insert_consensus_data(consensus_data, batch_size=50):
    """
    Insert consensus records into the fantasy_values table
    """
    if not consensus_data:
        return {"success": True, "total_inserted": 0}
    
    try:
        print(f"\n💾 Inserting {len(consensus_data)} consensus records into fantasy_values...")
        
        total_inserted = 0
        
        for i in range(0, len(consensus_data), batch_size):
            batch = consensus_data[i:i + batch_size]
            batch_num = (i // batch_size) + 1
            total_batches = (len(consensus_data) + batch_size - 1) // batch_size
            
            print(f"   📦 Inserting batch {batch_num}/{total_batches} ({len(batch)} records)...")
            
            response = supabase.table('fantasy_values').insert(batch).execute()
            
            if response.data:
                batch_inserted = len(response.data)
                total_inserted += batch_inserted
                print(f"   ✅ Batch {batch_num} completed: {batch_inserted} records inserted")
            else:
                total_inserted += len(batch)
        
        print(f"\n✅ Consensus data insertion completed! Total inserted: {total_inserted}")
        
        return {
            "success": True,
            "total_inserted": total_inserted
        }
        
    except Exception as e:
        print(f"❌ Error inserting consensus data: {e}")
        return {
            "success": False,
            "error": str(e)
        }

def handler(pd):
    """
    Pipedream handler function to create consensus ADP data
    """
    try:
        print("🏈 Consensus Processor - Starting (fantasy_values)...")
        print("=" * 50)
        print(f"📊 Creating consensus from platforms: {', '.join([f'{name} ({id})' for id, name in PLATFORMS.items()])}")
        print(f"🎯 Target consensus platform ID: {CONSENSUS_PLATFORM_ID}")
        
        # Step 1: Fetch latest data
        player_platform_data = fetch_latest_values_data()
        
        if not player_platform_data:
            return {
                "success": False,
                "error": "No fantasy_values data found for today",
                "message": "Make sure all platform scrapers have run successfully today"
            }
        
        # Step 2: Calculate consensus
        consensus_data = calculate_consensus_rankings(player_platform_data)
        
        if not consensus_data:
            return {
                "success": False,
                "error": "No consensus data calculated",
                "players_found": len(player_platform_data)
            }
        
        # Step 3: Insert into database
        insertion_result = insert_consensus_data(consensus_data)
        
        # Step 4: Calculate statistics
        platform_coverage = defaultdict(int)
        for player_data in player_platform_data.values():
            for platform_id in player_data.keys():
                platform_coverage[platform_id] += 1
        
        platform_stats = {}
        for platform_id, count in platform_coverage.items():
            platform_name = PLATFORMS.get(platform_id, f"Platform {platform_id}")
            platform_stats[platform_name] = count
        
        if insertion_result["success"]:
            return {
                "success": True,
                "total_players_processed": len(player_platform_data),
                "consensus_records_created": len(consensus_data),
                "consensus_records_inserted": insertion_result["total_inserted"],
                "platform_coverage": platform_stats,
                "consensus_platform_id": CONSENSUS_PLATFORM_ID,
                "summary": {
                    "platforms_used": list(PLATFORMS.values()),
                    "total_source_platforms": len(PLATFORMS),
                    "players_with_consensus": len(consensus_data),
                    "insertion_successful": True
                },
                "processed_at": datetime.utcnow().isoformat()
            }
        else:
            return {
                "success": False,
                "error": insertion_result.get("error", "Database insertion failed"),
                "total_players_processed": len(player_platform_data),
                "consensus_records_calculated": len(consensus_data),
                "platform_coverage": platform_stats,
                "processed_at": datetime.utcnow().isoformat()
            }
        
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        return {
            "success": False,
            "error": str(e),
            "error_type": type(e).__name__,
            "processed_at": datetime.utcnow().isoformat()
        }