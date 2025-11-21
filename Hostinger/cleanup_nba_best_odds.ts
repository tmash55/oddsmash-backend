// cleanup_nba_best_odds.ts
import { Redis } from '@upstash/redis'

const redis = new Redis({
  url: 'https://finer-basilisk-19142.upstash.io',
  token: 'AUrGAAIjcDFjOGUyMWUxOTA3NDY0NzAwOTFiMGU3OWMzYzVjN2QyMHAxMA',
})

async function cleanupNBABestOdds() {
  console.log('🗑️  Cleaning up NBA best odds keys...\n')
  
  let totalDeleted = 0
  
  // 1. Delete sport-specific NBA keys
  const nbaKeys = [
    'props:nba:best_odds:rows',
    'props:nba:best_odds:cs',
    'props:nba:best_odds:v',
    'props:nba:best_odds:seen',
    'props:nba:best_odds:sort:improvement',
    'props:nba:best_odds:sort:odds',
    'props:nba:best_odds:sort:pregame',
    'props:nba:best_odds:sort:live',
  ]
  
  for (const key of nbaKeys) {
    const deleted = await redis.del(key)
    if (deleted) {
      console.log(`✅ Deleted: ${key}`)
      totalDeleted++
    }
  }
  
  // 2. Delete NBA entries from global sort keys
  console.log('\n🌍 Cleaning NBA entries from global keys...')
  
  // Remove all nba:* entries from global ZSETs
  const globalKeys = [
    'best_odds:all:sort:improvement',
    'best_odds:all:sort:odds',
    'best_odds:all:sort:pregame',
    'best_odds:all:sort:live',
  ]
  
  for (const key of globalKeys) {
    // Get all nba: prefixed members
    const allMembers = await redis.zrange(key, 0, -1) as string[]
    const nbaMembers = allMembers.filter(m => m.startsWith('nba:'))
    
    if (nbaMembers.length > 0) {
      await redis.zrem(key, ...nbaMembers)
      console.log(`✅ Removed ${nbaMembers.length} NBA entries from ${key}`)
      totalDeleted += nbaMembers.length
    }
  }
  
  // 3. Delete NBA by_event and by_market index keys
  console.log('\n📑 Cleaning NBA index keys...')
  let cursor = '0'
  let indexDeleted = 0
  
  do {
    const result = await redis.scan(cursor, { match: 'props:nba:best_odds:by_*', count: 100 })
    cursor = result[0] as string
    const keys = result[1] as string[]
    
    if (keys.length > 0) {
      await redis.del(...keys)
      indexDeleted += keys.length
    }
  } while (cursor !== '0')
  
  console.log(`✅ Deleted ${indexDeleted} index keys`)
  totalDeleted += indexDeleted
  
  // 4. Skip SID index deletion
  // NOTE: SID index keys (best_odds:sid_index:*) are shared across sports
  // and we can't reliably determine which are NBA after deleting the rows hash.
  // The bootstrap function will recreate these correctly.
  console.log('\n🔗 Skipping SID index cleanup (will be rebuilt by bootstrap)')
  console.log('   Run: python3 best_odds_worker_nba.py --bootstrap-only')
  
  console.log(`\n✨ Total keys deleted: ${totalDeleted}`)
  console.log('✅ NBA best odds cleanup complete!')
  console.log('')
  console.log('📌 IMPORTANT: Run bootstrap to regenerate best odds from existing data:')
  console.log('   python3 /opt/oddsmash/best_odds_worker_nba.py --bootstrap-only')
  console.log('')
  console.log('   Or restart the worker with bootstrap:')
  console.log('   python3 /opt/oddsmash/best_odds_worker_nba.py --bootstrap')
}

cleanupNBABestOdds().catch(console.error)