#!/usr/bin/env node
/**
 * NBA Props Cleanup Script for Upstash Redis
 * 
 * Deletes all NBA props keys to start fresh.
 * Run with: npx tsx cleanup_nba_upstash.ts
 */

import { Redis } from '@upstash/redis'

const redis = new Redis({
  url: 'https://finer-basilisk-19142.upstash.io',
  token: 'AUrGAAIjcDFjOGUyMWUxOTA3NDY0NzAwOTFiMGU3OWMzYzVjN2QyMHAxMA',
})

async function cleanup() {
  console.log('=== NBA Props Upstash Cleanup ===\n')
  console.log('⚠️  WARNING: This will delete ALL NBA props keys')
  console.log('    The ingestor will recreate them on the next run\n')

  try {
    // 1. Delete main data keys
    console.log('1. Deleting main data keys...')
    await redis.del('props:nba:rows:prim')
    console.log('   ✓ Deleted props:nba:rows:prim')
    
    await redis.del('props:nba:cs:prim')
    console.log('   ✓ Deleted props:nba:cs:prim')
    
    await redis.del('props:nba:seen')
    console.log('   ✓ Deleted props:nba:seen')
    
    await redis.del('props:nba:is_live')
    console.log('   ✓ Deleted props:nba:is_live')
    
    await redis.del('props:nba:v')
    console.log('   ✓ Deleted props:nba:v')

    // 2. Delete ROI sort keys (most important for frontend)
    console.log('\n2. Deleting ROI sort keys...')
    let sortKeysDeleted = 0
    let cursor: number | string = 0
    let iterations = 0
    const maxIterations = 1000 // Safety limit
    do {
      const result = await redis.scan(cursor, { match: 'props:nba:sort:roi:*', count: 100 })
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
    console.log(`\n   ✓ Deleted ${sortKeysDeleted} ROI sort keys`)

    // 3. Delete alternate rows
    console.log('\n3. Deleting alternate rows...')
    let altRowKeysDeleted = 0
    cursor = 0
    do {
      const result = await redis.scan(cursor, { match: 'props:nba:rows:alt:*', count: 100 })
      cursor = result[0]
      const keys = result[1]
      if (keys.length > 0) {
        for (const key of keys) {
          await redis.del(key)
          altRowKeysDeleted++
        }
      }
    } while (cursor !== 0 && cursor !== "0")
    console.log(`   ✓ Deleted ${altRowKeysDeleted} alternate row keys`)

    // 4. Delete alternate checksums
    console.log('\n4. Deleting alternate checksums...')
    let altCsKeysDeleted = 0
    cursor = 0
    do {
      const result = await redis.scan(cursor, { match: 'props:nba:cs:alt:*', count: 100 })
      cursor = result[0]
      const keys = result[1]
      if (keys.length > 0) {
        for (const key of keys) {
          await redis.del(key)
          altCsKeysDeleted++
        }
      }
    } while (cursor !== 0 && cursor !== "0")
    console.log(`   ✓ Deleted ${altCsKeysDeleted} alternate checksum keys`)

    // 5. Delete event indexes
    console.log('\n5. Deleting event indexes...')
    let eventKeysDeleted = 0
    cursor = 0
    do {
      const result = await redis.scan(cursor, { match: 'props:nba:by_event:*', count: 100 })
      cursor = result[0]
      const keys = result[1]
      if (keys.length > 0) {
        for (const key of keys) {
          await redis.del(key)
          eventKeysDeleted++
        }
      }
    } while (cursor !== 0 && cursor !== "0")
    console.log(`   ✓ Deleted ${eventKeysDeleted} event index keys`)

    // 6. Delete entity indexes
    console.log('\n6. Deleting entity indexes...')
    let entityKeysDeleted = 0
    cursor = 0
    do {
      const result = await redis.scan(cursor, { match: 'props:nba:by_entity:*', count: 100 })
      cursor = result[0]
      const keys = result[1]
      if (keys.length > 0) {
        for (const key of keys) {
          await redis.del(key)
          entityKeysDeleted++
        }
      }
    } while (cursor !== 0 && cursor !== "0")
    console.log(`   ✓ Deleted ${entityKeysDeleted} entity index keys`)

    // 7. Delete event market indexes
    console.log('\n7. Deleting event market indexes...')
    let eventMktKeysDeleted = 0
    cursor = 0
    do {
      const result = await redis.scan(cursor, { match: 'props:nba:by_event_mkt:*', count: 100 })
      cursor = result[0]
      const keys = result[1]
      if (keys.length > 0) {
        for (const key of keys) {
          await redis.del(key)
          eventMktKeysDeleted++
        }
      }
    } while (cursor !== 0 && cursor !== "0")
    console.log(`   ✓ Deleted ${eventMktKeysDeleted} event market index keys`)

    // 8. Delete alternate indexes
    console.log('\n8. Deleting alternate indexes...')
    let altIdxKeysDeleted = 0
    cursor = 0
    do {
      const result = await redis.scan(cursor, { match: 'props:nba:alt_idx:*', count: 100 })
      cursor = result[0]
      const keys = result[1]
      if (keys.length > 0) {
        for (const key of keys) {
          await redis.del(key)
          altIdxKeysDeleted++
        }
      }
    } while (cursor !== 0 && cursor !== "0")
    console.log(`   ✓ Deleted ${altIdxKeysDeleted} alternate index keys`)

    // 9. Delete index hashes
    console.log('\n9. Deleting index hashes...')
    await redis.del('props:nba:idx:eid')
    await redis.del('props:nba:idx:ent')
    await redis.del('props:nba:idx:mkt')
    console.log('   ✓ Deleted index hashes (eid, ent, mkt)')

    // 10. Delete frontend ladder keys
    console.log('\n10. Deleting frontend ladder keys...')
    await redis.del('props:nba:primary_current')
    await redis.del('props:nba:sid2primary')
    console.log('   ✓ Deleted primary_current and sid2primary')
    
    let playersMktKeysDeleted = 0
    cursor = 0
    do {
      const result = await redis.scan(cursor, { match: 'props:nba:players:mkt:*', count: 100 })
      cursor = result[0]
      const keys = result[1]
      if (keys.length > 0) {
        for (const key of keys) {
          await redis.del(key)
          playersMktKeysDeleted++
        }
      }
    } while (cursor !== 0 && cursor !== "0")
    if (playersMktKeysDeleted > 0) {
      console.log(`   ✓ Deleted ${playersMktKeysDeleted} players:mkt keys`)
    }
    
    let sidsEntMktKeysDeleted = 0
    cursor = 0
    do {
      const result = await redis.scan(cursor, { match: 'props:nba:sids:ent:*', count: 100 })
      cursor = result[0]
      const keys = result[1]
      if (keys.length > 0) {
        for (const key of keys) {
          await redis.del(key)
          sidsEntMktKeysDeleted++
        }
      }
    } while (cursor !== 0 && cursor !== "0")
    if (sidsEntMktKeysDeleted > 0) {
      console.log(`   ✓ Deleted ${sidsEntMktKeysDeleted} sids:ent keys`)
    }
    
    let playerInfoKeysDeleted = 0
    cursor = 0
    do {
      const result = await redis.scan(cursor, { match: 'props:nba:player:*', count: 100 })
      cursor = result[0]
      const keys = result[1]
      if (keys.length > 0) {
        for (const key of keys) {
          await redis.del(key)
          playerInfoKeysDeleted++
        }
      }
    } while (cursor !== 0 && cursor !== "0")
    if (playerInfoKeysDeleted > 0) {
      console.log(`   ✓ Deleted ${playerInfoKeysDeleted} player info keys`)
    }

    console.log('\n=== Cleanup Complete ===\n')
    console.log('✅ All NBA props keys have been deleted')
    console.log('\nNEXT STEPS:')
    console.log('1. Make sure your updated ingestor_nba_oddsblaze_new.py is deployed')
    console.log('2. Restart the NBA ingestor on your VPS:')
    console.log('   ssh your-vps')
    console.log('   sudo systemctl restart nba_oddsblaze_ingestor')
    console.log('   (or run manually with --test flag)')
    console.log('3. Wait 1-2 minutes for data to populate')
    console.log('4. Check your frontend - you should see all player props now!')
    console.log('')

  } catch (error) {
    console.error('\n❌ Error during cleanup:', error)
    process.exit(1)
  }
}

// Run the cleanup
cleanup().catch(console.error)

