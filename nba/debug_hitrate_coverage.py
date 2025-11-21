#!/usr/bin/env python3
"""
Debug script to analyze Redis hitrate and Props Discovery index keys.

This helps identify:
- Why some markets might be missing from the hitrate data
- Whether Props Discovery index keys are being populated correctly
- Market coverage and book distribution

Usage:
    python nba/debug_hitrate_coverage.py
    python nba/debug_hitrate_coverage.py --player "Giannis Antetokounmpo"
    python nba/debug_hitrate_coverage.py --compare-old  # Compare v2 vs old props:hitrate
    python nba/debug_hitrate_coverage.py --raw-markets  # Show raw market names from granular keys
    python nba/debug_hitrate_coverage.py --indexes      # Analyze Props Discovery index keys (NEW)
    python nba/debug_hitrate_coverage.py --all          # Run all analyses
"""

import os
import sys
import json
import argparse
from collections import defaultdict
from datetime import datetime

import redis
from dotenv import load_dotenv
from loguru import logger

# Load environment
load_dotenv("/opt/oddsmash/.env", override=False)
load_dotenv(".env", override=True)

# Expected markets (matching MARKET_TO_COLUMN in calculate_hit_rates_optimized.py)
EXPECTED_MARKETS = {
    "player_points", "player_rebounds", "player_assists", "player_threes_made",
    "player_blocks", "player_steals", "player_turnovers",
    "player_points_rebounds_assists", "player_points_rebounds", "player_points_assists",
    "player_rebounds_assists", "player_blocks_steals",
    # Short names (backwards compatibility)
    "player_pra", "player_pr", "player_pa", "player_ra", "player_bs",
}


def get_redis_client() -> redis.Redis:
    upstash_url = os.getenv("UPSTASH_REDIS_REST_URL", "")
    upstash_token = os.getenv("UPSTASH_REDIS_REST_TOKEN", "")
    
    if not upstash_url or not upstash_token:
        raise RuntimeError("UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN required")
    
    host = upstash_url.replace("https://", "").replace("http://", "").split(":")[0]
    return redis.Redis(host=host, port=6379, password=upstash_token, ssl=True, decode_responses=True)


def analyze_hitrate_coverage(player_filter: str = None):
    """
    Compare granular odds keys with hitrate:nba:v2 to find discrepancies.
    """
    r = get_redis_client()
    
    logger.info("=" * 70)
    logger.info("HITRATE COVERAGE ANALYSIS")
    logger.info("=" * 70)
    
    # =====================================================
    # STEP 1: Analyze hitrate:nba:v2 key
    # =====================================================
    logger.info("\n📊 Step 1: Analyzing hitrate:nba:v2...")
    
    hitrate_data = r.hgetall("hitrate:nba:v2")
    logger.info(f"   Total hitrate entries: {len(hitrate_data)}")
    
    # Parse hitrate entries
    hitrate_by_player = defaultdict(dict)  # player -> {market -> entry}
    hitrate_markets = defaultdict(int)
    hitrate_events = set()
    
    for stable_key, json_str in hitrate_data.items():
        try:
            entry = json.loads(json_str)
            player = entry.get("player", "unknown")
            market = entry.get("mkt", "unknown")
            event_id = entry.get("eid", "")
            
            hitrate_markets[market] += 1
            hitrate_events.add(event_id)
            
            if player_filter is None or player_filter.lower() in player.lower():
                hitrate_by_player[player][market] = {
                    "stable_key": stable_key,
                    "primary_ln": entry.get("primary_ln"),
                    "lines_count": len(entry.get("lines", [])),
                    "event_id": event_id,
                }
        except json.JSONDecodeError:
            pass
    
    logger.info(f"   Unique players in hitrate: {len(hitrate_by_player)}")
    logger.info(f"   Unique events: {len(hitrate_events)}")
    
    logger.info("\n   Markets in hitrate:nba:v2:")
    for market, count in sorted(hitrate_markets.items(), key=lambda x: -x[1]):
        logger.info(f"      {market}: {count}")
    
    # =====================================================
    # STEP 2: Analyze granular odds keys
    # =====================================================
    logger.info("\n📊 Step 2: Analyzing granular odds:nba:* keys...")
    
    # Scan for all odds:nba: keys
    odds_keys = []
    cursor = 0
    while True:
        cursor, keys = r.scan(cursor=cursor, match="odds:nba:*", count=1000)
        odds_keys.extend(keys)
        if cursor == 0:
            break
    
    logger.info(f"   Total granular odds keys: {len(odds_keys)}")
    
    # Parse odds keys to extract (event_id, market, book)
    # Format: odds:nba:{event_id}:{market}:{book}
    odds_by_player = defaultdict(lambda: defaultdict(set))  # player -> market -> {books}
    odds_markets = defaultdict(int)
    odds_books = defaultdict(int)
    
    PLAYER_PROP_MARKETS = {
        "player_points", "player_rebounds", "player_assists", "player_threes_made",
        "player_steals", "player_blocks", "player_turnovers",
        "player_points_rebounds_assists", "player_points_rebounds", "player_points_assists",
        "player_rebounds_assists", "player_blocks_steals",
        "player_double_double", "player_triple_double",
    }
    
    for key in odds_keys:
        try:
            parts = key.split(":")
            if len(parts) >= 5:
                event_id = parts[2]
                market = parts[3]
                book = parts[4]
                
                if market not in PLAYER_PROP_MARKETS:
                    continue
                
                odds_markets[market] += 1
                odds_books[book] += 1
                
                # Fetch key data to get player names
                key_data = r.get(key)
                if key_data:
                    selections = json.loads(key_data)
                    for sel_key, sel_data in selections.items():
                        player = sel_data.get("player", "")
                        if player and player not in ("game_total", market):
                            if player_filter is None or player_filter.lower() in player.lower():
                                odds_by_player[player][market].add(book)
        except Exception as e:
            pass
    
    logger.info(f"   Unique players in odds keys: {len(odds_by_player)}")
    
    logger.info("\n   Player prop markets in odds keys:")
    for market, count in sorted(odds_markets.items(), key=lambda x: -x[1]):
        logger.info(f"      {market}: {count}")
    
    logger.info("\n   Books in odds keys:")
    for book, count in sorted(odds_books.items(), key=lambda x: -x[1]):
        logger.info(f"      {book}: {count}")
    
    # =====================================================
    # STEP 3: Compare and find discrepancies
    # =====================================================
    logger.info("\n📊 Step 3: Finding discrepancies...")
    
    all_players = set(odds_by_player.keys()) | set(hitrate_by_player.keys())
    
    players_in_odds_only = set(odds_by_player.keys()) - set(hitrate_by_player.keys())
    players_in_hitrate_only = set(hitrate_by_player.keys()) - set(odds_by_player.keys())
    players_in_both = set(odds_by_player.keys()) & set(hitrate_by_player.keys())
    
    logger.info(f"   Players in BOTH: {len(players_in_both)}")
    logger.info(f"   Players in odds ONLY: {len(players_in_odds_only)}")
    logger.info(f"   Players in hitrate ONLY: {len(players_in_hitrate_only)}")
    
    # Find missing markets per player
    logger.info("\n🔍 Step 4: Finding missing markets per player...")
    
    missing_count = 0
    players_with_missing = []
    
    for player in sorted(players_in_both)[:50]:  # Limit to first 50 for readability
        odds_markets_for_player = set(odds_by_player[player].keys())
        hitrate_markets_for_player = set(hitrate_by_player[player].keys())
        
        missing_markets = odds_markets_for_player - hitrate_markets_for_player
        extra_markets = hitrate_markets_for_player - odds_markets_for_player
        
        if missing_markets:
            players_with_missing.append({
                "player": player,
                "in_odds": odds_markets_for_player,
                "in_hitrate": hitrate_markets_for_player,
                "missing": missing_markets,
            })
            missing_count += len(missing_markets)
    
    if players_with_missing:
        logger.warning(f"\n⚠️ Found {len(players_with_missing)} players with missing markets:")
        for p in players_with_missing[:20]:
            logger.warning(f"   {p['player']}:")
            logger.warning(f"      In odds:    {p['in_odds']}")
            logger.warning(f"      In hitrate: {p['in_hitrate']}")
            logger.warning(f"      MISSING:    {p['missing']}")
    else:
        logger.info("   ✅ No missing markets found!")
    
    # =====================================================
    # STEP 5: Specific player deep dive (if filter provided)
    # =====================================================
    if player_filter:
        logger.info(f"\n📊 Step 5: Deep dive for '{player_filter}'...")
        
        for player, markets in hitrate_by_player.items():
            if player_filter.lower() in player.lower():
                logger.info(f"\n   {player}:")
                logger.info(f"   Hitrate markets: {list(markets.keys())}")
                for mkt, info in markets.items():
                    logger.info(f"      {mkt}: line={info['primary_ln']}, lines_count={info['lines_count']}")
                
                if player in odds_by_player:
                    logger.info(f"   Odds markets: {list(odds_by_player[player].keys())}")
                    for mkt, books in odds_by_player[player].items():
                        logger.info(f"      {mkt}: books={books}")
    
    # =====================================================
    # SUMMARY
    # =====================================================
    logger.info("\n" + "=" * 70)
    logger.info("SUMMARY")
    logger.info("=" * 70)
    logger.info(f"Hitrate entries: {len(hitrate_data)}")
    logger.info(f"Granular odds keys: {len(odds_keys)}")
    logger.info(f"Players with missing markets: {len(players_with_missing)}")
    logger.info(f"Total missing market entries: {missing_count}")
    
    return {
        "hitrate_entries": len(hitrate_data),
        "odds_keys": len(odds_keys),
        "players_with_missing": len(players_with_missing),
        "missing_entries": missing_count,
    }


def compare_old_vs_new_hitrate(r: redis.Redis):
    """
    Compare the old props:nba:hitrate key vs new hitrate:nba:v2 key.
    """
    logger.info("\n" + "=" * 70)
    logger.info("COMPARING OLD vs NEW HITRATE KEYS")
    logger.info("=" * 70)
    
    # Try different possible old key names
    old_key_names = ["props:nba:hitrate", "props:hitrate", "hitrate:nba"]
    old_data = {}
    old_key_used = None
    
    for key_name in old_key_names:
        try:
            data = r.hgetall(key_name)
            if data:
                old_data = data
                old_key_used = key_name
                break
        except:
            pass
    
    new_data = r.hgetall("hitrate:nba:v2")
    
    logger.info(f"\n📊 Old key ({old_key_used or 'NOT FOUND'}): {len(old_data)} entries")
    logger.info(f"📊 New key (hitrate:nba:v2): {len(new_data)} entries")
    
    if not old_data:
        logger.warning("⚠️ No old hitrate key found - nothing to compare")
        return
    
    # Analyze markets in each
    old_markets = defaultdict(int)
    old_players = set()
    for json_str in old_data.values():
        try:
            entry = json.loads(json_str)
            old_markets[entry.get("mkt", "unknown")] += 1
            old_players.add(entry.get("player", "unknown"))
        except:
            pass
    
    new_markets = defaultdict(int)
    new_players = set()
    for json_str in new_data.values():
        try:
            entry = json.loads(json_str)
            new_markets[entry.get("mkt", "unknown")] += 1
            new_players.add(entry.get("player", "unknown"))
        except:
            pass
    
    logger.info(f"\n📋 OLD key markets ({old_key_used}):")
    for mkt, count in sorted(old_markets.items(), key=lambda x: -x[1]):
        in_new = "✅" if mkt in new_markets else "❌ MISSING"
        new_count = new_markets.get(mkt, 0)
        diff = new_count - count
        diff_str = f" ({diff:+d})" if diff != 0 else ""
        logger.info(f"   {mkt}: {count} → {new_count}{diff_str} {in_new}")
    
    logger.info(f"\n📋 NEW key markets (hitrate:nba:v2):")
    for mkt, count in sorted(new_markets.items(), key=lambda x: -x[1]):
        in_old = "✅" if mkt in old_markets else "🆕 NEW"
        logger.info(f"   {mkt}: {count} {in_old}")
    
    # Markets missing in new
    missing_markets = set(old_markets.keys()) - set(new_markets.keys())
    if missing_markets:
        logger.warning(f"\n⚠️ Markets in OLD but not in NEW: {missing_markets}")
    
    # Players comparison
    logger.info(f"\n👤 Players: OLD={len(old_players)}, NEW={len(new_players)}")
    
    players_in_old_only = old_players - new_players
    if players_in_old_only:
        logger.warning(f"⚠️ Players in OLD but not NEW: {len(players_in_old_only)}")
        for p in list(players_in_old_only)[:10]:
            logger.warning(f"   - {p}")


def analyze_raw_markets_from_granular_keys(r: redis.Redis, sample_limit: int = 50):
    """
    Analyze raw market names from granular odds:nba:* keys.
    This shows what market names the SSE consumer is receiving BEFORE mapping.
    """
    logger.info("\n" + "=" * 70)
    logger.info("RAW MARKET NAMES FROM GRANULAR KEYS")
    logger.info("=" * 70)
    
    # Get all odds:nba:* keys
    odds_keys = []
    cursor = 0
    while True:
        cursor, keys = r.scan(cursor=cursor, match="odds:nba:*", count=1000)
        odds_keys.extend(keys)
        if cursor == 0:
            break
    
    logger.info(f"📊 Total granular odds keys: {len(odds_keys)}")
    
    # Extract raw market names from key structure
    # Format: odds:nba:{event_id}:{market}:{book}
    raw_markets = defaultdict(int)
    market_to_books = defaultdict(set)
    
    for key in odds_keys:
        parts = key.split(":")
        if len(parts) >= 5:
            market = parts[3]
            book = parts[4]
            raw_markets[market] += 1
            market_to_books[market].add(book)
    
    logger.info(f"\n📋 Raw markets found in granular keys:")
    for mkt, count in sorted(raw_markets.items(), key=lambda x: -x[1]):
        in_expected = "✅" if mkt in EXPECTED_MARKETS else "⚠️ NOT MAPPED"
        books = market_to_books[mkt]
        logger.info(f"   {mkt}: {count} keys ({len(books)} books) {in_expected}")
    
    # Show sample of each market type
    logger.info(f"\n📝 Sample keys by market (first {sample_limit} markets):")
    shown = 0
    for mkt in sorted(raw_markets.keys()):
        if shown >= sample_limit:
            break
        # Find a sample key for this market
        sample_key = None
        for key in odds_keys:
            if f":{mkt}:" in key:
                sample_key = key
                break
        if sample_key:
            logger.info(f"   {mkt}: {sample_key}")
            shown += 1
    
    # Check which expected markets are missing
    missing_expected = EXPECTED_MARKETS - set(raw_markets.keys())
    if missing_expected:
        logger.warning(f"\n⚠️ Expected markets NOT found in granular keys: {missing_expected}")


def compare_market_names(r: redis.Redis):
    """
    Compare market names in granular keys vs hitrate key to find mapping mismatches.
    """
    logger.info("\n" + "=" * 70)
    logger.info("MARKET NAME COMPARISON: Granular vs Hitrate")
    logger.info("=" * 70)
    
    # Get markets from granular keys
    odds_keys = []
    cursor = 0
    while True:
        cursor, keys = r.scan(cursor=cursor, match="odds:nba:*", count=1000)
        odds_keys.extend(keys)
        if cursor == 0:
            break
    
    granular_markets = defaultdict(int)
    for key in odds_keys:
        parts = key.split(":")
        if len(parts) >= 5:
            market = parts[3]
            granular_markets[market] += 1
    
    # Get markets from hitrate key
    hitrate_data = r.hgetall("hitrate:nba:v2")
    hitrate_markets = defaultdict(int)
    for json_str in hitrate_data.values():
        try:
            entry = json.loads(json_str)
            hitrate_markets[entry.get("mkt", "unknown")] += 1
        except:
            pass
    
    logger.info(f"\n📊 Granular keys have {len(granular_markets)} unique markets")
    logger.info(f"📊 Hitrate has {len(hitrate_markets)} unique markets")
    
    # Player prop markets we care about
    player_prop_markets = {m for m in granular_markets.keys() if m.startswith("player_")}
    hitrate_player_markets = {m for m in hitrate_markets.keys() if m.startswith("player_")}
    
    logger.info(f"\n📋 Player prop markets:")
    logger.info(f"   In granular: {len(player_prop_markets)}")
    logger.info(f"   In hitrate: {len(hitrate_player_markets)}")
    
    # Find mismatches
    in_granular_only = player_prop_markets - hitrate_player_markets
    in_hitrate_only = hitrate_player_markets - player_prop_markets
    
    if in_granular_only:
        logger.warning(f"\n⚠️ Markets in GRANULAR but NOT in HITRATE:")
        for mkt in sorted(in_granular_only):
            count = granular_markets[mkt]
            in_expected = "✅ EXPECTED" if mkt in EXPECTED_MARKETS else "⚠️ UNKNOWN"
            logger.warning(f"   {mkt}: {count} keys {in_expected}")
    
    if in_hitrate_only:
        logger.warning(f"\n⚠️ Markets in HITRATE but NOT in GRANULAR:")
        for mkt in sorted(in_hitrate_only):
            count = hitrate_markets[mkt]
            logger.warning(f"   {mkt}: {count} entries")
    
    # Show all player prop markets side by side
    all_player_markets = player_prop_markets | hitrate_player_markets
    logger.info(f"\n📋 All player prop markets comparison:")
    logger.info(f"   {'Market':<40} {'Granular':>10} {'Hitrate':>10} {'Status'}")
    logger.info(f"   {'-'*40} {'-'*10} {'-'*10} {'-'*10}")
    
    for mkt in sorted(all_player_markets):
        g_count = granular_markets.get(mkt, 0)
        h_count = hitrate_markets.get(mkt, 0)
        
        if g_count > 0 and h_count == 0:
            status = "❌ MISSING"
        elif g_count == 0 and h_count > 0:
            status = "⚠️ ORPHAN"
        elif g_count > 0 and h_count > 0:
            ratio = h_count / g_count if g_count else 0
            if ratio < 0.5:
                status = f"⚠️ LOW ({ratio:.1%})"
            else:
                status = "✅ OK"
        else:
            status = "?"
        
        logger.info(f"   {mkt:<40} {g_count:>10} {h_count:>10} {status}")


def deep_dive_player(r: redis.Redis, player_name: str):
    """
    Deep dive into a specific player's data across all Redis keys.
    """
    logger.info(f"\n" + "=" * 70)
    logger.info(f"DEEP DIVE: {player_name}")
    logger.info("=" * 70)
    
    player_lower = player_name.lower()
    
    # 1. Check hitrate:nba:v2
    logger.info("\n📊 hitrate:nba:v2 entries:")
    hitrate_data = r.hgetall("hitrate:nba:v2")
    found_in_hitrate = []
    for stable_key, json_str in hitrate_data.items():
        try:
            entry = json.loads(json_str)
            if player_lower in entry.get("player", "").lower():
                found_in_hitrate.append({
                    "stable_key": stable_key,
                    "market": entry.get("mkt"),
                    "primary_ln": entry.get("primary_ln"),
                    "lines_count": len(entry.get("lines", [])),
                    "event_id": entry.get("eid"),
                    "team": entry.get("team"),
                })
        except:
            pass
    
    if found_in_hitrate:
        hitrate_markets = set()
        for entry in found_in_hitrate:
            hitrate_markets.add(entry["market"])
            logger.info(f"   {entry['market']}: line={entry['primary_ln']}, lines={entry['lines_count']}, event={entry['event_id'][:20]}...")
        logger.info(f"   ✅ Markets in hitrate: {sorted(hitrate_markets)}")
    else:
        logger.warning(f"   ❌ Not found in hitrate:nba:v2")
    
    # 2. Check granular odds keys
    logger.info("\n📊 Granular odds:nba:* entries:")
    odds_keys = []
    cursor = 0
    while True:
        cursor, keys = r.scan(cursor=cursor, match="odds:nba:*", count=1000)
        odds_keys.extend(keys)
        if cursor == 0:
            break
    
    found_in_odds = defaultdict(lambda: defaultdict(set))  # market -> book -> lines
    for key in odds_keys:
        try:
            data = r.get(key)
            if data:
                selections = json.loads(data)
                for sel_key, sel_data in selections.items():
                    if player_lower in sel_data.get("player", "").lower():
                        parts = key.split(":")
                        if len(parts) >= 5:
                            market = parts[3]
                            book = parts[4]
                            line = sel_data.get("line")
                            found_in_odds[market][book].add(line)
        except:
            pass
    
    if found_in_odds:
        for market, books_data in sorted(found_in_odds.items()):
            books_list = list(books_data.keys())
            all_lines = set()
            for lines in books_data.values():
                all_lines.update(lines)
            logger.info(f"   {market}: {len(books_list)} books, lines={sorted(all_lines)[:5]}...")
        logger.info(f"   ✅ Markets in granular odds: {sorted(found_in_odds.keys())}")
    else:
        logger.warning(f"   ❌ Not found in granular odds keys")
    
    # 3. Compare
    if found_in_hitrate and found_in_odds:
        hitrate_markets = set(e["market"] for e in found_in_hitrate)
        odds_markets = set(found_in_odds.keys())
        
        missing = odds_markets - hitrate_markets
        if missing:
            logger.warning(f"\n⚠️ Markets in ODDS but not HITRATE: {missing}")
        else:
            logger.info(f"\n✅ All odds markets are in hitrate")


def analyze_props_discovery_indexes(r: redis.Redis):
    """
    Analyze the new Props Discovery index keys.
    
    Checks:
    - primaryline:nba:* keys (canonical line per player/market)
    - bestodds:nba:* keys (best price snapshots)
    - oddsidx:nba:* keys (book index sets)
    """
    logger.info("\n" + "=" * 70)
    logger.info("PROPS DISCOVERY INDEX KEYS ANALYSIS")
    logger.info("=" * 70)
    
    # ===== 1. Analyze primaryline keys =====
    logger.info("\n📍 1. Analyzing primaryline:nba:* keys...")
    
    primaryline_keys = []
    cursor = 0
    while True:
        cursor, keys = r.scan(cursor=cursor, match="primaryline:nba:*", count=1000)
        primaryline_keys.extend(keys)
        if cursor == 0:
            break
    
    logger.info(f"   Total primaryline keys: {len(primaryline_keys)}")
    
    if primaryline_keys:
        # Sample some keys
        sample_values = r.mget(primaryline_keys[:10])
        pl_markets = defaultdict(int)
        pl_books = defaultdict(int)
        
        for key, value in zip(primaryline_keys, r.mget(primaryline_keys)):
            if value:
                try:
                    data = json.loads(value)
                    parts = key.split(":")
                    if len(parts) >= 4:
                        market = parts[3]
                        pl_markets[market] += 1
                    pl_books[data.get("source_book", "unknown")] += 1
                except:
                    pass
        
        logger.info(f"\n   Markets in primaryline keys:")
        for mkt, count in sorted(pl_markets.items(), key=lambda x: -x[1]):
            logger.info(f"      {mkt}: {count}")
        
        logger.info(f"\n   Source books in primaryline keys:")
        for book, count in sorted(pl_books.items(), key=lambda x: -x[1]):
            logger.info(f"      {book}: {count}")
        
        # Show sample
        logger.info(f"\n   Sample primaryline entry:")
        for key, value in zip(primaryline_keys[:3], sample_values[:3]):
            if value:
                logger.info(f"      Key: {key}")
                logger.info(f"      Value: {value[:200]}...")
    
    # ===== 2. Analyze bestodds keys =====
    logger.info("\n📈 2. Analyzing bestodds:nba:* keys...")
    
    bestodds_keys = []
    cursor = 0
    while True:
        cursor, keys = r.scan(cursor=cursor, match="bestodds:nba:*", count=1000)
        bestodds_keys.extend(keys)
        if cursor == 0:
            break
    
    logger.info(f"   Total bestodds keys: {len(bestodds_keys)}")
    
    if bestodds_keys:
        sample_values = r.mget(bestodds_keys[:10])
        bo_markets = defaultdict(int)
        bo_books = defaultdict(int)
        
        for key, value in zip(bestodds_keys, r.mget(bestodds_keys)):
            if value:
                try:
                    data = json.loads(value)
                    parts = key.split(":")
                    if len(parts) >= 4:
                        market = parts[3]
                        bo_markets[market] += 1
                    bo_books[data.get("best_book", "unknown")] += 1
                except:
                    pass
        
        logger.info(f"\n   Markets in bestodds keys:")
        for mkt, count in sorted(bo_markets.items(), key=lambda x: -x[1]):
            logger.info(f"      {mkt}: {count}")
        
        logger.info(f"\n   Best books distribution:")
        for book, count in sorted(bo_books.items(), key=lambda x: -x[1]):
            logger.info(f"      {book}: {count}")
    
    # ===== 3. Analyze oddsidx keys =====
    logger.info("\n🔍 3. Analyzing oddsidx:nba:* keys...")
    
    oddsidx_keys = []
    cursor = 0
    while True:
        cursor, keys = r.scan(cursor=cursor, match="oddsidx:nba:*", count=1000)
        oddsidx_keys.extend(keys)
        if cursor == 0:
            break
    
    logger.info(f"   Total oddsidx keys: {len(oddsidx_keys)}")
    
    if oddsidx_keys:
        # Sample some sets
        idx_markets = defaultdict(int)
        book_counts = []
        
        for key in oddsidx_keys[:100]:
            parts = key.split(":")
            if len(parts) >= 4:
                market = parts[3]
                idx_markets[market] += 1
            
            # Get set size
            size = r.scard(key)
            if size:
                book_counts.append(size)
        
        logger.info(f"\n   Markets in oddsidx keys (sampled):")
        for mkt, count in sorted(idx_markets.items(), key=lambda x: -x[1]):
            logger.info(f"      {mkt}: {count}")
        
        if book_counts:
            avg_books = sum(book_counts) / len(book_counts)
            logger.info(f"\n   Average books per selection: {avg_books:.1f}")
            logger.info(f"   Min books: {min(book_counts)}, Max books: {max(book_counts)}")
        
        # Sample one oddsidx entry
        sample_key = oddsidx_keys[0]
        sample_books = r.smembers(sample_key)
        logger.info(f"\n   Sample oddsidx entry:")
        logger.info(f"      Key: {sample_key}")
        logger.info(f"      Books: {sample_books}")
    
    # ===== Summary =====
    logger.info("\n" + "=" * 70)
    logger.info("PROPS DISCOVERY INDEX SUMMARY")
    logger.info("=" * 70)
    logger.info(f"   primaryline keys: {len(primaryline_keys)}")
    logger.info(f"   bestodds keys: {len(bestodds_keys)}")
    logger.info(f"   oddsidx keys: {len(oddsidx_keys)}")
    
    if len(primaryline_keys) == 0:
        logger.warning("\n⚠️  No primaryline keys found! SSE consumer may not be writing indexes yet.")
    else:
        logger.info("\n✅ Props Discovery indexes are being populated!")


def main():
    parser = argparse.ArgumentParser(description="Debug hitrate coverage")
    parser.add_argument("--player", type=str, help="Filter by player name / deep dive")
    parser.add_argument("--compare-old", action="store_true", help="Compare v2 vs old props:hitrate")
    parser.add_argument("--raw-markets", action="store_true", help="Show raw market names from granular keys")
    parser.add_argument("--compare-markets", action="store_true", help="Compare market names in granular vs hitrate")
    parser.add_argument("--indexes", action="store_true", help="Analyze Props Discovery index keys (NEW)")
    parser.add_argument("--all", action="store_true", help="Run all analyses")
    parser.add_argument("--log-level", default="INFO", help="Log level")
    args = parser.parse_args()
    
    # Configure logging
    logger.remove()
    logger.add(sys.stderr, level=args.log_level.upper())
    
    try:
        r = get_redis_client()
        
        if args.all:
            # Run all analyses
            analyze_hitrate_coverage(None)
            compare_market_names(r)
            analyze_raw_markets_from_granular_keys(r)
            compare_old_vs_new_hitrate(r)
            analyze_props_discovery_indexes(r)
        elif args.indexes:
            analyze_props_discovery_indexes(r)
        elif args.compare_old:
            compare_old_vs_new_hitrate(r)
        elif args.raw_markets:
            analyze_raw_markets_from_granular_keys(r)
        elif args.compare_markets:
            compare_market_names(r)
        elif args.player:
            deep_dive_player(r, args.player)
        else:
            # Default: full coverage analysis
            analyze_hitrate_coverage(args.player)
            
    except Exception as e:
        logger.exception(f"Error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
