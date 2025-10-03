# 🏈 ADP to Database Workflow

Complete workflow for scraping Sleeper ADP data and loading it into your `adp_values` table.

## 📊 Database Schema Target

Your `adp_values` table structure:
```sql
CREATE TABLE adp_values (
  id SERIAL PRIMARY KEY,
  player_id TEXT NOT NULL REFERENCES nfl_players(player_id),
  platform_id INT NOT NULL REFERENCES fantasy_platforms(id),
  overall_rank INT,
  position_rank INT,
  platform_adp FLOAT,
  season INT DEFAULT EXTRACT(YEAR FROM CURRENT_DATE),
  source_url TEXT,
  note TEXT,
  created_at TIMESTAMP DEFAULT NOW(),
  updated_at TIMESTAMP DEFAULT NOW()
);
```

## 🚀 Complete Workflow

### Step 1: Scrape ADP Data
```bash
npm start
# or
node sleeper_adp_scraper.js
```

**What it does:**
- Scrapes DraftSharks Sleeper ADP data
- Outputs database-ready format with these fields:
  - `full_name` (for fuzzy matching)
  - `overall_rank` (renamed from playerRank)
  - `position_rank` (extracted number from positionRank)
  - `Position` & `Team` (for reference)
  - `platform_id: 3` (Sleeper)
  - `season: 2025`
  - `source_url` (the scraped URL)
  - `note` (descriptive note)

**Output:** `sleeper_adp_db_ready_YYYYMMDD_HHMMSS.csv`

### Step 2: Match Players to Database
```bash
npm run match
# or  
node match_players_to_db.js
```

**What it does:**
- Fuzzy matches scraped `full_name` with your `nfl_players` table
- Uses multiple confidence levels for matching
- Adds `player_id` field for database insertion

**Outputs:**
- `sleeper_adp_db_ready_*_with_player_ids.csv` (matched data)
- `sleeper_adp_db_ready_*_unmatched.csv` (unmatched players for review)

### Step 3: Load into Database
Use the provided SQL script:
```sql
-- See: load_adp_to_database.sql
```

**Or use one command:**
```bash
npm run scrape-and-match
```

## 📋 Output Format

### Before Matching (from scraper):
```csv
full_name,overall_rank,position_rank,Position,Team,platform_id,season,source_url,note
Christian McCaffrey,1,1,RB,SF,3,2025,https://www.draftsharks.com/adp/ppr/sleeper/12,RB from DraftSharks Sleeper ADP
```

### After Matching:
```csv
full_name,overall_rank,position_rank,Position,Team,platform_id,season,source_url,note,player_id,matched_name,match_confidence
Christian McCaffrey,1,1,RB,SF,3,2025,https://www.draftsharks.com/adp/ppr/sleeper/12,RB from DraftSharks Sleeper ADP,4098,Christian McCaffrey,1.000
```

## 🎯 Match Confidence Levels

- **1.0 (Perfect)**: Exact name match
- **0.9-0.99 (Excellent)**: Very close match (typos, formatting)
- **0.8-0.89 (Good)**: Close match (nicknames, minor differences)
- **0.7-0.79 (Fair)**: Questionable match (manual review recommended)
- **<0.7**: No match (excluded from auto-import)

## 📁 File Structure

```
nfl/
├── sleeper_adp_scraper.js           # Main scraper
├── match_players_to_db.js           # Fuzzy matching
├── load_adp_to_database.sql         # Database loading
├── sleeper_adp_db_ready_*.csv       # Scraped data
├── *_with_player_ids.csv            # Matched data (ready for DB)
├── *_unmatched.csv                  # Unmatched players
└── package.json                     # Dependencies & scripts
```

## 🔧 Manual Review Process

### 1. Check Unmatched Players
```bash
# View unmatched players
cat sleeper_adp_db_ready_*_unmatched.csv
```

### 2. Common Unmatched Reasons
- **New players** not in your NFL database
- **Name variations** (Tank Dell vs Nathaniel Dell)
- **Special characters** in names
- **Retired players** still in ADP data

### 3. Handle Unmatched Players
**Option A:** Add missing players to `nfl_players` table
```sql
INSERT INTO nfl_players (player_id, full_name, position, team)
VALUES ('new_player_123', 'Tank Dell', 'WR', 'HOU');
```

**Option B:** Manual matching in CSV
- Edit the `*_with_player_ids.csv` file
- Add the correct `player_id` for unmatched players
- Re-run the database import

## 🚨 Quality Checks

### After Import, Run These Queries:

```sql
-- Check import summary
SELECT 
    COUNT(*) as total_imported,
    AVG(overall_rank) as avg_overall_rank,
    MIN(overall_rank) as best_rank,
    MAX(overall_rank) as worst_rank
FROM adp_values 
WHERE platform_id = 3 AND season = 2025;

-- Check position distribution
SELECT 
    p.position,
    COUNT(*) as player_count,
    AVG(a.overall_rank) as avg_rank
FROM adp_values a
JOIN nfl_players p ON a.player_id = p.player_id
WHERE a.platform_id = 3 AND a.season = 2025
GROUP BY p.position
ORDER BY avg_rank;

-- Find potential duplicates
SELECT 
    player_id,
    COUNT(*) as occurrences
FROM adp_values
WHERE platform_id = 3 AND season = 2025
GROUP BY player_id
HAVING COUNT(*) > 1;
```

## 📈 Expected Results

From a typical scrape, you should expect:
- **~250-300 players** (excluding DEF/K)
- **~95% match rate** (240+ matched players)
- **Position breakdown:**
  - QB: ~25 players
  - RB: ~80 players  
  - WR: ~140 players
  - TE: ~35 players

## 🔄 Scheduling Updates

To keep ADP data current:

### Option 1: Manual Updates
```bash
# Run weekly during fantasy season
npm run scrape-and-match
```

### Option 2: Automated (cron job)
```bash
# Add to crontab for weekly updates
0 6 * * 1 cd /path/to/nfl && npm run scrape-and-match
```

## 🛠 Troubleshooting

### Common Issues:

1. **Low match rate (<90%)**
   - Update your `nfl_players` table with recent data
   - Check for name format differences

2. **Duplicate imports**
   - Check your table constraints
   - Use `ON CONFLICT` in SQL script

3. **Missing players in ADP**
   - Verify the source URL is correct
   - Check if site structure changed

4. **Performance issues**
   - Index your `nfl_players.full_name` column
   - Run matching script on smaller batches

## ✅ Success Checklist

- [ ] ADP data scraped successfully
- [ ] Player matching shows >90% match rate
- [ ] Database import completes without errors
- [ ] Quality checks pass
- [ ] Manual review of unmatched players completed
- [ ] Data appears correctly in your application

---

🎉 **You're all set!** Your ADP data is now integrated with your fantasy football database.