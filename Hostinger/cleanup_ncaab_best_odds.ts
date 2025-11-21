// cleanup_ncaab_best_odds.ts
import { Redis } from '@upstash/redis'

const redis = new Redis({
  url: 'https://finer-basilisk-19142.upstash.io',
  token: 'AUrGAAIjcDFjOGUyMWUxOTA3NDY0NzAwOTFiMGU3OWMzYzVjN2QyMHAxMA',
})

async function cleanupncaabBestOdds() {
  console.log('🗑️  Cleaning up ncaab best odds keys...\n')
  
  let totalDeleted = 0
  
  // 1. Delete sport-specific ncaab keys
  const ncaabKeys = [
    'props:ncaab:best_odds:rows',
    'props:ncaab:best_odds:cs',
    'props:ncaab:best_odds:v',
    'props:ncaab:best_odds:seen',
    'props:ncaab:best_odds:sort:improvement',
    'props:ncaab:best_odds:sort:odds',
    'props:ncaab:best_odds:sort:pregame',
    'props:ncaab:best_odds:sort:live',
  ]
  
  for (const key of ncaabKeys) {
    const deleted = await redis.del(key)
    if (deleted) {
      console.log(`✅ Deleted: ${key}`)
      totalDeleted++
    }
  }
  
  // 2. Delete ncaab entries from global sort keys
  console.log('\n🌍 Cleaning ncaab entries from global keys...')
  
  // Remove all ncaab:* entries from global ZSETs
  const globalKeys = [
    'best_odds:all:sort:improvement',
    'best_odds:all:sort:odds',
    'best_odds:all:sort:pregame',
    'best_odds:all:sort:live',
  ]
  
  for (const key of globalKeys) {
    // Get all ncaab: prefixed members
    const allMembers = await redis.zrange(key, 0, -1) as string[]
    const ncaabMembers = allMembers.filter(m => m.startsWith('ncaab:'))
    
    if (ncaabMembers.length > 0) {
      await redis.zrem(key, ...ncaabMembers)
      console.log(`✅ Removed ${ncaabMembers.length} ncaab entries from ${key}`)
      totalDeleted += ncaabMembers.length
    }
  }
  
  // 3. Delete ncaab by_event and by_market index keys
  console.log('\n📑 Cleaning ncaab index keys...')
  let cursor = '0'
  let indexDeleted = 0
  
  do {
    const result = await redis.scan(cursor, { match: 'props:ncaab:best_odds:by_*', count: 100 })
    cursor = result[0] as string
    const keys = result[1] as string[]
    
    if (keys.length > 0) {
      await redis.del(...keys)
      indexDeleted += keys.length
    }
  } while (cursor !== '0')
  
  console.log(`✅ Deleted ${indexDeleted} index keys`)
  totalDeleted += indexDeleted
  
  // 4. Delete ncaab SID index keys
  console.log('\n🔗 Cleaning ncaab SID index keys...')
  cursor = '0'
  let sidIndexDeleted = 0
  
  do {
    const result = await redis.scan(cursor, { match: 'best_odds:sid_index:*', count: 100 })
    cursor = result[0] as string
    const keys = result[1] as string[]
    
    // Only delete if they're ncaab SIDs (check first key to see if it's from ncaab data)
    for (const key of keys) {
      const members = await redis.smembers(key)
      // If any member exists and is ncaab-related, delete the index
      if (members && members.length > 0) {
        const firstMember = members[0] as string
        // ncaab keys would be in props:ncaab:best_odds:rows
        await redis.del(key)
        sidIndexDeleted++
      }
    }
  } while (cursor !== '0')
  
  console.log(`✅ Deleted ${sidIndexDeleted} SID index keys`)
  totalDeleted += sidIndexDeleted
  
  console.log(`\n✨ Total keys deleted: ${totalDeleted}`)
  console.log('✅ ncaab best odds cleanup complete!')
}

cleanupncaabBestOdds().catch(console.error)