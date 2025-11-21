#!/usr/bin/env tsx
/**
 * Cleanup NFL Redis keys before switching to worker-based EV computation
 * 
 * This script removes:
 * - All ev:nfl:* keys (old inline EV data)
 * - props:nfl:alt:x stream (old stream data)
 * 
 * Run this BEFORE deploying the updated NFL ingestor + worker
 */

import { Redis } from '@upstash/redis'

// Use environment variables or hardcode for local testing
const redis = new Redis({
  url: process.env.UPSTASH_REDIS_REST_URL || 'https://finer-basilisk-19142.upstash.io',
  token: process.env.UPSTASH_REDIS_REST_TOKEN || 'AUrGAAIjcDFjOGUyMWUxOTA3NDY0NzAwOTFiMGU3OWMzYzVjN2QyMHAxMA',
})

async function cleanup() {
  console.log('🧹 Starting NFL cleanup for worker migration...\n')

  // 1. Delete old alt stream
  console.log('1️⃣  Deleting old props:nfl:alt:x stream...')
  try {
    await redis.del('props:nfl:alt:x')
    console.log('   ✓ Deleted props:nfl:alt:x\n')
  } catch (error) {
    console.log('   ⚠️  Stream might not exist (this is OK)\n')
  }

  // 2. Delete all ev:nfl:* keys using SCAN
  console.log('2️⃣  Scanning and deleting ev:nfl:* keys...')
  let evKeysDeleted = 0
  let cursor: number | string = 0
  let iterations = 0
  const maxIterations = 1000

  do {
    const result = await redis.scan(cursor, { match: 'ev:nfl:*', count: 1000 })
    cursor = result[0]
    const keys = result[1]

    if (keys.length > 0) {
      // Delete in batches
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

  console.log(`\n   ✓ Deleted ${evKeysDeleted} ev:nfl:* keys\n`)

  // 3. Summary
  console.log('✅ Cleanup complete!\n')
  console.log('Next steps:')
  console.log('  1. Deploy updated ingestor code (with stream publishing)')
  console.log('  2. Restart NFL ingestor service')
  console.log('  3. Verify props:nfl:alt:x stream is being written')
  console.log('  4. Start nfl-ev-worker service')
  console.log('  5. Monitor worker logs for EV computation\n')
}

cleanup().catch((error) => {
  console.error('❌ Cleanup failed:', error)
  process.exit(1)
})

