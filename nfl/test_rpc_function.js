// Test script for the Supabase RPC functions
// Run this to verify the RPC functions work correctly

const { createClient } = require('@supabase/supabase-js')
require('dotenv').config()

const supabase = createClient(
  process.env.SUPABASE_URL,
  process.env.SUPABASE_KEY
)

async function testRPCFunctions() {
  console.log('🧪 Testing Supabase RPC Functions: ADP Data Retrieval')
  console.log('='.repeat(60))
  
  try {
    // Test 1: Main RPC function
    console.log('\n📊 Testing get_latest_adp_data()...')
    const { data: mainData, error: mainError } = await supabase.rpc('get_latest_adp_data')
    
    if (mainError) {
      console.error('❌ RPC Error:', mainError)
      return
    }
    
    console.log(`✅ Retrieved ${mainData.length} players with data`)
    
    if (mainData.length > 0) {
      console.log('\n📋 Sample data (first 3 players):')
      mainData.slice(0, 3).forEach((player, i) => {
        console.log(`${i + 1}. ${player.name} (${player.position} - ${player.team})`)
        console.log(`   Consensus: Overall #${player.consensus_rank || 'N/A'}, Position #${player.consensus_position_rank || 'N/A'}`)
        console.log(`   Sleeper: #${player.sleeper_rank || 'N/A'} | ESPN: #${player.espn_rank || 'N/A'} | Yahoo: #${player.yahoo_rank || 'N/A'}`)
        console.log(`   CBS: #${player.cbs_rank || 'N/A'} | NFC: #${player.nfc_rank || 'N/A'}`)
        console.log(`   Last Updated: ${new Date(player.timestamp).toLocaleString()}`)
        console.log('')
      })
      
      // Analyze data completeness
      const consensusCount = mainData.filter(p => p.consensus_rank > 0).length
      const sleeper = mainData.filter(p => p.sleeper_rank).length
      const espn = mainData.filter(p => p.espn_rank).length
      const yahoo = mainData.filter(p => p.yahoo_rank).length
      const cbs = mainData.filter(p => p.cbs_rank).length
      const nfc = mainData.filter(p => p.nfc_rank).length
      
      console.log('📈 Data Coverage Analysis:')
      console.log(`   Players with Consensus: ${consensusCount}`)
      console.log(`   Players with Sleeper data: ${sleeper}`)
      console.log(`   Players with ESPN data: ${espn}`)
      console.log(`   Players with Yahoo data: ${yahoo}`)
      console.log(`   Players with CBS data: ${cbs}`)
      console.log(`   Players with NFC data: ${nfc}`)
    }

    // Test 2: Flexible RPC function
    console.log('\n📊 Testing get_latest_adp_data_flexible()...')
    const { data: flexData, error: flexError } = await supabase.rpc('get_latest_adp_data_flexible', {
      limit_count: 20,
      position_filter: 'RB'
    })
    
    if (flexError) {
      console.error('❌ Flexible RPC Error:', flexError)
    } else {
      console.log(`✅ Retrieved ${flexData.length} RBs with flexible function`)
      
      if (flexData.length > 0) {
        console.log('\n📋 Top 5 RBs:')
        flexData.slice(0, 5).forEach((player, i) => {
          console.log(`${i + 1}. ${player.name} (${player.team})`)
          console.log(`   Consensus: #${player.consensus_rank || 'N/A'} | Has Consensus: ${player.has_consensus}`)
          console.log(`   Platform Count: ${player.platform_count} | Last Updated: ${new Date(player.last_updated).toLocaleString()}`)
        })
      }
    }

    // Test 3: Historical trends (if we have data)
    console.log('\n📊 Testing get_adp_historical_trends()...')
    
    // Get a player ID to test with
    const testPlayerId = mainData.length > 0 ? mainData[0].player_id : null
    
    if (testPlayerId) {
      const { data: trendsData, error: trendsError } = await supabase.rpc('get_adp_historical_trends', {
        target_player_id: testPlayerId,
        days_back: 7
      })
      
      if (trendsError) {
        console.error('❌ Trends RPC Error:', trendsError)
      } else {
        console.log(`✅ Retrieved ${trendsData.length} historical data points for ${mainData[0].name}`)
        
        if (trendsData.length > 0) {
          console.log('\n📈 Recent rank changes:')
          trendsData.slice(0, 5).forEach(trend => {
            const dailyChange = trend.rank_change_daily ? 
              (trend.rank_change_daily > 0 ? `+${trend.rank_change_daily}` : trend.rank_change_daily) : 'N/A'
            const weeklyChange = trend.rank_change_weekly ? 
              (trend.rank_change_weekly > 0 ? `+${trend.rank_change_weekly}` : trend.rank_change_weekly) : 'N/A'
            
            console.log(`   ${trend.platform_name}: Rank #${trend.overall_rank} on ${trend.date_recorded}`)
            console.log(`     Daily: ${dailyChange} | Weekly: ${weeklyChange}`)
          })
        }
      }
    } else {
      console.log('⚠️ No test player available for historical trends')
    }

    // Test 4: Position and team filtering
    console.log('\n📊 Testing filtering capabilities...')
    
    const { data: qbData, error: qbError } = await supabase.rpc('get_latest_adp_data_flexible', {
      limit_count: 10,
      position_filter: 'QB'
    })
    
    if (qbError) {
      console.error('❌ QB Filter Error:', qbError)
    } else {
      console.log(`✅ Retrieved ${qbData.length} QBs`)
      
      if (qbData.length > 0) {
        console.log('📋 Top 3 QBs:')
        qbData.slice(0, 3).forEach((qb, i) => {
          console.log(`   ${i + 1}. ${qb.name} (${qb.team}) - Consensus: #${qb.consensus_rank || 'N/A'}`)
        })
      }
    }

    // Performance test
    console.log('\n⚡ Performance Test...')
    const startTime = Date.now()
    
    const { data: perfData, error: perfError } = await supabase.rpc('get_latest_adp_data')
    
    const endTime = Date.now()
    
    if (perfError) {
      console.error('❌ Performance Test Error:', perfError)
    } else {
      console.log(`✅ Retrieved ${perfData.length} players in ${endTime - startTime}ms`)
      
      if (endTime - startTime > 2000) {
        console.log('⚠️ Query took longer than 2 seconds - consider optimization')
      } else {
        console.log('🚀 Query performance is excellent!')
      }
    }

    console.log('\n🎉 All RPC function tests completed!')
    console.log('\n💡 Next Steps:')
    console.log('1. Run the SQL files in your Supabase dashboard to create the functions')
    console.log('2. Use these functions in your Next.js API routes')
    console.log('3. Consider adding indexes if query performance becomes an issue')
    console.log('4. The historical trends function is ready for when you start tracking daily changes')

  } catch (error) {
    console.error('💥 Unexpected error during testing:', error)
  }
}

// Helper function to format the sample API response
function formatSampleAPIResponse(data) {
  if (!data || data.length === 0) return null
  
  const sample = data[0]
  return {
    player_id: sample.player_id,
    name: sample.name,
    position: sample.position,
    team: sample.team,
    consensus_rank: sample.consensus_rank,
    consensus_position_rank: sample.consensus_position_rank,
    sleeper_rank: sample.sleeper_rank,
    sleeper_position_rank: sample.sleeper_position_rank,
    espn_rank: sample.espn_rank,
    espn_position_rank: sample.espn_position_rank,
    yahoo_rank: sample.yahoo_rank,
    yahoo_position_rank: sample.yahoo_position_rank,
    cbs_rank: sample.cbs_rank,
    cbs_position_rank: sample.cbs_position_rank,
    nfc_rank: sample.nfc_rank,
    nfc_position_rank: sample.nfc_position_rank,
    timestamp: sample.timestamp
  }
}

// Run the tests
if (require.main === module) {
  testRPCFunctions().catch(console.error)
}

module.exports = { testRPCFunctions, formatSampleAPIResponse }