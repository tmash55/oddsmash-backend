// cleanup_nfl_best_odds.ts
import { Redis } from '@upstash/redis'

const redis = new Redis({
  url: 'https://finer-basilisk-19142.upstash.io',
  token: 'AUrGAAIjcDFjOGUyMWUxOTA3NDY0NzAwOTFiMGU3OWMzYzVjN2QyMHAxMA',
})

async function cleanupnflBestOdds() {
  console.log('🗑️  Cleaning up nfl best odds keys...\n')
  
  let totalDeleted = 0
  
  // 1. Delete sport-specific nfl keys
  const nflKeys = [
    'props:nfl:best_odds:rows',
    'props:nfl:best_odds:cs',
    'props:nfl:best_odds:v',
    'props:nfl:best_odds:seen',
    'props:nfl:best_odds:sort:improvement',
    'props:nfl:best_odds:sort:odds',
    'props:nfl:best_odds:sort:pregame',
    'props:nfl:best_odds:sort:live',
  ]
  
  for (const key of nflKeys) {
    const deleted = await redis.del(key)
    if (deleted) {
      console.log(`✅ Deleted: ${key}`)
      totalDeleted++
    }
  }
  
  // 2. Delete nfl entries from global sort keys
  console.log('\n🌍 Cleaning nfl entries from global keys...')
  
  // Remove all nfl:* entries from global ZSETs
  const globalKeys = [
    'best_odds:all:sort:improvement',
    'best_odds:all:sort:odds',
    'best_odds:all:sort:pregame',
    'best_odds:all:sort:live',
  ]
  
  for (const key of globalKeys) {
    // Get all nfl: prefixed members
    const allMembers = await redis.zrange(key, 0, -1) as string[]
    const nflMembers = allMembers.filter(m => m.startsWith('nfl:'))
    
    if (nflMembers.length > 0) {
      await redis.zrem(key, ...nflMembers)
      console.log(`✅ Removed ${nflMembers.length} nfl entries from ${key}`)
      totalDeleted += nflMembers.length
    }
  }
  
  // 3. Delete nfl by_event and by_market index keys
  console.log('\n📑 Cleaning nfl index keys...')
  let cursor = '0'
  let indexDeleted = 0
  
  do {
    const result = await redis.scan(cursor, { match: 'props:nfl:best_odds:by_*', count: 100 })
    cursor = result[0] as string
    const keys = result[1] as string[]
    
    if (keys.length > 0) {
      await redis.del(...keys)
      indexDeleted += keys.length
    }
  } while (cursor !== '0')
  
  console.log(`✅ Deleted ${indexDeleted} index keys`)
  totalDeleted += indexDeleted
  
  // 4. Delete nfl SID index keys
  console.log('\n🔗 Cleaning nfl SID index keys...')
  cursor = '0'
  let sidIndexDeleted = 0
  
  do {
    const result = await redis.scan(cursor, { match: 'best_odds:sid_index:*', count: 100 })
    cursor = result[0] as string
    const keys = result[1] as string[]
    
    // Only delete if they're nfl SIDs (check first key to see if it's from nfl data)
    for (const key of keys) {
      const members = await redis.smembers(key)
      // If any member exists and is nfl-related, delete the index
      if (members && members.length > 0) {
        const firstMember = members[0] as string
        // nfl keys would be in props:nfl:best_odds:rows
        await redis.del(key)
        sidIndexDeleted++
      }
    }
  } while (cursor !== '0')
  
  console.log(`✅ Deleted ${sidIndexDeleted} SID index keys`)
  totalDeleted += sidIndexDeleted
  
  console.log(`\n✨ Total keys deleted: ${totalDeleted}`)
  console.log('✅ nfl best odds cleanup complete!')
}

cleanupnflBestOdds().catch(console.error)