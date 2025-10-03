import os
from supabase import create_client
from datetime import datetime, timedelta
from collections import defaultdict
import statistics

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

# Platform mapping for reference
PLATFORMS = {
    1: "ESPN",
    2: "Yahoo", 
    3: "Sleeper",
    6: "CBS",
    7: "NFC"
}

CONSENSUS_PLATFORM_ID = 8

def fetch_latest_adp_data():
    """
    Fetch the most recent ADP records for each player from all platforms
    Only gets records from today to ensure we're working with the latest data
    """
    try:
        print("🔍 Fetching latest ADP data from all platforms...")
        
        # Get today's date for filtering
        today = datetime.now().date()
        
        # Fetch all records from today across all platforms
        response = supabase.table('adp_values').select(
            'player_id, platform_id, overall_rank, position_rank, platform_adp, created_at'
        ).gte('created_at', today.isoformat()).execute()
        
        if not response.data:
            print("⚠️ No ADP data found for today")
            return {}
        
        print(f"✅ Found {len(response.data)} total records from today")
        
        # Group by player_id and platform_id to get the latest record for each combination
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
                # Keep the more recent record
                existing_time = datetime.fromisoformat(
                    player_platform_data[player_id][platform_id]['created_at'].replace('Z', '+00:00')
                )
                if created_at > existing_time:
                    player_platform_data[player_id][platform_id] = record
        
        print(f"✅ Processed data for {len(player_platform_data)} unique players")
        
        # Show platform coverage stats
        platform_coverage = defaultdict(int)
        for player_data in player_platform_data.values():
            for platform_id in player_data.keys():
                platform_coverage[platform_id] += 1
        
        print("📊 Platform coverage:")
        for platform_id, count in sorted(platform_coverage.items()):
            platform_name = PLATFORMS.get(platform_id, f"Platform {platform_id}")
            print(f"   {platform_name}: {count} players")
        
        return player_platform_data
        
    except Exception as e:
        print(f"❌ Error fetching ADP data: {e}")
        return {}

def calculate_consensus_rankings(player_platform_data):
    """
    Calculate consensus rankings by averaging across available platforms
    """
    print("\n🧮 Calculating consensus rankings...")
    
    consensus_data = []
    stats = {
        "total_players": 0,
        "players_with_multiple_platforms": 0,
        "single_platform_players": 0,
        "platform_combinations": defaultdict(int)
    }
    
    for player_id, platform_data in player_platform_data.items():
        if not platform_data:
            continue
        
        stats["total_players"] += 1
        
        # Extract ranks from all available platforms
        overall_ranks = []
        position_ranks = []
        platform_adps = []
        available_platforms = list(platform_data.keys())
        
        # Track platform combinations for stats
        platform_combo = tuple(sorted(available_platforms))
        stats["platform_combinations"][platform_combo] += 1
        
        if len(available_platforms) == 1:
            stats["single_platform_players"] += 1
        else:
            stats["players_with_multiple_platforms"] += 1
        
        for platform_id, data in platform_data.items():
            if data.get('overall_rank'):
                overall_ranks.append(data['overall_rank'])
            if data.get('position_rank'):
                position_ranks.append(data['position_rank'])
            if data.get('platform_adp'):
                platform_adps.append(data['platform_adp'])
        
        # Calculate averages (floats) first
        consensus_overall_rank = None
        consensus_position_rank = None
        consensus_adp = None
        
        if overall_ranks:
            consensus_overall_rank = round(statistics.mean(overall_ranks), 2)  # 2 decimal places
        
        if position_ranks:
            consensus_position_rank = round(statistics.mean(position_ranks), 2)  # 2 decimal places
        
        if platform_adps:
            consensus_adp = round(statistics.mean(platform_adps), 2)
        
        # Create consensus record (temporarily store float averages)
        if consensus_overall_rank or consensus_position_rank:
            consensus_record = {
                "player_id": player_id,
                "platform_id": CONSENSUS_PLATFORM_ID,
                "overall_rank": consensus_overall_rank,
                "position_rank": consensus_position_rank,
                "platform_adp": consensus_adp,
                "season": 2025,
                "source_url": "consensus_calculation",
                "note": f"Consensus from {len(available_platforms)} platforms: {', '.join([PLATFORMS[pid] for pid in available_platforms])}",
                # Additional metadata
                "platforms_used": available_platforms,
                "overall_rank_values": overall_ranks,
                "position_rank_values": position_ranks,
                "platform_adp_values": platform_adps
            }
            consensus_data.append(consensus_record)
    
    print(f"✅ Calculated consensus for {len(consensus_data)} players")
    print(f"📊 Statistics:")
    print(f"   Total players processed: {stats['total_players']}")
    print(f"   Players with multiple platforms: {stats['players_with_multiple_platforms']}")
    print(f"   Single platform players: {stats['single_platform_players']}")
    
    print(f"\n📈 Platform combination frequency:")
    for combo, count in sorted(stats["platform_combinations"].items(), key=lambda x: len(x[0]), reverse=True):
        platform_names = [PLATFORMS[pid] for pid in combo]
        print(f"   {', '.join(platform_names)} ({len(combo)} platforms): {count} players")
    
    # Post-process: convert averages to whole-number ranks by ordered position
    # Overall rank: sort by averaged overall_rank asc and assign 1..N
    with_overall = [r for r in consensus_data if r.get("overall_rank") is not None]
    without_overall = [r for r in consensus_data if r.get("overall_rank") is None]
    with_overall.sort(key=lambda r: r["overall_rank"])
    for idx, rec in enumerate(with_overall, start=1):
        rec["overall_rank"] = idx

    # Position rank: sort by averaged position_rank asc and assign 1..K (no per-position grouping available)
    with_pos = [r for r in consensus_data if r.get("position_rank") is not None]
    with_pos.sort(key=lambda r: r["position_rank"])
    for idx, rec in enumerate(with_pos, start=1):
        rec["position_rank"] = idx

    # Combine back (order doesn't matter for insertion)
    return with_overall + without_overall

def insert_consensus_data(consensus_data, batch_size=50):
    """
    Insert consensus records into the adp_values table
    """
    if not consensus_data:
        print("⚠️ No consensus data to insert")
        return {"success": True, "total_inserted": 0}
    
    try:
        print(f"\n💾 Inserting {len(consensus_data)} consensus records...")
        
        # Prepare records for database insertion (remove metadata fields)
        db_records = []
        for record in consensus_data:
            db_record = {
                "player_id": record["player_id"],
                "platform_id": record["platform_id"],
                "overall_rank": record["overall_rank"],
                "position_rank": record["position_rank"],
                "platform_adp": record["platform_adp"],
                "season": record["season"],
                "source_url": record["source_url"],
                "note": record["note"]
            }
            db_records.append(db_record)
        
        total_inserted = 0
        
        # Insert in batches
        for i in range(0, len(db_records), batch_size):
            batch = db_records[i:i + batch_size]
            batch_num = (i // batch_size) + 1
            total_batches = (len(db_records) + batch_size - 1) // batch_size
            
            print(f"   📦 Inserting batch {batch_num}/{total_batches} ({len(batch)} records)...")
            
            response = supabase.table('adp_values').insert(batch).execute()
            
            if response.data:
                batch_inserted = len(response.data)
                total_inserted += batch_inserted
                print(f"   ✅ Batch {batch_num} completed: {batch_inserted} records inserted")
            else:
                print(f"   ⚠️ Batch {batch_num} returned no data (might still be successful)")
                total_inserted += len(batch)
        
        print(f"\n✅ Consensus data insertion completed!")
        print(f"   📊 Total records inserted: {total_inserted}")
        print(f"   🏷️ Platform ID: {CONSENSUS_PLATFORM_ID} (Consensus)")
        
        return {
            "success": True,
            "total_inserted": total_inserted,
            "batch_size": batch_size,
            "total_batches": (len(db_records) + batch_size - 1) // batch_size
        }
        
    except Exception as e:
        print(f"❌ Error inserting consensus data: {e}")
        return {
            "success": False,
            "error": str(e),
            "total_attempted": len(consensus_data)
        }

def show_sample_results(consensus_data, limit=10):
    """
    Display sample consensus results for verification
    """
    if not consensus_data:
        print("⚠️ No consensus data to display")
        return
    
    print(f"\n📋 Sample consensus results (showing top {limit}):")
    print("-" * 80)
    
    # Sort by overall rank for display
    sorted_data = sorted(
        [record for record in consensus_data if record.get('overall_rank')], 
        key=lambda x: x['overall_rank']
    )
    
    for i, record in enumerate(sorted_data[:limit]):
        platforms_used = record.get('platforms_used', [])
        platform_names = [PLATFORMS[pid] for pid in platforms_used]
        
        print(f"{i+1:2d}. Rank {record['overall_rank']:3d} | Pos Rank {record['position_rank'] or 'N/A':3s} | "
              f"ADP {record['platform_adp'] or 'N/A':6s} | {len(platforms_used)} platforms ({', '.join(platform_names)})")
        
        # Show individual platform values for transparency
        if record.get('overall_rank_values'):
            print(f"      Overall ranks: {record['overall_rank_values']}")
        if record.get('position_rank_values'):
            print(f"      Position ranks: {record['position_rank_values']}")
        print()

def main():
    """
    Main function to create consensus ADP data
    """
    print("🏈 Fantasy Football Consensus ADP Calculator")
    print("=" * 60)
    print(f"📊 Creating consensus from platforms: {', '.join([f'{name} ({id})' for id, name in PLATFORMS.items()])}")
    print(f"🎯 Target consensus platform ID: {CONSENSUS_PLATFORM_ID}")
    print()
    
    # Step 1: Fetch latest data
    player_platform_data = fetch_latest_adp_data()
    
    if not player_platform_data:
        print("❌ No data to process. Make sure ADP data has been scraped today.")
        return
    
    # Step 2: Calculate consensus
    consensus_data = calculate_consensus_rankings(player_platform_data)
    
    if not consensus_data:
        print("❌ No consensus data calculated.")
        return
    
    # Step 3: Show sample results
    show_sample_results(consensus_data)
    
    # Step 4: Insert into database
    insertion_result = insert_consensus_data(consensus_data)
    
    if insertion_result["success"]:
        print(f"\n🎉 SUCCESS! Created consensus ADP for {insertion_result['total_inserted']} players")
        print(f"💾 All records saved with platform_id = {CONSENSUS_PLATFORM_ID}")
        print(f"📅 Run this script daily after all platform scrapers complete")
    else:
        print(f"\n❌ FAILED! Error: {insertion_result.get('error', 'Unknown error')}")

if __name__ == "__main__":
    main()