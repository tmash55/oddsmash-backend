#!/usr/bin/env tsx
/**
 * Check for Best Odds Keys Referencing Deleted Props SIDs
 * 
 * This script identifies "orphaned" best_odds keys that reference props SIDs
 * that no longer exist. This helps diagnose cleanup issues.
 * 
 * Usage:
 *   npm run check:best-odds-orphans
 */

import { Redis } from '@upstash/redis'

const redis = new Redis({
  url: 'https://finer-basilisk-19142.upstash.io',
  token: 'AUrGAAIjcDFjOGUyMWUxOTA3NDY0NzAwOTFiMGU3OWMzYzVjN2QyMHAxMA',
})

interface OrphanReport {
  sport: string
  totalKeys: number
  orphanedKeys: number
  orphanedList: Array<{
    key: string
    sid: string | null
    gameDate: string | null
    market: string | null
  }>
}

async function checkSportOrphans(sport: string): Promise<OrphanReport> {
  console.log(`\n🔍 Checking ${sport.toUpperCase()} best odds...`)
  
  const report: OrphanReport = {
    sport,
    totalKeys: 0,
    orphanedKeys: 0,
    orphanedList: []
  }
  
  // Get all keys from the sport's best_odds HASH
  const hashKey = `props:${sport}:best_odds:rows`
  let allKeys: string[]
  
  try {
    allKeys = await redis.hkeys(hashKey) as string[]
  } catch (error) {
    console.error(`  ❌ Error fetching keys for ${sport}:`, error)
    return report
  }
  
  if (!allKeys || allKeys.length === 0) {
    console.log(`  ℹ️  No best odds keys found for ${sport}`)
    return report
  }
  
  report.totalKeys = allKeys.length
  console.log(`  📊 Found ${allKeys.length} best odds keys`)
  
  // Check each key
  let checked = 0
  for (const key of allKeys) {
    checked++
    
    if (checked % 50 === 0) {
      console.log(`  ⏳ Checked ${checked}/${allKeys.length}...`)
    }
    
    // Get the best odds data
    const data = await redis.hget(hashKey, key)
    if (!data) continue
    
    let entry: any
    try {
      entry = typeof data === 'string' ? JSON.parse(data) : data
    } catch {
      continue
    }
    
    const sid = entry.sid
    const gameDate = entry.game_start
    const market = entry.mkt
    
    // If no SID, skip (some old entries might not have it)
    if (!sid) {
      report.orphanedList.push({
        key,
        sid: null,
        gameDate,
        market
      })
      report.orphanedKeys++
      continue
    }
    
    // Check if the props SID still exists
    const propsKey = `props:${sport}:rows:alt:${sid}`
    const exists = await redis.exists(propsKey)
    
    if (!exists) {
      // This is an orphaned key!
      report.orphanedList.push({
        key,
        sid,
        gameDate,
        market
      })
      report.orphanedKeys++
    }
  }
  
  console.log(`  ✅ Checked all ${allKeys.length} keys`)
  console.log(`  🔴 Found ${report.orphanedKeys} orphaned keys (${((report.orphanedKeys / report.totalKeys) * 100).toFixed(1)}%)`)
  
  return report
}

async function main() {
  console.log('🔎 Best Odds Orphan Checker')
  console.log('=' .repeat(60))
  console.log('Checking for best_odds keys that reference deleted props SIDs...\n')
  
  const sports = ['nfl', 'nba', 'nhl', 'ncaaf', 'ncaab']
  const reports: OrphanReport[] = []
  
  for (const sport of sports) {
    const report = await checkSportOrphans(sport)
    reports.push(report)
  }
  
  // Summary
  console.log('\n' + '='.repeat(60))
  console.log('📋 SUMMARY')
  console.log('='.repeat(60))
  
  let totalKeys = 0
  let totalOrphans = 0
  
  for (const report of reports) {
    totalKeys += report.totalKeys
    totalOrphans += report.orphanedKeys
    
    console.log(`\n${report.sport.toUpperCase()}:`)
    console.log(`  Total keys: ${report.totalKeys}`)
    console.log(`  Orphaned: ${report.orphanedKeys} (${report.totalKeys > 0 ? ((report.orphanedKeys / report.totalKeys) * 100).toFixed(1) : 0}%)`)
  }
  
  console.log(`\n${'='.repeat(60)}`)
  console.log(`TOTAL: ${totalOrphans}/${totalKeys} orphaned (${totalKeys > 0 ? ((totalOrphans / totalKeys) * 100).toFixed(1) : 0}%)`)
  
  if (totalOrphans > 0) {
    console.log(`\n⚠️  Found ${totalOrphans} orphaned best_odds keys!`)
    console.log('\n💡 These keys reference props SIDs that no longer exist.')
    console.log('   This means either:')
    console.log('   1. The props ingestor deleted the SID (game ended)')
    console.log('   2. The best_odds worker missed the deletion message')
    console.log('   3. The worker needs game-date-based cleanup')
    
    // Show sample orphans by game date
    console.log('\n📅 Sample Orphaned Keys by Game Date:')
    const allOrphans = reports.flatMap(r => r.orphanedList)
    const byDate = new Map<string, number>()
    
    for (const orphan of allOrphans) {
      if (orphan.gameDate) {
        const date = orphan.gameDate.split('T')[0]
        byDate.set(date, (byDate.get(date) || 0) + 1)
      }
    }
    
    const sortedDates = Array.from(byDate.entries()).sort((a, b) => a[0].localeCompare(b[0]))
    for (const [date, count] of sortedDates) {
      console.log(`  ${date}: ${count} orphaned keys`)
    }
    
    // Show some examples
    console.log('\n📝 First 10 Orphaned Keys:')
    for (const report of reports) {
      if (report.orphanedList.length > 0) {
        console.log(`\n  ${report.sport.toUpperCase()}:`)
        const samples = report.orphanedList.slice(0, 10)
        for (const orphan of samples) {
          console.log(`    - ${orphan.market} | ${orphan.gameDate?.split('T')[0] || 'no date'} | SID: ${orphan.sid || 'none'}`)
        }
      }
    }
  } else {
    console.log('\n✅ No orphaned keys found! All best_odds keys reference valid props SIDs.')
  }
  
  console.log('\n' + '='.repeat(60))
}

main().catch(console.error)


