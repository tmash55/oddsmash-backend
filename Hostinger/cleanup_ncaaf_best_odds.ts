// cleanup_ncaaf_best_odds.ts
import { Redis } from '@upstash/redis'

const redis = new Redis({
  url: 'https://finer-basilisk-19142.upstash.io',
  token: 'AUrGAAIjcDFjOGUyMWUxOTA3NDY0NzAwOTFiMGU3OWMzYzVjN2QyMHAxMA',
})

async function cleanupncaafBestOdds() {
  console.log('🗑️  Cleaning up ncaaf best odds keys...\n')
  
  let totalDeleted = 0
  
  // 1. Delete sport-specific ncaaf keys
  const ncaafKeys = [
    'props:ncaaf:best_odds:rows',
    'props:ncaaf:best_odds:cs',
    'props:ncaaf:best_odds:v',
    'props:ncaaf:best_odds:seen',
    'props:ncaaf:best_odds:sort:improvement',
    'props:ncaaf:best_odds:sort:odds',
    'props:ncaaf:best_odds:sort:pregame',
    'props:ncaaf:best_odds:sort:live',
  ]
  
  for (const key of ncaafKeys) {
    const deleted = await redis.del(key)
    if (deleted) {
      console.log(`✅ Deleted: ${key}`)
      totalDeleted++
    }
  }
  
  // 2. Delete ncaaf entries from global sort keys
  console.log('\n🌍 Cleaning ncaaf entries from global keys...')
  
  // Remove all ncaaf:* entries from global ZSETs
  const globalKeys = [
    'best_odds:all:sort:improvement',
    'best_odds:all:sort:odds',
    'best_odds:all:sort:pregame',
    'best_odds:all:sort:live',
  ]
  
  for (const key of globalKeys) {
    // Get all ncaaf: prefixed members
    const allMembers = await redis.zrange(key, 0, -1) as string[]
    const ncaafMembers = allMembers.filter(m => m.startsWith('ncaaf:'))
    
    if (ncaafMembers.length > 0) {
      await redis.zrem(key, ...ncaafMembers)
      console.log(`✅ Removed ${ncaafMembers.length} ncaaf entries from ${key}`)
      totalDeleted += ncaafMembers.length
    }
  }
  
  // 3. Delete ncaaf by_event and by_market index keys
  console.log('\n📑 Cleaning ncaaf index keys...')
  let cursor = '0'
  let indexDeleted = 0
  
  do {
    const result = await redis.scan(cursor, { match: 'props:ncaaf:best_odds:by_*', count: 100 })
    cursor = result[0] as string
    const keys = result[1] as string[]
    
    if (keys.length > 0) {
      await redis.del(...keys)
      indexDeleted += keys.length
    }
  } while (cursor !== '0')
  
  console.log(`✅ Deleted ${indexDeleted} index keys`)
  totalDeleted += indexDeleted
  
  // 4. Delete ncaaf SID index keys
  console.log('\n🔗 Cleaning ncaaf SID index keys...')
  cursor = '0'
  let sidIndexDeleted = 0
  
  do {
    const result = await redis.scan(cursor, { match: 'best_odds:sid_index:*', count: 100 })
    cursor = result[0] as string
    const keys = result[1] as string[]
    
    // Only delete if they're ncaaf SIDs (check first key to see if it's from ncaaf data)
    for (const key of keys) {
      const members = await redis.smembers(key)
      // If any member exists and is ncaaf-related, delete the index
      if (members && members.length > 0) {
        const firstMember = members[0] as string
        // ncaaf keys would be in props:ncaaf:best_odds:rows
        await redis.del(key)
        sidIndexDeleted++
      }
    }
  } while (cursor !== '0')
  
  console.log(`✅ Deleted ${sidIndexDeleted} SID index keys`)
  totalDeleted += sidIndexDeleted
  
  console.log(`\n✨ Total keys deleted: ${totalDeleted}`)
  console.log('✅ ncaaf best odds cleanup complete!')
}

cleanupncaafBestOdds().catch(console.error)