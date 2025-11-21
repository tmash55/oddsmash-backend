/**
 * TypeScript Types for Odds Screen Integration
 */

// =============================================================================
// Selection/Odds Types
// =============================================================================

export interface Selection {
  player: string;
  player_id: string;
  jersey_number: string;
  position: string;
  team: string;
  team_name: string;
  side: 'over' | 'under' | 'spread' | 'ml' | 'yes' | 'no';
  line: number;
  price: string;
  price_decimal: number;
  main: boolean;
  locked: boolean;
  link: string;
  sgp: string | null;
  raw_market: string;
  updated: string;
}

export interface BookOdds {
  [selectionKey: string]: Selection;
}

export interface MarketOdds {
  [book: string]: BookOdds;
}

// =============================================================================
// Event Types
// =============================================================================

export interface Event {
  event_id: string;
  is_live: boolean;
  commence_time: string;
  home_team_id: string;
  home_team: string;
  home_team_name: string;
  away_team_id: string;
  away_team: string;
  away_team_name: string;
  updated: string;
}

// =============================================================================
// WebSocket Message Types
// =============================================================================

export interface WsConnectedMessage {
  type: 'connected';
  message: string;
  timestamp: number;
}

export interface WsOddsUpdateMessage {
  type: 'odds_update';
  sport: string;
  keys: string[];
  count: number;
  events_updated?: number;
  timestamp: string;
}

export interface WsMarketDataMessage {
  type: 'market_data';
  event_id: string;
  market: string;
  books: MarketOdds;
}

export interface WsDataMessage {
  type: 'data';
  data: { [key: string]: BookOdds };
}

export interface WsPongMessage {
  type: 'pong';
  timestamp: number;
}

export type WsMessage =
  | WsConnectedMessage
  | WsOddsUpdateMessage
  | WsMarketDataMessage
  | WsDataMessage
  | WsPongMessage;

// =============================================================================
// WebSocket Request Types
// =============================================================================

export interface WsSubscribeRequest {
  type: 'subscribe';
  sports: string[];
}

export interface WsSubscribeEventRequest {
  type: 'subscribe_event';
  event_ids: string[];
}

export interface WsFetchRequest {
  type: 'fetch';
  keys: string[];
}

export interface WsFetchMarketRequest {
  type: 'fetch_market';
  sport: string;
  event_id: string;
  market: string;
}

export interface WsPingRequest {
  type: 'ping';
}

export type WsRequest =
  | WsSubscribeRequest
  | WsSubscribeEventRequest
  | WsFetchRequest
  | WsFetchMarketRequest
  | WsPingRequest;

// =============================================================================
// Edge Calculation Types
// =============================================================================

export interface EdgeResult {
  edge: string;
  edgePct?: string;
  hasValue: boolean;
}

export interface BestOddsResult {
  best: {
    book: string;
    price: string;
    decimal: number;
    link: string;
    sgp?: string | null;
  } | null;
  all: Array<{
    book: string;
    price: string;
    decimal: number;
    link: string;
  }>;
  pinnacle?: {
    book: string;
    price: string;
    decimal: number;
  };
  edge_vs_pinnacle?: string;
  edge_vs_average?: string;
}

// =============================================================================
// Market Constants
// =============================================================================

/**
 * Market key mapping - matches database and SSE consumer
 * IMPORTANT: Use these exact keys for consistency across frontend/backend
 */
export const MARKETS = {
  // Core player props
  player_points: 'Points',
  player_rebounds: 'Rebounds',
  player_assists: 'Assists',
  player_threes_made: '3-Pointers Made',  // NOTE: _made suffix to match database
  player_steals: 'Steals',
  player_blocks: 'Blocks',
  player_turnovers: 'Turnovers',
  
  // Combo props
  player_pra: 'PTS+REB+AST',
  player_pr: 'PTS+REB',
  player_pa: 'PTS+AST',
  player_ra: 'REB+AST',
  player_bs: 'BLK+STL',
  
  // Other player props
  player_double_double: 'Double Double',
  player_triple_double: 'Triple Double',
  player_fantasy: 'Fantasy Points',
  player_minutes: 'Minutes',
  player_fgm: 'Field Goals Made',
  player_ftm: 'Free Throws Made',
  player_first_basket: 'First Basket',
  
  // Game lines
  game_spread: 'Point Spread',
  game_total: 'Game Total',
  game_moneyline: 'Moneyline',
  team_total: 'Team Total',
  
  // Period props
  '1st_half_total_points': '1H Total',
  '1st_quarter_total_points': '1Q Total',
} as const;

export type MarketKey = keyof typeof MARKETS;

// =============================================================================
// Utility Functions
// =============================================================================

/**
 * Normalize player name to match Redis selection key format
 */
export function normalizePlayerName(name: string): string {
  return name
    .toLowerCase()
    .replace(/ /g, '_')
    .replace(/\./g, '')
    .replace(/'/g, '')
    .replace(/-/g, '_');
}

/**
 * Create a selection key for Redis lookup
 */
export function makeSelectionKey(
  playerName: string,
  side: 'over' | 'under',
  line: number
): string {
  return `${normalizePlayerName(playerName)}|${side}|${line}`;
}

/**
 * Parse a selection key back to components
 */
export function parseSelectionKey(key: string): {
  player: string;
  side: string;
  line: number;
} {
  const [player, side, lineStr] = key.split('|');
  return {
    player: player.replace(/_/g, ' '),
    side,
    line: parseFloat(lineStr),
  };
}

/**
 * Extract event_id from a Redis odds key
 */
export function extractEventId(redisKey: string): string {
  // odds:nba:EVENT_ID:market:book
  const parts = redisKey.split(':');
  return parts[2];
}

/**
 * Extract market from a Redis odds key
 */
export function extractMarket(redisKey: string): string {
  // odds:nba:event:MARKET:book
  const parts = redisKey.split(':');
  return parts[3];
}

/**
 * Extract book from a Redis odds key
 */
export function extractBook(redisKey: string): string {
  // odds:nba:event:market:BOOK
  const parts = redisKey.split(':');
  return parts[4];
}

/**
 * Check if today's date matches commence_time
 */
export function isToday(commenceTime: string): boolean {
  const date = new Date(commenceTime);
  const today = new Date();
  return (
    date.getFullYear() === today.getFullYear() &&
    date.getMonth() === today.getMonth() &&
    date.getDate() === today.getDate()
  );
}

/**
 * Format odds for display (add + prefix for positive)
 */
export function formatOdds(price: string): string {
  if (price.startsWith('-') || price.startsWith('+')) {
    return price;
  }
  const num = parseInt(price, 10);
  return num > 0 ? `+${price}` : price;
}

