-- Odds line movement persistence for SSE consumers
-- Stores every price point for short-term charts and grade calculations.

CREATE TABLE IF NOT EXISTS odds_history (
  id BIGSERIAL PRIMARY KEY,
  market_id TEXT NOT NULL,
  sportsbook TEXT NOT NULL,
  event_id TEXT NOT NULL,
  market_type TEXT NOT NULL,
  selection_name TEXT NOT NULL,
  selection_line NUMERIC,
  price INTEGER NOT NULL,
  recorded_at TIMESTAMPTZ NOT NULL,
  UNIQUE (market_id, recorded_at)
);

CREATE INDEX IF NOT EXISTS idx_odds_history_event
  ON odds_history (event_id, market_type, sportsbook, recorded_at);

CREATE INDEX IF NOT EXISTS idx_odds_history_cleanup
  ON odds_history (recorded_at);

CREATE TABLE IF NOT EXISTS odds_movement_summary (
  market_id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL,
  sportsbook TEXT NOT NULL,
  market_type TEXT NOT NULL,
  selection_name TEXT NOT NULL,
  selection_line NUMERIC,
  opening_price INTEGER,
  opening_at TIMESTAMPTZ,
  current_price INTEGER,
  current_at TIMESTAMPTZ,
  price_change INTEGER,
  total_moves INTEGER,
  updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE OR REPLACE FUNCTION upsert_odds_movement_summary_batch(rows JSONB)
RETURNS VOID
LANGUAGE plpgsql
AS $$
DECLARE
  row_data JSONB;
  v_market_id TEXT;
  v_event_id TEXT;
  v_sportsbook TEXT;
  v_market_type TEXT;
  v_selection_name TEXT;
  v_selection_line NUMERIC;
  v_price INTEGER;
  v_recorded_at TIMESTAMPTZ;
BEGIN
  IF rows IS NULL OR jsonb_typeof(rows) <> 'array' THEN
    RETURN;
  END IF;

  FOR row_data IN
    SELECT value FROM jsonb_array_elements(rows)
  LOOP
    v_market_id := row_data ->> 'market_id';
    v_event_id := row_data ->> 'event_id';
    v_sportsbook := row_data ->> 'sportsbook';
    v_market_type := row_data ->> 'market_type';
    v_selection_name := row_data ->> 'selection_name';
    v_selection_line := NULLIF(row_data ->> 'selection_line', '')::NUMERIC;
    v_price := NULLIF(row_data ->> 'price', '')::INTEGER;
    v_recorded_at := COALESCE(
      NULLIF(row_data ->> 'recorded_at', '')::TIMESTAMPTZ,
      NOW()
    );

    IF v_market_id IS NULL OR v_event_id IS NULL OR v_sportsbook IS NULL
       OR v_market_type IS NULL OR v_selection_name IS NULL OR v_price IS NULL THEN
      CONTINUE;
    END IF;

    INSERT INTO odds_movement_summary (
      market_id,
      event_id,
      sportsbook,
      market_type,
      selection_name,
      selection_line,
      opening_price,
      opening_at,
      current_price,
      current_at,
      price_change,
      total_moves,
      updated_at
    )
    VALUES (
      v_market_id,
      v_event_id,
      v_sportsbook,
      v_market_type,
      v_selection_name,
      v_selection_line,
      v_price,
      v_recorded_at,
      v_price,
      v_recorded_at,
      0,
      1,
      NOW()
    )
    ON CONFLICT (market_id) DO UPDATE SET
      current_price = EXCLUDED.current_price,
      current_at = EXCLUDED.current_at,
      price_change = EXCLUDED.current_price - odds_movement_summary.opening_price,
      total_moves = COALESCE(odds_movement_summary.total_moves, 0) + 1,
      updated_at = NOW();
  END LOOP;
END;
$$;

CREATE OR REPLACE FUNCTION cleanup_old_odds_history(retention INTERVAL DEFAULT INTERVAL '7 days')
RETURNS INTEGER
LANGUAGE plpgsql
AS $$
DECLARE
  deleted_count INTEGER;
BEGIN
  DELETE FROM odds_history
  WHERE recorded_at < NOW() - retention;

  GET DIAGNOSTICS deleted_count = ROW_COUNT;
  RETURN deleted_count;
END;
$$;

DO $$
BEGIN
  BEGIN
    CREATE EXTENSION IF NOT EXISTS pg_cron;
  EXCEPTION
    WHEN OTHERS THEN
      RAISE NOTICE 'pg_cron extension not available in this environment';
  END;

  IF EXISTS (
    SELECT 1
    FROM pg_extension
    WHERE extname = 'pg_cron'
  ) THEN
    IF NOT EXISTS (
      SELECT 1
      FROM cron.job
      WHERE jobname = 'cleanup_odds_history_7d'
    ) THEN
      PERFORM cron.schedule(
        'cleanup_odds_history_7d',
        '5 * * * *',
        $cron$SELECT cleanup_old_odds_history('7 days'::INTERVAL);$cron$
      );
    END IF;
  END IF;
END;
$$;
