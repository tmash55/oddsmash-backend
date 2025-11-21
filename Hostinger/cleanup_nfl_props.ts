#!/usr/bin/env tsx
/**
 * Comprehensive NFL Props Cleanup Script
 * 
 * Deletes ALL NFL props and EV keys to start completely fresh.
 * Similar to cleanup_nba_upstash.ts but for NFL.
 * 
 * Run with: npm run cleanup:nfl:full
 */

import { Redis } from '@upstash/redis'

// Use environment variables or hardcode for local testing
const redis = new Redis({
  url: process.env.UPSTASH_REDIS_REST_URL || 'https://finer-basilisk-19142.upstash.io',
  token: process.env.UPSTASH_REDIS_REST_TOKEN || 'AUrGAAIjcDFjOGUyMWUxOTA3NDY0NzAwOTFiMGU3OWMzYzVjN2QyMHAxMA',
})

async function cleanup() {
  console.log('=== NFL Props & EV Comprehensive Cleanup ===\n')
  console.log('⚠️  WARNING: This will delete ALL NFL props AND EV keys')
  console.log('    The ingestor will recreate props on the next run')
  console.log('    The worker will recreate EV after props are ready\n')

  // 1. Delete main data keys (HASH and STRING keys)
  console.log('1️⃣  Deleting main data keys...')
  const mainKeys = [
    'props:nfl:rows:prim',
    'props:nfl:cs:prim',
    'props:nfl:seen',
    'props:nfl:is_live',
    'props:nfl:v',
    'props:nfl:idx:eid',
    'props:nfl:idx:ent',
    'props:nfl:idx:mkt',
    'props:nfl:primary_current',
    'props:nfl:sid2primary',
    'props:nfl:mkts',
    'props:nfl:alt:x',  // Stream
    'ev:nfl:rows',
    'ev:nfl:cs',
    'ev:nfl:listed',
    'ev:nfl:v',
    'ev:nfl:idx:eid',
    'ev:nfl:idx:ent',
    'ev:nfl:idx:mkt',
    'ev:nfl:idx:scope',
  ]
  
  for (const key of mainKeys) {
    await redis.del(key)
  }
  console.log(`   ✓ Deleted ${mainKeys.length} main keys\n`)

  // 2. Delete props:nfl:rows:alt:* (individual string keys)
  console.log('2️⃣  Scanning and deleting props:nfl:rows:alt:* keys...')
  let rowsAltDeleted = 0
  let cursor: number | string = 0
  let iterations = 0
  const maxIterations = 1000

  do {
    const result = await redis.scan(cursor, { match: 'props:nfl:rows:alt:*', count: 1000 })
    cursor = result[0]
    const keys = result[1]

    if (keys.length > 0) {
      for (const key of keys) {
        await redis.del(key)
        rowsAltDeleted++
      }
      process.stdout.write(`\r   Deleting... ${rowsAltDeleted} keys deleted`)
    }

    iterations++
    if (iterations >= maxIterations) {
      console.log(`\n   ⚠️  Max iterations reached, stopping scan`)
      break
    }
  } while (cursor !== 0 && cursor !== "0")

  console.log(`\n   ✓ Deleted ${rowsAltDeleted} props:nfl:rows:alt:* keys\n`)

  // 3. Delete props:nfl:cs:alt:* (checksums)
  console.log('3️⃣  Scanning and deleting props:nfl:cs:alt:* keys...')
  let csAltDeleted = 0
  cursor = 0
  iterations = 0

  do {
    const result = await redis.scan(cursor, { match: 'props:nfl:cs:alt:*', count: 1000 })
    cursor = result[0]
    const keys = result[1]

    if (keys.length > 0) {
      for (const key of keys) {
        await redis.del(key)
        csAltDeleted++
      }
      process.stdout.write(`\r   Deleting... ${csAltDeleted} keys deleted`)
    }

    iterations++
    if (iterations >= maxIterations) {
      console.log(`\n   ⚠️  Max iterations reached, stopping scan`)
      break
    }
  } while (cursor !== 0 && cursor !== "0")

  console.log(`\n   ✓ Deleted ${csAltDeleted} props:nfl:cs:alt:* keys\n`)

  // 4. Delete ROI sort keys
  console.log('4️⃣  Scanning and deleting props:nfl:sort:roi:* keys...')
  let sortKeysDeleted = 0
  cursor = 0
  iterations = 0

  do {
    const result = await redis.scan(cursor, { match: 'props:nfl:sort:roi:*', count: 1000 })
    cursor = result[0]
    const keys = result[1]

    if (keys.length > 0) {
      for (const key of keys) {
        await redis.del(key)
        sortKeysDeleted++
      }
      process.stdout.write(`\r   Deleting... ${sortKeysDeleted} keys deleted`)
    }

    iterations++
    if (iterations >= maxIterations) {
      console.log(`\n   ⚠️  Max iterations reached, stopping scan`)
      break
    }
  } while (cursor !== 0 && cursor !== "0")

  console.log(`\n   ✓ Deleted ${sortKeysDeleted} ROI sort keys\n`)

  // 5. Delete by_event keys
  console.log('5️⃣  Scanning and deleting props:nfl:by_event* keys...')
  let byEventDeleted = 0
  cursor = 0
  iterations = 0

  do {
    const result = await redis.scan(cursor, { match: 'props:nfl:by_event*', count: 1000 })
    cursor = result[0]
    const keys = result[1]

    if (keys.length > 0) {
      for (const key of keys) {
        await redis.del(key)
        byEventDeleted++
      }
      process.stdout.write(`\r   Deleting... ${byEventDeleted} keys deleted`)
    }

    iterations++
    if (iterations >= maxIterations) {
      console.log(`\n   ⚠️  Max iterations reached, stopping scan`)
      break
    }
  } while (cursor !== 0 && cursor !== "0")

  console.log(`\n   ✓ Deleted ${byEventDeleted} by_event keys\n`)

  // 6. Delete by_entity keys
  console.log('6️⃣  Scanning and deleting props:nfl:by_entity:* keys...')
  let byEntityDeleted = 0
  cursor = 0
  iterations = 0

  do {
    const result = await redis.scan(cursor, { match: 'props:nfl:by_entity:*', count: 1000 })
    cursor = result[0]
    const keys = result[1]

    if (keys.length > 0) {
      for (const key of keys) {
        await redis.del(key)
        byEntityDeleted++
      }
      process.stdout.write(`\r   Deleting... ${byEntityDeleted} keys deleted`)
    }

    iterations++
    if (iterations >= maxIterations) {
      console.log(`\n   ⚠️  Max iterations reached, stopping scan`)
      break
    }
  } while (cursor !== 0 && cursor !== "0")

  console.log(`\n   ✓ Deleted ${byEntityDeleted} by_entity keys\n`)

  // 7. Delete alt_idx keys
  console.log('7️⃣  Scanning and deleting props:nfl:alt_idx:* keys...')
  let altIdxDeleted = 0
  cursor = 0
  iterations = 0

  do {
    const result = await redis.scan(cursor, { match: 'props:nfl:alt_idx:*', count: 1000 })
    cursor = result[0]
    const keys = result[1]

    if (keys.length > 0) {
      for (const key of keys) {
        await redis.del(key)
        altIdxDeleted++
      }
      process.stdout.write(`\r   Deleting... ${altIdxDeleted} keys deleted`)
    }

    iterations++
    if (iterations >= maxIterations) {
      console.log(`\n   ⚠️  Max iterations reached, stopping scan`)
      break
    }
  } while (cursor !== 0 && cursor !== "0")

  console.log(`\n   ✓ Deleted ${altIdxDeleted} alt_idx keys\n`)

  // 8. Delete frontend ladder keys
  console.log('8️⃣  Scanning and deleting frontend ladder keys...')
  let ladderKeysDeleted = 0
  const ladderPatterns = [
    'props:nfl:players:mkt:*',
    'props:nfl:sids:ent:*',
    'props:nfl:player:*',
  ]

  for (const pattern of ladderPatterns) {
    cursor = 0
    iterations = 0
    do {
      const result = await redis.scan(cursor, { match: pattern, count: 1000 })
      cursor = result[0]
      const keys = result[1]

      if (keys.length > 0) {
        for (const key of keys) {
          await redis.del(key)
          ladderKeysDeleted++
        }
        process.stdout.write(`\r   Deleting... ${ladderKeysDeleted} keys deleted`)
      }

      iterations++
      if (iterations >= maxIterations) {
        console.log(`\n   ⚠️  Max iterations reached for ${pattern}, stopping scan`)
        break
      }
    } while (cursor !== 0 && cursor !== "0")
  }

  console.log(`\n   ✓ Deleted ${ladderKeysDeleted} ladder keys\n`)

  // 9. Delete all ev:nfl:* keys
  console.log('9️⃣  Scanning and deleting ev:nfl:* keys...')
  let evKeysDeleted = 0
  cursor = 0
  iterations = 0

  do {
    const result = await redis.scan(cursor, { match: 'ev:nfl:*', count: 1000 })
    cursor = result[0]
    const keys = result[1]

    if (keys.length > 0) {
      for (const key of keys) {
        await redis.del(key)
        evKeysDeleted++
      }
      process.stdout.write(`\r   Deleting... ${evKeysDeleted} keys deleted`)
    }

    iterations++
    if (iterations >= maxIterations) {
      console.log(`\n   ⚠️  Max iterations reached, stopping scan`)
      break
    }
  } while (cursor !== 0 && cursor !== "0")

  console.log(`\n   ✓ Deleted ${evKeysDeleted} EV keys\n`)

  // Summary
  const totalDeleted = 
    mainKeys.length +
    rowsAltDeleted +
    csAltDeleted +
    sortKeysDeleted +
    byEventDeleted +
    byEntityDeleted +
    altIdxDeleted +
    ladderKeysDeleted +
    evKeysDeleted

  console.log('✅ Cleanup complete!\n')
  console.log('📊 Summary:')
  console.log(`   • Main keys: ${mainKeys.length}`)
  console.log(`   • rows:alt: ${rowsAltDeleted}`)
  console.log(`   • cs:alt: ${csAltDeleted}`)
  console.log(`   • sort:roi: ${sortKeysDeleted}`)
  console.log(`   • by_event: ${byEventDeleted}`)
  console.log(`   • by_entity: ${byEntityDeleted}`)
  console.log(`   • alt_idx: ${altIdxDeleted}`)
  console.log(`   • ladder keys: ${ladderKeysDeleted}`)
  console.log(`   • EV keys: ${evKeysDeleted}`)
  console.log(`   • TOTAL: ${totalDeleted} keys deleted\n`)

  console.log('Next steps:')
  console.log('  1. Restart NFL ingestor service on VPS')
  console.log('  2. Wait 2-3 minutes for props to be recreated')
  console.log('  3. Verify props:nfl:rows:prim has data')
  console.log('  4. Start nfl-ev-worker service')
  console.log('  5. Monitor worker logs for EV computation\n')
}

cleanup().catch((error) => {
  console.error('❌ Cleanup failed:', error)
  process.exit(1)
})

