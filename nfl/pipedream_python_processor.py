import os
from supabase import create_client
from datetime import datetime

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

def handler(pd):
    try:
        # Access Puppeteer step output using dot notation in Python
        puppeteer_output = pd.steps.puppeteer.get("$return_value", {})
        
        # Debug: Print the structure to understand what we received
        print("🔍 Puppeteer output structure:")
        print(f"   Keys available: {list(puppeteer_output.keys())}")
        print(f"   Success: {puppeteer_output.get('success', 'unknown')}")
        
        # Check if the scraping was successful
        if not puppeteer_output.get("success", False):
            print("❌ Puppeteer step failed")
            return {
                "success": False,
                "error": "Puppeteer step failed",
                "puppeteer_error": puppeteer_output.get("error", "Unknown error")
            }
        
        # Extract the actual player data
        raw_data = puppeteer_output.get("data", [])
        
        if not raw_data:
            print("⚠️ No data found in Puppeteer output")
            return {
                "success": False,
                "error": "No data found in Puppeteer output",
                "available_keys": list(puppeteer_output.keys())
            }
        
        print(f"✅ Received {len(raw_data)} records from Puppeteer step.")
        
        # Process the data
        processed_records = []
        
        for i, player in enumerate(raw_data):
            try:
                # Extract and validate player data
                processed_player = {
                    "full_name": player.get("full_name", ""),
                    "overall_rank": player.get("overall_rank", 0),
                    "position_rank": player.get("position_rank", 0),
                    "position": player.get("Position", ""),  # Note: Capital P from scraper
                    "team": player.get("Team", ""),         # Note: Capital T from scraper
                    "platform_id": player.get("platform_id", 3),
                    "season": player.get("season", 2025),
                    "source_url": player.get("source_url", ""),
                    "note": player.get("note", ""),
                    "scraped_at": player.get("scraped_at", datetime.utcnow().isoformat())
                }
                
                # Validate required fields
                if processed_player["full_name"] and processed_player["overall_rank"]:
                    processed_records.append(processed_player)
                else:
                    print(f"⚠️ Skipping invalid record {i}: missing name or rank")
                    
            except Exception as e:
                print(f"❌ Error processing record {i}: {e}")
                continue
        
        print(f"📊 Successfully processed {len(processed_records)} valid records")
        
        # Show sample data
        print("📋 Sample processed data:")
        for i, player in enumerate(processed_records[:3]):
            print(f"   {i+1}. {player['full_name']} ({player['position']}{player['position_rank']}) - {player['team']} - Overall: {player['overall_rank']}")
        
        # Get summary data if available
        summary = puppeteer_output.get("summary", {})
        
        return {
            "success": True,
            "total_records": len(processed_records),
            "processed_data": processed_records,
            "sample": processed_records[:5],  # First 5 for verification
            "summary": {
                "scraped_count": len(raw_data),
                "processed_count": len(processed_records),
                "scraping_summary": summary,
                "processed_at": datetime.utcnow().isoformat()
            }
        }
        
    except (KeyError, AttributeError) as e:
        print(f"❌ Error accessing step data: {e}")
        
        try:
            available_steps = [attr for attr in dir(pd.steps) if not attr.startswith('_')]
            print("🔍 Available steps:", available_steps)
        except Exception:
            print("🔍 Could not list available steps")
        
        return {
            "success": False,
            "error": f"Error accessing steps: {e}",
            "debug_info": "Check that the previous step is named 'puppeteer' and returned data successfully"
        }
        
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        return {
            "success": False,
            "error": f"Unexpected error: {e}",
            "error_type": type(e).__name__
        }

# Alternative handler if you're using the complete workflow component
def handler_for_complete_workflow(pd):
    try:
        # If using the complete workflow component that does everything in one step
        workflow_output = pd.steps.complete_adp_workflow.get("$return_value", {})
        
        print("🔍 Complete workflow output:")
        print(f"   Success: {workflow_output.get('success', 'unknown')}")
        
        if not workflow_output.get("success", False):
            return {
                "success": False,
                "error": "Complete workflow failed",
                "details": workflow_output.get("error", "Unknown error")
            }
        
        # If using complete workflow, data is already processed and in database
        matched_players = workflow_output.get("matched_players", [])
        summary = workflow_output.get("summary", {})
        
        print(f"✅ Complete workflow processed {len(matched_players)} players")
        print(f"📊 Match rate: {summary.get('matching', {}).get('match_rate', 'unknown')}")
        
        return {
            "success": True,
            "message": "Data already processed and loaded to database by complete workflow",
            "summary": summary,
            "matched_count": len(matched_players),
            "sample_matched": matched_players[:5] if matched_players else []
        }
        
    except Exception as e:
        return {
            "success": False,
            "error": f"Error processing complete workflow output: {e}"
        }

# You can choose which handler to use based on your component setup:
# - Use `handler` if you're using the basic scraper component
# - Use `handler_for_complete_workflow` if you're using the all-in-one component