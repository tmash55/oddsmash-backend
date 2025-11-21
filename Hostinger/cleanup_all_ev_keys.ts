#!/usr/bin/env tsx
/**
 * Delete ALL EV keys across all sports
 * 
 * This removes:
 * - ev:nfl:*
 * - ev:nba:*
 * - ev:nhl:*
 * - ev:ncaaf:*
 * - ev:all:* (global unified keys)
 * 
 * Safe to run - props data stays intact.
 * Workers will recreate EV data from props.
 * 
 * Run with: npm run cleanup:ev
 */

import { Redis } from '@upstash/redis'

// Use environment variables or hardcode for local testing
const redis = new Redis({
  url: process.env.UPSTASH_REDIS_REST_URL || 'https://finer-basilisk-19142.upstash.io',
  token: process.env.UPSTASH_REDIS_REST_TOKEN || 'AUrGAAIjcDFjOGUyMWUxOTA3NDY0NzAwOTFiMGU3OWMzYzVjN2QyMHAxMA',
})

async function cleanup() {
  console.log('=== Delete ALL EV Keys (All Sports) ===\n')
  console.log('⚠️  This will delete:')
  console.log('    • ev:nfl:* (all NFL EV data)')
  console.log('    • ev:nba:* (all NBA EV data)')
  console.log('    • ev:nhl:* (all NHL EV data)')
  console.log('    • ev:ncaaf:* (all NCAAF EV data if exists)')
  console.log('    • ev:all:* (global unified EV data)')
  console.log('')
  console.log('✅ Props data will NOT be affected')
  console.log('✅ Workers will recreate EV from props data\n')

  // Scan for all ev:* keys (regardless of sport)
  console.log('🔍 Scanning for ALL ev:* keys...')
  let totalDeleted = 0
  let cursor: number | string = 0
  let iterations = 0
  const maxIterations = 2000

  do {
    const result = await redis.scan(cursor, { match: 'ev:*', count: 1000 })
    cursor = result[0]
    const keys = result[1]

    if (keys.length > 0) {
      // Delete in batches
      for (const key of keys) {
        await redis.del(key)
        totalDeleted++
      }
      process.stdout.write(`\r   Deleting... ${totalDeleted} keys deleted`)
    }

    iterations++
    if (iterations >= maxIterations) {
      console.log(`\n   ⚠️  Max iterations reached, stopping scan`)
      console.log(`      If you still see ev:* keys, run this script again`)
      break
    }
  } while (cursor !== 0 && cursor !== "0")

  console.log(`\n\n✅ Cleanup complete!`)
  console.log(`   Total EV keys deleted: ${totalDeleted}\n`)

  // Breakdown by sport (estimate)
  console.log('📊 Estimated breakdown:')
  console.log('   • NFL: ~' + Math.floor(totalDeleted * 0.4) + ' keys')
  console.log('   • NBA: ~' + Math.floor(totalDeleted * 0.3) + ' keys')
  console.log('   • NHL: ~' + Math.floor(totalDeleted * 0.2) + ' keys')
  console.log('   • Global (ev:all:*): ~' + Math.floor(totalDeleted * 0.1) + ' keys\n')

  console.log('Next steps:')
  console.log('  1. Wait for NFL props cleanup to finish')
  console.log('  2. Restart all ingestors (NFL, NBA, NHL)')
  console.log('  3. Verify props:*:alt:x streams are accumulating')
  console.log('  4. Start workers one at a time:')
  console.log('     - sudo systemctl start nfl-ev-worker.service')
  console.log('     - sudo systemctl start nba-ev-worker.service')
  console.log('     - sudo systemctl start nhl-ev-worker.service')
  console.log('  5. Monitor worker logs for EV creation\n')
}

cleanup().catch((error) => {
  console.error('❌ Cleanup failed:', error)
  process.exit(1)
})

