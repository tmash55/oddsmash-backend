-- EV Best Bets Analytics Table
-- Tracks metrics from each run of the EV best bets worker for dashboard display

CREATE TABLE IF NOT EXISTS ev_best_bets_analytics (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  
  -- Totals
  total_bets INTEGER NOT NULL DEFAULT 0,
  
  -- By Sport
  nba_count INTEGER DEFAULT 0,
  nfl_count INTEGER DEFAULT 0,
  nhl_count INTEGER DEFAULT 0,
  
  -- By Book (JSONB for flexibility)
  by_book JSONB DEFAULT '{}',  -- {"fanduel": 25, "draftkings": 18, ...}
  
  -- By Market (JSONB)
  by_market JSONB DEFAULT '{}',  -- {"player_points": 50, "player_rebounds": 30, ...}
  
  -- EV Stats
  avg_ev NUMERIC(5,2),
  max_ev NUMERIC(5,2),
  min_ev NUMERIC(5,2),
  
  -- EV Distribution
  ev_1_to_3 INTEGER DEFAULT 0,   -- 1-3% EV (0.5-3%)
  ev_3_to_5 INTEGER DEFAULT 0,   -- 3-5% EV
  ev_5_to_10 INTEGER DEFAULT 0,  -- 5-10% EV
  ev_10_plus INTEGER DEFAULT 0,  -- 10%+ EV
  
  -- Metadata
  execution_time_ms INTEGER
);

-- Index for time-series queries
CREATE INDEX IF NOT EXISTS idx_ev_analytics_run_at ON ev_best_bets_analytics(run_at DESC);

-- Index for date-based queries (for daily totals)
CREATE INDEX IF NOT EXISTS idx_ev_analytics_date ON ev_best_bets_analytics((run_at::DATE));

-- Comment
COMMENT ON TABLE ev_best_bets_analytics IS 'Tracks EV best bets metrics per worker run for dashboard social proof';
