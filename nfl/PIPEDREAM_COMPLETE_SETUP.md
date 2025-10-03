# 🚀 Complete ADP Workflow - One Step Setup

Single Pipedream component that scrapes, matches, and loads ADP data in one go!

## 📋 What This Component Does

```
1. 🕷️ Scrapes ADP data from DraftSharks
   ↓
2. 🔍 Fetches your NFL players from database  
   ↓
3. 🎯 Fuzzy matches scraped names to player_ids
   ↓
4. 💾 Inserts matched data into adp_values table
   ↓
5. 📊 Returns comprehensive summary
```

## ⚙️ Component Configuration

### Required Environment Variables:

**Database Connection (set in Pipedream account settings):**
- `SUPABASE_URL`: Your Supabase project URL  
- `SUPABASE_KEY`: Your service role key (not anon key!)

**Component Props:**

**Table Names:**
- `players_table`: Name of your NFL players table (default: `sleeper_players`)
- `adp_table`: Name of your ADP values table (default: `adp_values`)

### Optional Props:

**Scraping Settings:**
- `maxRetries`: Retry attempts if scraping fails (default: `3`)
- `season`: Fantasy season year (default: `2025`)
- `platformId`: Platform ID for Sleeper (default: `3`)

**Matching Settings:**
- `confidence_threshold`: Minimum match confidence (default: `0.8`)

## 🔧 Setup Steps

### 1. Create Pipedream Workflow

1. Go to [pipedream.com](https://pipedream.com)
2. **New Workflow** → **Start from scratch**
3. **Add Step** → **Run custom code**
4. Paste the contents of `pipedream_complete_adp_workflow.js`

### 2. Set Environment Variables

**In your Pipedream account:**
1. Go to **Account Settings** → **Environment Variables**
2. Add these variables:
   - `SUPABASE_URL`: `https://your-project-id.supabase.co`
   - `SUPABASE_KEY`: `your-service-role-key-here`

### 3. Configure Component Props

**Component Name:** `complete_adp_workflow`

**Component Configuration:**
```javascript
{
  players_table: "sleeper_players",  // Your NFL players table
  adp_table: "adp_values",          // Your ADP values table
  confidence_threshold: 0.8,         // Optional: match confidence
  season: 2025,                      // Optional: season year
  platformId: 3                      // Optional: platform ID
}
```

### 4. Set Up Trigger

**For Weekly Updates:**
- **Add Trigger** → **Schedule**
- Set to: `0 6 * * 1` (Every Monday at 6 AM)

**For Manual Runs:**
- Use the default HTTP trigger
- Run manually from dashboard

## 📊 Expected Output

### Success Response:
```javascript
{
  success: true,
  summary: {
    workflow_completed_at: "2025-01-01T12:00:00Z",
    season: 2025,
    platform_id: 3,
    
    scraping: {
      total_scraped: 256,
      source_url: "https://www.draftsharks.com/adp/ppr/sleeper/12"
    },
    
    matching: {
      total_matched: 243,
      total_unmatched: 13,
      match_rate: "94.9%",
      confidence_threshold: 0.8,
      confidence_breakdown: {
        perfect: 198,      // 1.0 confidence
        excellent: 32,     // 0.9-0.99
        good: 13,          // 0.8-0.89
        fair: 0            // threshold-0.79
      }
    },
    
    database: {
      records_inserted: 243,
      table_name: "adp_values",
      position_breakdown: {
        QB: 25,
        RB: 78,
        WR: 115,
        TE: 25
      }
    }
  },
  
  matched_players: [...],      // Full matched dataset
  unmatched_players: [...],    // Players that couldn't be matched
  sample_inserted: [...]       // First 5 inserted records
}
```

### Error Response:
```javascript
{
  success: false,
  error: "Description of what failed",
  details: "Detailed error message"
}
```

## 🎯 Database Requirements

### Your NFL Players Table Structure:
```sql
-- Table: sleeper_players (or your table name)
CREATE TABLE sleeper_players (
    player_id TEXT PRIMARY KEY,
    full_name TEXT NOT NULL,
    position TEXT,
    team TEXT
    -- ... other fields
);
```

### Your ADP Values Table Structure:
```sql
-- Table: adp_values (or your table name)  
CREATE TABLE adp_values (
    id SERIAL PRIMARY KEY,
    player_id TEXT NOT NULL REFERENCES sleeper_players(player_id),
    platform_id INT NOT NULL,
    overall_rank INT,
    position_rank INT,
    season INT,
    source_url TEXT,
    note TEXT,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    
    -- Prevent duplicates
    UNIQUE(player_id, platform_id, season)
);
```

## 🔍 Fuzzy Matching Logic

### Match Quality Levels:

1. **Perfect Match (1.0):** Exact name match
   - "Christian McCaffrey" = "Christian McCaffrey"

2. **Excellent (0.9-0.99):** Very close match
   - "Tank Dell" = "Nathaniel Dell" (name replacement)
   - "DJ Moore" = "D.J. Moore"

3. **Good (0.8-0.89):** Close match with minor differences
   - "Mike Evans" = "Michael Evans"
   - "AJ Brown" = "A.J. Brown"

4. **Below Threshold (<0.8):** Requires manual review
   - Completely different names
   - Nicknames without mappings

### Name Replacements Built-in:
- "Nathaniel Dell" → "Tank Dell"
- "Gabriel Davis" → "Gabe Davis"

## 🚨 Monitoring & Troubleshooting

### Success Indicators:
- ✅ **Match rate >90%:** Good player database coverage
- ✅ **~250+ scraped players:** Complete data extraction
- ✅ **No database errors:** Successful insertion

### Warning Signs:
- ⚠️ **Match rate <85%:** Player database may be outdated
- ⚠️ **<200 scraped players:** Incomplete scraping
- ⚠️ **High unmatched count:** Check name mappings

### Common Issues:

#### 1. Low Match Rate
**Cause:** Outdated NFL players database
**Solution:** Update your `sleeper_players` table with recent data

#### 2. Scraping Timeout
**Cause:** Website slow or blocking
**Solution:** Increase `maxRetries` or run at different time

#### 3. Database Permission Error
**Cause:** Service key lacks permissions
**Solution:** Verify service role has INSERT/UPDATE permissions

#### 4. Table Not Found
**Cause:** Incorrect table names
**Solution:** Check `players_table` and `adp_table` configuration

## 📈 Performance Metrics

### Typical Execution:
- **Scraping:** 2-3 minutes
- **Matching:** 10-20 seconds  
- **Database loading:** 5-10 seconds
- **Total:** 3-4 minutes

### Expected Results:
- **Players scraped:** 250-300
- **Match rate:** 90-98%
- **Records inserted:** 225-295

## 🔐 Security Notes

### Service Role Key:
- **Use service role key** (not anon key) for database operations
- **Store securely** in Pipedream's encrypted props
- **Limit permissions** to only required tables

### Rate Limiting:
- Component includes delays to be respectful to source website
- Built-in retry logic with exponential backoff

## 🎉 Benefits of All-in-One Approach

✅ **Simplified workflow:** Single component vs. multiple steps
✅ **Reduced latency:** No data passing between components  
✅ **Better error handling:** Complete transaction or rollback
✅ **Atomic operations:** Scrape, match, and load succeed together
✅ **Comprehensive logging:** End-to-end visibility

## 🚀 Ready to Deploy!

1. **Copy component** into Pipedream
2. **Configure props** with your database details
3. **Set up schedule trigger** for automatic updates
4. **Run manual test** to verify everything works
5. **Monitor match rates** and adjust as needed

Your ADP data will now be completely automated from scraping to database! 🏈

---

💡 **Pro Tip:** Run a manual test first to verify your database configuration and check match rates before setting up automated scheduling.