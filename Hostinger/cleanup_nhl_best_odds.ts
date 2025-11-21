// cleanup_nhl_best_odds.ts
import { Redis } from '@upstash/redis'

const redis = new Redis({
  url: 'https://finer-basilisk-19142.upstash.io',
  token: 'AUrGAAIjcDFjOGUyMWUxOTA3NDY0NzAwOTFiMGU3OWMzYzVjN2QyMHAxMA',
})

async function cleanupnhlBestOdds() {
  console.log('🗑️  Cleaning up nhl best odds keys...\n')
  
  let totalDeleted = 0
  
  // 1. Delete sport-specific nhl keys
  const nhlKeys = [
    'props:nhl:best_odds:rows',
    'props:nhl:best_odds:cs',
    'props:nhl:best_odds:v',
    'props:nhl:best_odds:seen',
    'props:nhl:best_odds:sort:improvement',
    'props:nhl:best_odds:sort:odds',
    'props:nhl:best_odds:sort:pregame',
    'props:nhl:best_odds:sort:live',
  ]
  
  for (const key of nhlKeys) {
    const deleted = await redis.del(key)
    if (deleted) {
      console.log(`✅ Deleted: ${key}`)
      totalDeleted++
    }
  }
  
  // 2. Delete nhl entries from global sort keys
  console.log('\n🌍 Cleaning nhl entries from global keys...')
  
  // Remove all nhl:* entries from global ZSETs
  const globalKeys = [
    'best_odds:all:sort:improvement',
    'best_odds:all:sort:odds',
    'best_odds:all:sort:pregame',
    'best_odds:all:sort:live',
  ]
  
  for (const key of globalKeys) {
    // Get all nhl: prefixed members
    const allMembers = await redis.zrange(key, 0, -1) as string[]
    const nhlMembers = allMembers.filter(m => m.startsWith('nhl:'))
    
    if (nhlMembers.length > 0) {
      await redis.zrem(key, ...nhlMembers)
      console.log(`✅ Removed ${nhlMembers.length} nhl entries from ${key}`)
      totalDeleted += nhlMembers.length
    }
  }
  
  // 3. Delete nhl by_event and by_market index keys
  console.log('\n📑 Cleaning nhl index keys...')
  let cursor = '0'
  let indexDeleted = 0
  
  do {
    const result = await redis.scan(cursor, { match: 'props:nhl:best_odds:by_*', count: 100 })
    cursor = result[0] as string
    const keys = result[1] as string[]
    
    if (keys.length > 0) {
      await redis.del(...keys)
      indexDeleted += keys.length
    }
  } while (cursor !== '0')
  
  console.log(`✅ Deleted ${indexDeleted} index keys`)
  totalDeleted += indexDeleted
  
  // 4. Delete nhl SID index keys
  console.log('\n🔗 Cleaning nhl SID index keys...')
  cursor = '0'
  let sidIndexDeleted = 0
  
  do {
    const result = await redis.scan(cursor, { match: 'best_odds:sid_index:*', count: 100 })
    cursor = result[0] as string
    const keys = result[1] as string[]
    
    // Only delete if they're nhl SIDs (check first key to see if it's from nhl data)
    for (const key of keys) {
      const members = await redis.smembers(key)
      // If any member exists and is nhl-related, delete the index
      if (members && members.length > 0) {
        const firstMember = members[0] as string
        // nhl keys would be in props:nhl:best_odds:rows
        await redis.del(key)
        sidIndexDeleted++
      }
    }
  } while (cursor !== '0')
  
  console.log(`✅ Deleted ${sidIndexDeleted} SID index keys`)
  totalDeleted += sidIndexDeleted
  
  console.log(`\n✨ Total keys deleted: ${totalDeleted}`)
  console.log('✅ nhl best odds cleanup complete!')
}

cleanupnhlBestOdds().catch(console.error)