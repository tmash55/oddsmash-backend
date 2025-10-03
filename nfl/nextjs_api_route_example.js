// Next.js API Route Examples: /pages/api/adp/latest.js or /app/api/adp/latest/route.js
// This shows how to call the Supabase RPC functions from your frontend

import { createClient } from '@supabase/supabase-js'

// Initialize Supabase client
const supabase = createClient(
  process.env.NEXT_PUBLIC_SUPABASE_URL,
  process.env.SUPABASE_SERVICE_ROLE_KEY // Use service role for server-side calls
)

// For App Router (Next.js 13+)
export async function GET(request) {
  try {
    const { searchParams } = new URL(request.url)
    const position = searchParams.get('position')
    const team = searchParams.get('team')
    const limit = searchParams.get('limit')
    const includeInactive = searchParams.get('includeInactive') === 'true'

    console.log('📊 Fetching latest ADP data...')
    
    let rpcCall
    let rpcParams = {}

    // Determine which RPC function to use based on parameters
    if (position || team || limit || includeInactive) {
      // Use flexible function with filters
      rpcCall = 'get_latest_adp_data_flexible'
      rpcParams = {
        limit_count: limit ? parseInt(limit) : null,
        position_filter: position || null,
        team_filter: team || null,
        include_inactive: includeInactive
      }
    } else {
      // Use standard function for best performance
      rpcCall = 'get_latest_adp_data'
    }

    // Call the RPC function
    const { data, error } = await supabase.rpc(rpcCall, rpcParams)
    
    if (error) {
      console.error('❌ Supabase RPC error:', error)
      return Response.json(
        { error: 'Failed to fetch ADP data', details: error.message },
        { status: 500 }
      )
    }
    
    if (!data || data.length === 0) {
      return Response.json(
        { 
          data: [], 
          message: 'No ADP data found',
          filters: { position, team, limit, includeInactive }
        },
        { status: 200 }
      )
    }

    // Calculate some useful metadata
    const metadata = {
      total_players: data.length,
      with_consensus: data.filter(p => p.consensus_rank > 0).length,
      platform_coverage: {
        sleeper: data.filter(p => p.sleeper_rank).length,
        espn: data.filter(p => p.espn_rank).length,
        yahoo: data.filter(p => p.yahoo_rank).length,
        cbs: data.filter(p => p.cbs_rank).length,
        nfc: data.filter(p => p.nfc_rank).length
      },
      position_breakdown: data.reduce((acc, player) => {
        acc[player.position] = (acc[player.position] || 0) + 1
        return acc
      }, {}),
      last_updated: data.length > 0 ? 
        Math.max(...data.map(p => new Date(p.timestamp).getTime())) : null,
      generated_at: new Date().toISOString()
    }

    // Return successful response
    return Response.json({
      success: true,
      data: data,
      metadata: metadata,
      filters: { position, team, limit, includeInactive }
    })

  } catch (error) {
    console.error('💥 Unexpected error:', error)
    return Response.json(
      { error: 'Internal server error', details: error.message },
      { status: 500 }
    )
  }
}

// For Pages Router (Next.js 12 and below)
export default async function handler(req, res) {
  if (req.method !== 'GET') {
    return res.status(405).json({ error: 'Method not allowed' })
  }

  try {
    const { position, team, limit, includeInactive } = req.query

    console.log('📊 Fetching latest ADP data...')
    
    let rpcCall
    let rpcParams = {}

    // Determine which RPC function to use based on parameters
    if (position || team || limit || includeInactive) {
      // Use flexible function with filters
      rpcCall = 'get_latest_adp_data_flexible'
      rpcParams = {
        limit_count: limit ? parseInt(limit) : null,
        position_filter: position || null,
        team_filter: team || null,
        include_inactive: includeInactive === 'true'
      }
    } else {
      // Use standard function for best performance
      rpcCall = 'get_latest_adp_data'
    }

    // Call the RPC function
    const { data, error } = await supabase.rpc(rpcCall, rpcParams)
    
    if (error) {
      console.error('❌ Supabase RPC error:', error)
      return res.status(500).json({
        error: 'Failed to fetch ADP data',
        details: error.message
      })
    }
    
    if (!data || data.length === 0) {
      return res.status(200).json({
        data: [],
        message: 'No ADP data found',
        filters: { position, team, limit, includeInactive }
      })
    }

    // Calculate metadata (same as above)
    const metadata = {
      total_players: data.length,
      with_consensus: data.filter(p => p.consensus_rank > 0).length,
      platform_coverage: {
        sleeper: data.filter(p => p.sleeper_rank).length,
        espn: data.filter(p => p.espn_rank).length,
        yahoo: data.filter(p => p.yahoo_rank).length,
        cbs: data.filter(p => p.cbs_rank).length,
        nfc: data.filter(p => p.nfc_rank).length
      },
      position_breakdown: data.reduce((acc, player) => {
        acc[player.position] = (acc[player.position] || 0) + 1
        return acc
      }, {}),
      last_updated: data.length > 0 ? 
        Math.max(...data.map(p => new Date(p.timestamp).getTime())) : null,
      generated_at: new Date().toISOString()
    }

    return res.status(200).json({
      success: true,
      data: data,
      metadata: metadata,
      filters: { position, team, limit, includeInactive }
    })

  } catch (error) {
    console.error('💥 Unexpected error:', error)
    return res.status(500).json({
      error: 'Internal server error',
      details: error.message
    })
  }
}

/*
USAGE EXAMPLES:

1. Get all players with latest ADP data:
   GET /api/adp/latest

2. Get top 50 players:
   GET /api/adp/latest?limit=50

3. Get all running backs:
   GET /api/adp/latest?position=RB

4. Get top 20 WRs:
   GET /api/adp/latest?position=WR&limit=20

5. Get all Chiefs players:
   GET /api/adp/latest?team=KC

6. Include inactive players:
   GET /api/adp/latest?includeInactive=true

RESPONSE FORMAT:
{
  "success": true,
  "data": [
    {
      "player_id": "00-0036900",
      "name": "Ja'Marr Chase", 
      "position": "WR",
      "team": "CIN",
      "consensus_rank": 3,
      "consensus_position_rank": 2,
      "sleeper_rank": 2,
      "sleeper_position_rank": 1,
      "espn_rank": 4,
      "espn_position_rank": 3,
      "yahoo_rank": 3,
      "yahoo_position_rank": 2,
      "cbs_rank": null,
      "cbs_position_rank": null,
      "nfc_rank": 1,
      "nfc_position_rank": 1,
      "timestamp": "2025-08-03T08:00:00Z"
    }
  ],
  "metadata": {
    "total_players": 256,
    "with_consensus": 200,
    "platform_coverage": {
      "sleeper": 256,
      "espn": 200,
      "yahoo": 180,
      "cbs": 150,
      "nfc": 100
    },
    "position_breakdown": {
      "QB": 24,
      "RB": 64,
      "WR": 96,
      "TE": 32,
      "K": 20,
      "DEF": 20
    },
    "last_updated": 1691078400000,
    "generated_at": "2025-08-04T10:30:00.000Z"
  },
  "filters": {
    "position": null,
    "team": null,
    "limit": null,
    "includeInactive": false
  }
}
*/