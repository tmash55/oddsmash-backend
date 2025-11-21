import { Redis } from '@upstash/redis'

const redis = new Redis({
  url: 'https://finer-basilisk-19142.upstash.io',
  token: 'AUrGAAIjcDFjOGUyMWUxOTA3NDY0NzAwOTFiMGU3OWMzYzVjN2QyMHAxMA',
})

async function checkSpecialMarkets() {
  console.log('🔍 Checking double_double and triple_double markets in NBA...\n')
  
  const specialMarkets = ['double_double', 'triple_double']
  
  for (const market of specialMarkets) {
    console.log('='.repeat(70))
    console.log(`📊 Market: ${market}`)
    console.log('='.repeat(70))
    
    // 1. Check primary rows for this market
    const primRows = await redis.hgetall('props:nba:rows:prim') as Record<string, string>
    
    if (!primRows) {
      console.log('❌ No primary rows found at all!')
      continue
    }
    
    const primSIDs = Object.entries(primRows)
      .filter(([sid, value]) => {
        try {
          const data = JSON.parse(value)
          return data.mkt === market
        } catch {
          return false
        }
      })
    
    console.log(`\n📌 Found ${primSIDs.length} ${market} props in PRIMARY rows`)
    
    if (primSIDs.length === 0) {
      console.log('   ⚠️  No props for this market at all!\n')
      continue
    }
    
    // Show first few examples
    const examples = primSIDs.slice(0, 3)
    console.log('\n   Examples:')
    for (const [sid, value] of examples) {
      const data = JSON.parse(value)
      console.log(`   - ${data.player} (${data.team}) - Line: ${data.ln}`)
      console.log(`     SID: ${sid}`)
    }
    
    // 2. Check how many have ALT keys
    console.log(`\n🔎 Checking ALT keys for these ${primSIDs.length} props...`)
    
    let hasAlt = 0
    let noAlt = 0
    const noAltExamples: any[] = []
    
    for (const [sid, value] of primSIDs) {
      const altKey = `props:nba:rows:alt:${sid}`
      const altData = await redis.get(altKey)
      
      if (altData) {
        hasAlt++
      } else {
        noAlt++
        if (noAltExamples.length < 3) {
          const data = JSON.parse(value)
          noAltExamples.push({
            sid,
            player: data.player,
            team: data.team,
            line: data.ln,
          })
        }
      }
    }
    
    console.log(`   ✅ Has ALT key: ${hasAlt} (${((hasAlt / primSIDs.length) * 100).toFixed(1)}%)`)
    console.log(`   ❌ Missing ALT key: ${noAlt} (${((noAlt / primSIDs.length) * 100).toFixed(1)}%)`)
    
    if (noAltExamples.length > 0) {
      console.log('\n   🔴 Examples WITHOUT alt keys:')
      for (const ex of noAltExamples) {
        console.log(`      - ${ex.player} (${ex.team}) - Line: ${ex.line}`)
        console.log(`        SID: ${ex.sid}`)
      }
    }
    
    // 3. Check if ANY alt key for this market has multiple lines
    console.log('\n📏 Checking line counts in ALT keys...')
    
    const lineCountMap = new Map<number, number>()
    let totalChecked = 0
    
    for (const [sid] of primSIDs.slice(0, 20)) {  // Sample first 20 to avoid too many calls
      const altKey = `props:nba:rows:alt:${sid}`
      const altData = await redis.get(altKey)
      
      if (altData) {
        try {
          const parsed = JSON.parse(altData as string)
          const lineCount = parsed.lines?.length || 0
          lineCountMap.set(lineCount, (lineCountMap.get(lineCount) || 0) + 1)
          totalChecked++
        } catch (e) {
          // ignore
        }
      }
    }
    
    if (totalChecked > 0) {
      console.log(`   Checked ${totalChecked} alt keys:`)
      const sorted = Array.from(lineCountMap.entries()).sort((a, b) => b[1] - a[1])
      for (const [lineCount, count] of sorted) {
        console.log(`   - ${lineCount} line(s): ${count} props (${((count / totalChecked) * 100).toFixed(1)}%)`)
      }
      
      if (lineCountMap.get(1) === totalChecked) {
        console.log('\n   ⚠️  ALL props have EXACTLY 1 line - these are not "alternate" lines!')
      }
    }
    
    // 4. Check best odds coverage
    console.log('\n🎯 Checking BEST ODDS coverage...')
    
    const bestOddsRows = await redis.hgetall('props:nba:best_odds:rows') as Record<string, string>
    
    if (!bestOddsRows) {
      console.log('   ❌ No best odds data exists at all!')
    } else {
      const bestOddsForMarket = Object.entries(bestOddsRows)
        .filter(([key, value]) => {
          try {
            const data = JSON.parse(value)
            return data.mkt === market
          } catch {
            return false
          }
        })
      
      console.log(`   Found ${bestOddsForMarket.length} ${market} entries in best_odds:rows`)
      
      if (bestOddsForMarket.length === 0) {
        console.log('   🔴 NONE of these props are in best odds!')
      } else {
        console.log(`   Coverage: ${bestOddsForMarket.length} / ${primSIDs.length} (${((bestOddsForMarket.length / primSIDs.length) * 100).toFixed(1)}%)`)
        
        // Show example
        if (bestOddsForMarket.length > 0) {
          const [key, value] = bestOddsForMarket[0]
          const data = JSON.parse(value)
          console.log('\n   Example best odds entry:')
          console.log(`   - Player: ${data.player_name}`)
          console.log(`   - Best: ${data.best_book} @ ${data.best_price}`)
          console.log(`   - Avg: ${data.avg_price}`)
          console.log(`   - Improvement: ${data.price_improvement}%`)
        }
      }
    }
    
    console.log('\n')
  }
  
  // Summary
  console.log('='.repeat(70))
  console.log('💡 CONCLUSION:')
  console.log('='.repeat(70))
  console.log('If these markets have:')
  console.log('  1. ✅ Primary rows BUT ❌ No alt keys')
  console.log('     → Ingestor is NOT creating alt keys for these markets')
  console.log('     → Best odds worker CANNOT process them (needs alt keys)')
  console.log('')
  console.log('  2. ✅ Alt keys with ONLY 1 line each')
  console.log('     → These are "single line" markets (Yes/No, 0.5)')
  console.log('     → Alt keys exist but they\'re not really "alternates"')
  console.log('     → Worker SHOULD still process them (if ≥2 books)')
  console.log('')
  console.log('  3. ❌ Not in best_odds despite having alt keys')
  console.log('     → Either: <2 books per side (can\'t show best)')
  console.log('     → Or: Old worker not processing correctly')
  console.log('')
}

checkSpecialMarkets().catch(console.error)

