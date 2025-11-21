/**
 * React Hook for Real-Time Odds Updates
 * 
 * Usage:
 *   const { odds, isConnected, fetchMarket } = useOddsSocket('nba');
 */

import { useEffect, useRef, useState, useCallback } from 'react';

interface OddsUpdate {
  type: 'odds_update' | 'market_data' | 'data' | 'connected' | 'pong';
  sport?: string;
  keys?: string[];
  count?: number;
  timestamp?: string;
  books?: Record<string, Record<string, Selection>>;
  event_id?: string;
  market?: string;
  data?: Record<string, Record<string, Selection>>;
}

interface Selection {
  player: string;
  player_id: string;
  side: 'over' | 'under';
  line: number;
  price: string;
  price_decimal: number;
  main: boolean;
  locked: boolean;
  link: string;
  sgp: string | null;
  updated: string;
}

interface UseOddsSocketReturn {
  isConnected: boolean;
  lastUpdate: OddsUpdate | null;
  updatedKeys: string[];
  fetchMarket: (eventId: string, market: string) => void;
  fetchKeys: (keys: string[]) => void;
  subscribeToSports: (sports: string[]) => void;
}

const WS_URL = process.env.NEXT_PUBLIC_WS_URL || 'ws://localhost:8080';

export function useOddsSocket(sport: string = 'nba'): UseOddsSocketReturn {
  const [isConnected, setIsConnected] = useState(false);
  const [lastUpdate, setLastUpdate] = useState<OddsUpdate | null>(null);
  const [updatedKeys, setUpdatedKeys] = useState<string[]>([]);
  
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  
  // Connect to WebSocket
  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return;
    
    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;
    
    ws.onopen = () => {
      console.log('🔌 WebSocket connected');
      setIsConnected(true);
      
      // Subscribe to our sport
      ws.send(JSON.stringify({
        type: 'subscribe',
        sports: [sport]
      }));
    };
    
    ws.onmessage = (event) => {
      try {
        const data: OddsUpdate = JSON.parse(event.data);
        setLastUpdate(data);
        
        if (data.type === 'odds_update' && data.keys) {
          setUpdatedKeys(data.keys);
        }
      } catch (err) {
        console.error('Failed to parse WebSocket message:', err);
      }
    };
    
    ws.onclose = () => {
      console.log('🔌 WebSocket disconnected');
      setIsConnected(false);
      
      // Reconnect after 3 seconds
      reconnectTimeoutRef.current = setTimeout(connect, 3000);
    };
    
    ws.onerror = (error) => {
      console.error('WebSocket error:', error);
    };
  }, [sport]);
  
  // Initialize connection
  useEffect(() => {
    connect();
    
    return () => {
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current);
      }
      if (wsRef.current) {
        wsRef.current.close();
      }
    };
  }, [connect]);
  
  // Fetch all books for a specific event + market
  const fetchMarket = useCallback((eventId: string, market: string) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({
        type: 'fetch_market',
        sport,
        event_id: eventId,
        market
      }));
    }
  }, [sport]);
  
  // Fetch specific Redis keys
  const fetchKeys = useCallback((keys: string[]) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({
        type: 'fetch',
        keys
      }));
    }
  }, []);
  
  // Subscribe to different sports
  const subscribeToSports = useCallback((sports: string[]) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({
        type: 'subscribe',
        sports
      }));
    }
  }, []);
  
  return {
    isConnected,
    lastUpdate,
    updatedKeys,
    fetchMarket,
    fetchKeys,
    subscribeToSports
  };
}

/**
 * Example Usage in a Component:
 * 
 * function OddsScreen() {
 *   const { isConnected, lastUpdate, fetchMarket } = useOddsSocket('nba');
 *   const [marketData, setMarketData] = useState({});
 *   
 *   // Fetch initial data
 *   useEffect(() => {
 *     fetchMarket('event-123', 'player_points');
 *   }, []);
 *   
 *   // Handle updates
 *   useEffect(() => {
 *     if (lastUpdate?.type === 'market_data') {
 *       setMarketData(lastUpdate.books);
 *     }
 *     if (lastUpdate?.type === 'odds_update') {
 *       // Re-fetch if our market was updated
 *       if (lastUpdate.keys?.some(k => k.includes('player_points'))) {
 *         fetchMarket('event-123', 'player_points');
 *       }
 *     }
 *   }, [lastUpdate]);
 *   
 *   return (
 *     <div>
 *       <div>Connected: {isConnected ? '🟢' : '🔴'}</div>
 *       <OddsTable data={marketData} />
 *     </div>
 *   );
 * }
 */


