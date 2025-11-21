/**
 * WebSocket Server for Real-Time Odds Updates
 * 
 * Subscribes to Redis Pub/Sub and broadcasts to connected WebSocket clients.
 * Frontend connects to this server to receive live odds updates.
 * 
 * Usage:
 *   node odds_ws_server.js
 *   
 * Environment:
 *   REDIS_URL=rediss://default:TOKEN@HOST:6379
 *   WS_PORT=8080
 */

const WebSocket = require('ws');
const Redis = require('ioredis');

// Configuration
const WS_PORT = process.env.WS_PORT || 8080;
const REDIS_URL = process.env.REDIS_URL || process.env.UPSTASH_REDIS_REST_URL;

// Sports channels to subscribe to
const CHANNELS = [
  'odds_updates:nba',
  'odds_updates:nfl',
  'odds_updates:nhl',
  'odds_updates:ncaab',
  'odds_updates:ncaaf',
  'odds_updates:ncaabaseball',
  'odds_updates:ufc',
  'odds_updates:soccer_epl',
  'odds_updates:soccer_mls',
  'odds_updates:soccer_ucl',
  'odds_updates:soccer_uel',
  'odds_updates:soccer_laliga',
  'odds_updates:soccer_ligue1',
  'odds_updates:tennis_atp',
  'odds_updates:tennis_wta',
  'odds_updates:tennis_challenger',
  'odds_updates:tennis_itf_men',
  'odds_updates:tennis_itf_women',
  'odds_updates:tennis_utr_men',
  'odds_updates:tennis_utr_women',
];

// Parse Upstash URL for ioredis
function parseRedisUrl(url) {
  if (!url) return null;
  
  // Handle Upstash format: https://xxx.upstash.io or rediss://...
  if (url.startsWith('https://')) {
    const host = url.replace('https://', '').split(':')[0];
    const password = process.env.UPSTASH_REDIS_REST_TOKEN;
    return {
      host,
      port: 6379,
      password,
      tls: {},
    };
  }
  
  return url; // Already in redis:// format
}

// Create Redis subscriber
const redisConfig = parseRedisUrl(REDIS_URL);
const subscriber = new Redis(redisConfig);

// Create Redis client for fetching data
const redis = new Redis(redisConfig);

// Create WebSocket server
const wss = new WebSocket.Server({ port: WS_PORT });

// Track connected clients and their subscriptions
const clients = new Map(); // ws -> { sports: Set, events: Set }

console.log(`🚀 WebSocket server starting on port ${WS_PORT}`);

// Handle new WebSocket connections
wss.on('connection', (ws) => {
  console.log('👤 Client connected');
  
  // Initialize client state
  clients.set(ws, {
    sports: new Set(['nba']), // Default to NBA
    events: new Set(),        // Specific events to watch (optional)
  });
  
  // Handle messages from client
  ws.on('message', async (message) => {
    try {
      const msg = JSON.parse(message);
      
      switch (msg.type) {
        case 'subscribe':
          // Subscribe to specific sports
          if (msg.sports) {
            const client = clients.get(ws);
            client.sports = new Set(msg.sports);
            console.log(`📢 Client subscribed to: ${msg.sports.join(', ')}`);
          }
          break;
          
        case 'subscribe_event':
          // Subscribe to specific event(s)
          if (msg.event_ids) {
            const client = clients.get(ws);
            msg.event_ids.forEach(id => client.events.add(id));
          }
          break;
          
        case 'fetch':
          // Fetch specific keys on demand
          if (msg.keys) {
            const values = await redis.mget(msg.keys);
            const result = {};
            msg.keys.forEach((key, i) => {
              if (values[i]) {
                result[key] = JSON.parse(values[i]);
              }
            });
            ws.send(JSON.stringify({ type: 'data', data: result }));
          }
          break;
          
        case 'fetch_market':
          // Fetch all books for a specific event + market
          // Pattern: odds:nba:{event_id}:{market}:*
          if (msg.event_id && msg.market && msg.sport) {
            const pattern = `odds:${msg.sport}:${msg.event_id}:${msg.market}:*`;
            const keys = await redis.keys(pattern);
            if (keys.length > 0) {
              const values = await redis.mget(keys);
              const result = {};
              keys.forEach((key, i) => {
                const book = key.split(':').pop();
                if (values[i]) {
                  result[book] = JSON.parse(values[i]);
                }
              });
              ws.send(JSON.stringify({ 
                type: 'market_data', 
                event_id: msg.event_id,
                market: msg.market,
                books: result 
              }));
            }
          }
          break;
          
        case 'ping':
          ws.send(JSON.stringify({ type: 'pong', timestamp: Date.now() }));
          break;
      }
    } catch (err) {
      console.error('Error handling message:', err);
    }
  });
  
  // Handle disconnect
  ws.on('close', () => {
    clients.delete(ws);
    console.log('👋 Client disconnected');
  });
  
  // Send welcome message
  ws.send(JSON.stringify({ 
    type: 'connected', 
    message: 'Connected to odds WebSocket server',
    timestamp: Date.now()
  }));
});

// Subscribe to Redis Pub/Sub channels
CHANNELS.forEach(channel => {
  subscriber.subscribe(channel, (err) => {
    if (err) {
      console.error(`Failed to subscribe to ${channel}:`, err);
    } else {
      console.log(`📡 Subscribed to ${channel}`);
    }
  });
});

// Handle Redis Pub/Sub messages
subscriber.on('message', (channel, message) => {
  try {
    const sport = channel.split(':')[1]; // odds_updates:nba -> nba
    const update = JSON.parse(message);
    
    // Broadcast to relevant clients
    clients.forEach((state, ws) => {
      if (ws.readyState !== WebSocket.OPEN) return;
      
      // Check if client is subscribed to this sport
      if (!state.sports.has(sport)) return;
      
      // Send the update
      ws.send(JSON.stringify({
        type: 'odds_update',
        sport,
        ...update
      }));
    });
    
  } catch (err) {
    console.error('Error processing Redis message:', err);
  }
});

// Handle Redis errors
subscriber.on('error', (err) => {
  console.error('Redis subscriber error:', err);
});

redis.on('error', (err) => {
  console.error('Redis client error:', err);
});

// Graceful shutdown
process.on('SIGINT', () => {
  console.log('\n⏹️  Shutting down...');
  subscriber.quit();
  redis.quit();
  wss.close();
  process.exit(0);
});

console.log(`✅ WebSocket server running on ws://localhost:${WS_PORT}`);
