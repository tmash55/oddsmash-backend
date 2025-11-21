#!/usr/bin/env tsx
/**
 * Cleanup Best Odds Keys
 * 
 * Deletes all best_odds keys so workers can rebuild them with correct calculations.
 * Run this after fixing the averaging bug to remove bad data.
 * 
 * Usage:
 *   npm run cleanup:best-odds
 */

import { Redis } from '@upstash/redis'

// Use environment variables or hardcode for local testing
const redis = new Redis({
  url: process.env.UPSTASH_REDIS_REST_URL || 'https://finer-basilisk-19142.upstash.io',
  token: process.env.UPSTASH_REDIS_REST_TOKEN || 'AUrGAAIjcDFjOGUyMWUxOTA3NDY0NzAwOTFiMGU3OWMzYzVjN2QyMHAxMA',
})

async function scanAndDelete(pattern: string): Promise<number> {
  let cursor = 0
  let deleted = 0
  const maxIterations = 1000
  let iterations = 0

  console.log(`\nScanning pattern: ${pattern}`)

  while (iterations < maxIterations) {
    iterations++
    
    // Scan with pattern
    const result = await redis.scan(cursor, {
      match: pattern,
      count: 100
    })

    cursor = result[0]
    const keys = result[1]

    if (keys.length > 0) {
      console.log(`  Found ${keys.length} keys, deleting...`)
      
      // Delete in batches
      const pipeline = redis.pipeline()
      keys.forEach(key => pipeline.del(key))
      await pipeline.exec()
      
      deleted += keys.length
    }

    // Check if scan is complete
    if (cursor === 0 || cursor === '0') {
      break
    }

    // Progress indicator
    if (iterations % 10 === 0) {
      console.log(`  Progress: ${deleted} keys deleted so far...`)
    }
  }

  console.log(`  ✓ Deleted ${deleted} keys matching ${pattern}`)
  return deleted
}

async function main() {
  console.log('🧹 Best Odds Cleanup Script')
  console.log('===========================\n')
  
  console.log('⚠️  WARNING: This will delete ALL best odds keys!')
  console.log('Workers will rebuild them after restart.\n')

  try {
    // Test connection
    await redis.ping()
    console.log('✓ Connected to Redis\n')

    let totalDeleted = 0

    // Delete sport-specific keys
    console.log('Deleting sport-specific keys...')
    totalDeleted += await scanAndDelete('props:nfl:best_odds:*')
    totalDeleted += await scanAndDelete('props:nba:best_odds:*')
    totalDeleted += await scanAndDelete('props:nhl:best_odds:*')
    totalDeleted += await scanAndDelete('props:ncaaf:best_odds:*')
    totalDeleted += await scanAndDelete('props:ncaab:best_odds:*')

    // Delete global keys manually (known keys, no need to scan)
    console.log('\nDeleting global keys...')
    const globalKeys = [
      'best_odds:all:sort:improvement',
      'best_odds:all:sort:pregame',
      'best_odds:all:sort:live',
      'best_odds:all:v'
    ]
    
    const pipeline = redis.pipeline()
    globalKeys.forEach(key => pipeline.del(key))
    const results = await pipeline.exec()
    
    const globalDeleted = results.filter(r => r === 1).length
    console.log(`  ✓ Deleted ${globalDeleted} global keys`)
    totalDeleted += globalDeleted

    console.log('\n✅ Cleanup Complete!')
    console.log(`   Total keys deleted: ${totalDeleted}`)
    console.log('\n📋 Next Steps:')
    console.log('   1. Restart all best odds workers')
    console.log('   2. Wait 1-2 minutes for workers to rebuild data')
    console.log('   3. Verify avgPrice values are correct (e.g., -110, +120, not +1)')

  } catch (error) {
    console.error('❌ Error during cleanup:', error)
    process.exit(1)
  }
}

main()

