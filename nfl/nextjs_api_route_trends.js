// Next.js API Route for Historical ADP Trends: /api/adp/trends/[playerId].js
// This route provides historical ADP trend data for individual players

import { createClient } from '@supabase/supabase-js'

// Initialize Supabase client
const supabase = createClient(
  process.env.NEXT_PUBLIC_SUPABASE_URL,
  process.env.SUPABASE_SERVICE_ROLE_KEY
)

// For App Router (Next.js 13+) - /app/api/adp/trends/[playerId]/route.js
export async function GET(request, { params }) {
  try {
    const { playerId } = params
    const { searchParams } = new URL(request.url)
    const daysBack = parseInt(searchParams.get('days')) || 30
    const platforms = searchParams.get('platforms')?.split(',').map(Number) || [1,2,3,6,7,8]

    if (!playerId) {
      return Response.json(
        { error: 'Player ID is required' },
        { status: 400 }
      )
    }

    console.log(`📈 Fetching ADP trends for player ${playerId}...`)

    // Call the historical trends RPC function
    const { data, error } = await supabase.rpc('get_adp_historical_trends', {
      target_player_id: playerId,
      days_back: daysBack,
      platforms: platforms
    })

    if (error) {
      console.error('❌ Supabase RPC error:', error)
      return Response.json(
        { error: 'Failed to fetch trend data', details: error.message },
        { status: 500 }
      )
    }

    // Get player info for context
    const { data: playerInfo, error: playerError } = await supabase
      .from('nfl_players')
      .select('player_id, full_name, position_abbreviation, team_abbreviation')
      .eq('player_id', playerId)
      .single()

    if (playerError && playerError.code !== 'PGRST116') {
      console.error('⚠️ Could not fetch player info:', playerError)
    }

    // Process the data for frontend consumption
    const processedData = processHistoricalData(data)
    
    return Response.json({
      success: true,
      player: playerInfo,
      data: processedData,
      metadata: {
        days_analyzed: daysBack,
        platforms_included: platforms,
        data_points: data.length,
        date_range: data.length > 0 ? {
          start: data[data.length - 1]?.date_recorded,
          end: data[0]?.date_recorded
        } : null,
        generated_at: new Date().toISOString()
      }
    })

  } catch (error) {
    console.error('💥 Unexpected error:', error)
    return Response.json(
      { error: 'Internal server error', details: error.message },
      { status: 500 }
    )
  }
}

// For Pages Router (Next.js 12 and below) - /pages/api/adp/trends/[playerId].js
export default async function handler(req, res) {
  if (req.method !== 'GET') {
    return res.status(405).json({ error: 'Method not allowed' })
  }

  try {
    const { playerId } = req.query
    const daysBack = parseInt(req.query.days) || 30
    const platforms = req.query.platforms?.split(',').map(Number) || [1,2,3,6,7,8]

    if (!playerId) {
      return res.status(400).json({ error: 'Player ID is required' })
    }

    console.log(`📈 Fetching ADP trends for player ${playerId}...`)

    // Call the historical trends RPC function
    const { data, error } = await supabase.rpc('get_adp_historical_trends', {
      target_player_id: playerId,
      days_back: daysBack,
      platforms: platforms
    })

    if (error) {
      console.error('❌ Supabase RPC error:', error)
      return res.status(500).json({
        error: 'Failed to fetch trend data',
        details: error.message
      })
    }

    // Get player info for context
    const { data: playerInfo, error: playerError } = await supabase
      .from('nfl_players')
      .select('player_id, full_name, position_abbreviation, team_abbreviation')
      .eq('player_id', playerId)
      .single()

    if (playerError && playerError.code !== 'PGRST116') {
      console.error('⚠️ Could not fetch player info:', playerError)
    }

    // Process the data for frontend consumption
    const processedData = processHistoricalData(data)
    
    return res.status(200).json({
      success: true,
      player: playerInfo,
      data: processedData,
      metadata: {
        days_analyzed: daysBack,
        platforms_included: platforms,
        data_points: data.length,
        date_range: data.length > 0 ? {
          start: data[data.length - 1]?.date_recorded,
          end: data[0]?.date_recorded
        } : null,
        generated_at: new Date().toISOString()
      }
    })

  } catch (error) {
    console.error('💥 Unexpected error:', error)
    return res.status(500).json({
      error: 'Internal server error',
      details: error.message
    })
  }
}

// Helper function to process historical data for charting
function processHistoricalData(rawData) {
  if (!rawData || rawData.length === 0) return []

  // Group by platform for easier frontend consumption
  const groupedByPlatform = rawData.reduce((acc, item) => {
    if (!acc[item.platform_name]) {
      acc[item.platform_name] = []
    }
    
    acc[item.platform_name].push({
      date: item.date_recorded,
      overall_rank: item.overall_rank,
      position_rank: item.position_rank,
      rank_change_daily: item.rank_change_daily,
      rank_change_weekly: item.rank_change_weekly,
      platform_id: item.platform_id
    })
    
    return acc
  }, {})

  // Convert to array format with additional analytics
  const result = Object.entries(groupedByPlatform).map(([platformName, data]) => {
    const sortedData = data.sort((a, b) => new Date(a.date) - new Date(b.date))
    
    // Calculate trend analytics
    const ranks = sortedData.map(d => d.overall_rank).filter(r => r !== null)
    const trend = calculateTrend(ranks)
    const volatility = calculateVolatility(ranks)
    
    return {
      platform: platformName,
      platform_id: data[0]?.platform_id,
      data_points: sortedData,
      analytics: {
        current_rank: ranks[ranks.length - 1] || null,
        best_rank: Math.min(...ranks),
        worst_rank: Math.max(...ranks),
        trend_direction: trend.direction,
        trend_strength: trend.strength,
        volatility_score: volatility,
        total_data_points: sortedData.length
      }
    }
  })

  return result
}

// Calculate trend direction and strength
function calculateTrend(ranks) {
  if (ranks.length < 2) return { direction: 'stable', strength: 0 }
  
  const firstRank = ranks[0]
  const lastRank = ranks[ranks.length - 1]
  const change = firstRank - lastRank // Positive = rank improved (number went down)
  
  const direction = change > 0 ? 'improving' : change < 0 ? 'declining' : 'stable'
  const strength = Math.abs(change) / ranks.length // Normalize by number of data points
  
  return { direction, strength: Math.round(strength * 100) / 100 }
}

// Calculate volatility (standard deviation of ranks)
function calculateVolatility(ranks) {
  if (ranks.length < 2) return 0
  
  const mean = ranks.reduce((sum, rank) => sum + rank, 0) / ranks.length
  const variance = ranks.reduce((sum, rank) => sum + Math.pow(rank - mean, 2), 0) / ranks.length
  const volatility = Math.sqrt(variance)
  
  return Math.round(volatility * 100) / 100
}

/*
USAGE EXAMPLES:

1. Get 30-day trends for a player:
   GET /api/adp/trends/00-0036900

2. Get 7-day trends:
   GET /api/adp/trends/00-0036900?days=7

3. Get trends for specific platforms:
   GET /api/adp/trends/00-0036900?platforms=1,2,3

4. Get 60-day trends for consensus only:
   GET /api/adp/trends/00-0036900?days=60&platforms=8

RESPONSE FORMAT:
{
  "success": true,
  "player": {
    "player_id": "00-0036900",
    "full_name": "Ja'Marr Chase",
    "position_abbreviation": "WR",
    "team_abbreviation": "CIN"
  },
  "data": [
    {
      "platform": "Consensus",
      "platform_id": 8,
      "data_points": [
        {
          "date": "2025-08-01",
          "overall_rank": 5,
          "position_rank": 3,
          "rank_change_daily": -1,
          "rank_change_weekly": -2
        },
        {
          "date": "2025-08-02",
          "overall_rank": 4,
          "position_rank": 2,
          "rank_change_daily": 1,
          "rank_change_weekly": -1
        }
      ],
      "analytics": {
        "current_rank": 4,
        "best_rank": 4,
        "worst_rank": 5,
        "trend_direction": "improving",
        "trend_strength": 0.5,
        "volatility_score": 0.71,
        "total_data_points": 2
      }
    }
  ],
  "metadata": {
    "days_analyzed": 30,
    "platforms_included": [1,2,3,6,7,8],
    "data_points": 180,
    "date_range": {
      "start": "2025-07-05",
      "end": "2025-08-04"
    },
    "generated_at": "2025-08-04T10:30:00.000Z"
  }
}
*/