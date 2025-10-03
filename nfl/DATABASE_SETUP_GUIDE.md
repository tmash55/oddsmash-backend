# 🔐 Database Setup Guide

Complete guide for connecting your ADP scraper to your database.

## 🚀 Quick Start

### 1. **Install Dependencies**
```bash
npm install
```

### 2. **Setup Database Credentials**
```bash
npm run setup-db
```
This creates a `.env` file for your credentials.

### 3. **Configure Your Database**
Edit the `.env` file with your actual credentials:

#### Option A: Supabase 📡
```bash
SUPABASE_URL=https://your-project-id.supabase.co
SUPABASE_SERVICE_KEY=your-service-role-key-here
```

#### Option B: PostgreSQL 🐘
```bash
DB_HOST=localhost
DB_PORT=5432
DB_NAME=your_database_name
DB_USER=your_username
DB_PASSWORD=your_password
```

#### Option C: Connection String 🔗
```bash
DATABASE_URL=postgresql://username:password@host:port/database
```

### 4. **Test Your Connection**
```bash
npm run test-db
```

### 5. **Run Complete Workflow**
```bash
npm run scrape-and-load
```

## 📋 Available Scripts

| Script | Description |
|--------|-------------|
| `npm run setup-db` | Create .env file and show setup instructions |
| `npm run test-db` | Test database connection |
| `npm start` | Scrape ADP data only (saves to CSV) |
| `npm run match` | Match CSV data with database (outputs CSV) |
| `npm run match-db` | Match and load directly into database |
| `npm run scrape-and-load` | **Complete workflow: scrape → match → load to DB** |
| `npm run debug` | Debug scraper with visible browser |

## 🔐 Security Best Practices

### Environment Variables
- ✅ **Never commit `.env` files** to git
- ✅ **Use service role keys** for database operations
- ✅ **Rotate keys regularly** in production
- ✅ **Use different keys** for dev/staging/production

### Database Permissions
For the scraper, you need permissions to:
- `SELECT` from `sleeper_players` (or `nfl_players`)
- `INSERT/UPDATE` on `adp_values` table

### Example Database User (PostgreSQL)
```sql
-- Create limited user for scraper
CREATE USER adp_scraper WITH PASSWORD 'secure_password';

-- Grant necessary permissions
GRANT SELECT ON sleeper_players TO adp_scraper;
GRANT INSERT, UPDATE ON adp_values TO adp_scraper;
GRANT USAGE, SELECT ON SEQUENCE adp_values_id_seq TO adp_scraper;
```

## 🗄️ Database Schema Requirements

Your database should have these tables:

### `sleeper_players` (or `nfl_players`)
```sql
CREATE TABLE sleeper_players (
    player_id TEXT PRIMARY KEY,
    full_name TEXT,
    position TEXT,
    team TEXT,
    -- ... other fields
);
```

### `adp_values`
```sql
CREATE TABLE adp_values (
    id SERIAL PRIMARY KEY,
    player_id TEXT NOT NULL REFERENCES sleeper_players(player_id),
    platform_id INT NOT NULL,
    overall_rank INT,
    position_rank INT,
    season INT DEFAULT EXTRACT(YEAR FROM CURRENT_DATE),
    source_url TEXT,
    note TEXT,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);
```

## 🔧 Connection Options

### Option 1: Supabase (Recommended)
**Pros:**
- ✅ Easy setup with service keys
- ✅ Built-in connection pooling
- ✅ Automatic SSL
- ✅ Dashboard access

**Cons:**
- ❌ Requires Supabase account
- ❌ Specific to Supabase

**Setup:**
1. Get your project URL from Supabase dashboard
2. Generate a service role key (not anon key!)
3. Add to `.env` file

### Option 2: Direct PostgreSQL
**Pros:**
- ✅ Works with any PostgreSQL instance
- ✅ Full control over connection
- ✅ Can use connection pooling

**Cons:**
- ❌ More complex setup
- ❌ Need to handle SSL manually

**Setup:**
1. Ensure PostgreSQL is running
2. Create database user with appropriate permissions
3. Configure SSL if needed
4. Add credentials to `.env`

### Option 3: Connection String
**Pros:**
- ✅ Single configuration line
- ✅ Works with hosted services (Heroku, etc.)
- ✅ Easy to copy from cloud providers

**Cons:**
- ❌ Less flexible than individual settings
- ❌ Credentials visible in one string

## 🚨 Troubleshooting

### Common Connection Issues

#### 1. "Connection refused"
```bash
Error: connect ECONNREFUSED 127.0.0.1:5432
```
**Solutions:**
- Check if PostgreSQL is running
- Verify host and port are correct
- Check firewall settings

#### 2. "Authentication failed"
```bash
Error: password authentication failed for user "username"
```
**Solutions:**
- Verify username and password
- Check user has correct permissions
- For Supabase: ensure you're using service role key

#### 3. "SSL connection required"
```bash
Error: no pg_hba.conf entry for host
```
**Solutions:**
- Add SSL configuration to connection
- For production: set `NODE_ENV=production`
- For local dev: disable SSL requirement

#### 4. "Table doesn't exist"
```bash
Error: relation "sleeper_players" does not exist
```
**Solutions:**
- Run your table creation scripts first
- Verify table names match exactly
- Check you're connecting to the right database

#### 5. "Module not found"
```bash
Error: Cannot find module 'dotenv'
```
**Solutions:**
- Run `npm install`
- Check package.json has all dependencies

### Debug Steps

1. **Test basic connection:**
   ```bash
   npm run test-db
   ```

2. **Check environment variables:**
   ```bash
   node -e "require('dotenv').config(); console.log(process.env.DB_HOST || process.env.SUPABASE_URL)"
   ```

3. **Test with simple query:**
   ```bash
   # Create test.js with basic connection code
   node test.js
   ```

4. **Check database logs:**
   - PostgreSQL: Check server logs
   - Supabase: Check dashboard logs

## 📊 Expected Performance

### Typical Workflow Times:
- **Scraping:** 2-3 minutes (250+ players)
- **Matching:** 10-30 seconds (depends on DB size)
- **Database loading:** 5-15 seconds
- **Total:** ~3-5 minutes end-to-end

### Match Rates:
- **Good setup:** 95%+ match rate
- **Outdated player DB:** 80-90% match rate
- **Missing players:** <80% match rate (update your DB)

## 🔄 Production Deployment

### Environment Variables for Production:
```bash
NODE_ENV=production
DB_HOST=your-production-host
DB_SSL=true
LOG_LEVEL=warn
```

### Scheduling (Linux/Mac):
```bash
# Add to crontab for weekly updates
0 6 * * 1 cd /path/to/scraper && npm run scrape-and-load >> /var/log/adp-scraper.log 2>&1
```

### Monitoring:
- Set up log aggregation
- Monitor database connection count
- Alert on scraping failures
- Track match rate trends

---

## 🎯 Success Checklist

- [ ] Dependencies installed (`npm install`)
- [ ] .env file created with credentials
- [ ] Database connection test passes
- [ ] Required tables exist in database
- [ ] Test scrape completes successfully
- [ ] Match rate is >90%
- [ ] Data appears correctly in database
- [ ] Production scheduling configured (if needed)

**You're ready to go!** 🎉