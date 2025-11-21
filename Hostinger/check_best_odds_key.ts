import { Redis } from '@upstash/redis'

const redis = new Redis({
  url: 'https://finer-basilisk-19142.upstash.io',
  token: 'AUrGAAIjcDFjOGUyMWUxOTA3NDY0NzAwOTFiMGU3OWMzYzVjN2QyMHAxMA',
})

async function checkBestOddsKey(key: string) {
  console.log('🔍 Tracing best odds key through the system...\n')
  console.log(`Key: ${key}\n`)
  
  // Parse the key
  const parts = key.split(':')
  if (parts.length !== 5) {
    console.log('❌ Invalid key format! Expected: eid:ent:mkt:ln:side')
    return
  }
  
  const [eid, ent, mkt, ln, side] = parts
  console.log('📋 Parsed key:')
  console.log(`   Event ID: ${eid}`)
  console.log(`   Entity: ${ent}`)
  console.log(`   Market: ${mkt}`)
  console.log(`   Line: ${ln}`)
  console.log(`   Side: ${side}`)
  
  // 1. Check props:nba:best_odds:rows HASH for this key
  console.log('\n' + '='.repeat(70))
  console.log('1️⃣  BEST ODDS DATA (props:nba:best_odds:rows)')
  console.log('='.repeat(70))
  
  const bestOddsData = await redis.hget('props:nba:best_odds:rows', key)
  
  if (!bestOddsData) {
    console.log('❌ Key NOT FOUND in props:nba:best_odds:rows')
    console.log('   This means it\'s in the index but not in the main hash (stale index?)')
    return
  }
  
  console.log('✅ Found in best_odds:rows!')
  
  const entry = JSON.parse(bestOddsData as string)
  console.log('\n📊 Best Odds Entry:')
  console.log(`   Player: ${entry.player_name || 'N/A'}`)
  console.log(`   Team: ${entry.team || 'N/A'}`)
  console.log(`   Best Book: ${entry.best_book}`)
  console.log(`   Best Price: ${entry.best_price}`)
  console.log(`   Avg Price: ${entry.avg_price}`)
  console.log(`   Price Improvement: ${entry.price_improvement}%`)
  console.log(`   Number of Books: ${entry.num_books}`)
  console.log(`   SID: ${entry.sid || 'N/A'}`)
  console.log(`   Scope: ${entry.scope}`)
  console.log(`   Last Updated: ${new Date(entry.last_updated).toLocaleString()}`)
  
  const sid = entry.sid
  
  if (!sid) {
    console.log('\n⚠️  No SID in entry (old worker format)')
    return
  }
  
  // 2. Check props:nba:rows:alt:{sid}
  console.log('\n' + '='.repeat(70))
  console.log('2️⃣  ALTERNATE LINES DATA (props:nba:rows:alt:{sid})')
  console.log('='.repeat(70))
  
  const altKey = `props:nba:rows:alt:${sid}`
  const altData = await redis.get(altKey)
  
  if (!altData) {
    console.log('❌ NOT FOUND in props:nba:rows:alt:{sid}')
    console.log('   This is a problem - the SID should exist!')
    console.log('   Either:')
    console.log('   - The prop was deleted and best odds is stale')
    console.log('   - The SID is incorrect')
  } else {
    console.log(`✅ Found: ${altKey}`)
    
    const altFamily = JSON.parse(altData as string)
    console.log('\n📦 Alternate Lines Family:')
    console.log(`   Market: ${altFamily.mkt}`)
    console.log(`   Entity: ${altFamily.ent}`)
    console.log(`   Player: ${altFamily.player || 'N/A'}`)
    console.log(`   Team: ${altFamily.team || 'N/A'}`)
    console.log(`   Number of Lines: ${altFamily.lines?.length || 0}`)
    
    if (altFamily.lines && altFamily.lines.length > 0) {
      console.log('\n   Lines:')
      for (const line of altFamily.lines) {
        const overBooks = line.sides?.over ? Object.keys(line.sides.over).filter((k: string) => k !== 'u').length : 0
        const underBooks = line.sides?.under ? Object.keys(line.sides.under).filter((k: string) => k !== 'u').length : 0
        console.log(`   - Line ${line.ln}: ${overBooks} books (over), ${underBooks} books (under)`)
      }
    }
  }
  
  // 3. Check props:nba:rows:prim for the SID
  console.log('\n' + '='.repeat(70))
  console.log('3️⃣  PRIMARY ROW (props:nba:rows:prim)')
  console.log('='.repeat(70))
  
  const primData = await redis.hget('props:nba:rows:prim', sid)
  
  if (!primData) {
    console.log('❌ NOT FOUND in props:nba:rows:prim')
    console.log('   This might be OK if this is an alternate line (not primary)')
  } else {
    console.log('✅ Found in primary rows!')
    
    const primEntry = JSON.parse(primData as string)
    console.log('\n📌 Primary Row:')
    console.log(`   Player: ${primEntry.player}`)
    console.log(`   Team: ${primEntry.team}`)
    console.log(`   Market: ${primEntry.mkt}`)
    console.log(`   Line: ${primEntry.ln}`)
    console.log(`   Best: ${JSON.stringify(primEntry.best)}`)
    console.log(`   Average: ${JSON.stringify(primEntry.avg)}`)
  }
  
  // 4. Check SID index
  console.log('\n' + '='.repeat(70))
  console.log('4️⃣  SID INDEX (best_odds:sid_index:{sid})')
  console.log('='.repeat(70))
  
  const sidIndexKey = `best_odds:sid_index:${sid}`
  const sidIndexMembers = await redis.smembers(sidIndexKey)
  
  if (!sidIndexMembers || sidIndexMembers.length === 0) {
    console.log('❌ No SID index found')
    console.log('   This means old worker format (new worker will create this)')
  } else {
    console.log(`✅ Found SID index with ${sidIndexMembers.length} best odds keys`)
    console.log('\n   Associated best odds keys:')
    for (const member of sidIndexMembers) {
      console.log(`   - ${member}`)
    }
  }
  
  // Summary
  console.log('\n' + '='.repeat(70))
  console.log('📊 SUMMARY')
  console.log('='.repeat(70))
  
  if (bestOddsData && altData && primData) {
    console.log('🟢 COMPLETE: All data exists and is properly linked!')
  } else if (bestOddsData && !altData) {
    console.log('🔴 STALE: Best odds exists but source SID is gone!')
    console.log('   → This is the problem! Old worker not cleaning up.')
    console.log('   → Deploy new worker + cleanup to fix.')
  } else if (bestOddsData && altData && !primData) {
    console.log('🟡 PARTIAL: Best odds and alt exist, but not in primary')
    console.log('   → This is OK if it\'s an alternate line (not the primary line)')
  } else {
    console.log('🟡 PARTIAL: Some data missing')
  }
}

const key = process.argv[2] || '14705330-eef0-5f52-887c-f6080ae46b0b:pid:22b5b465-9fde-5dc0-af6e-4a3af8e71609:player_double_double:0.0:o'
checkBestOddsKey(key).catch(console.error)
