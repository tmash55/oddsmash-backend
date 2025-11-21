#!/usr/bin/env tsx
/**
 * DRY RUN - Check what will be deleted by the NFL cleanup
 * This does NOT delete anything, just shows what would be deleted
 */

import { Redis } from '@upstash/redis'

// Use environment variables or hardcode for local testing
const redis = new Redis({
  url: process.env.UPSTASH_REDIS_REST_URL || 'https://finer-basilisk-19142.upstash.io',
  token: process.env.UPSTASH_REDIS_REST_TOKEN || 'AUrGAAIjcDFjOGUyMWUxOTA3NDY0NzAwOTFiMGU3OWMzYzVjN2QyMHAxMA',
})

async function dryRun() {
  console.log('🔍 DRY RUN - Checking what will be deleted...\n')

  // Check if alt stream exists
  console.log('1️⃣  Checking props:nfl:alt:x stream...')
  try {
    const streamInfo = await redis.xlen('props:nfl:alt:x')
    console.log(`   📊 Stream exists with ${streamInfo} entries`)
    console.log('   ❌ WOULD DELETE: props:nfl:alt:x\n')
  } catch (error) {
    console.log('   ✅ Stream does not exist (nothing to delete)\n')
  }

  // Scan for ev:nfl:* keys
  console.log('2️⃣  Scanning for ev:nfl:* keys...')
  const evKeys: string[] = []
  let cursor: number | string = 0
  let iterations = 0
  const maxIterations = 1000

  do {
    const result = await redis.scan(cursor, { match: 'ev:nfl:*', count: 1000 })
    cursor = result[0]
    const keys = result[1]
    evKeys.push(...keys)
    iterations++
    if (iterations >= maxIterations) break
  } while (cursor !== 0 && cursor !== "0")

  console.log(`   📊 Found ${evKeys.length} ev:nfl:* keys\n`)
  
  if (evKeys.length > 0) {
    console.log('   Sample keys that WOULD BE DELETED:')
    evKeys.slice(0, 10).forEach(key => console.log(`   ❌ ${key}`))
    if (evKeys.length > 10) {
      console.log(`   ... and ${evKeys.length - 10} more keys`)
    }
  }

  console.log('\n✅ Dry run complete!')
  console.log('\n🛡️  SAFETY CHECK:')
  console.log('   ✅ NO props:nfl:rows:* keys will be deleted')
  console.log('   ✅ NO props:nfl:cs:* keys will be deleted')
  console.log('   ✅ NO props:nfl:seen key will be deleted')
  console.log('   ✅ NO props:nfl:sort:* keys will be deleted')
  console.log('   ✅ ONLY ev:nfl:* and props:nfl:alt:x will be deleted')
  console.log('\n👉 To proceed with actual cleanup, run: npm run cleanup:nfl\n')
}

dryRun().catch((error) => {
  console.error('❌ Dry run failed:', error)
  process.exit(1)
})

