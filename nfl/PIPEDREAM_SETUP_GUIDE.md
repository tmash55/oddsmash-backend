# 🚀 Pipedream ADP Scraper Setup Guide

Complete guide for setting up the Sleeper ADP scraper as a Pipedream workflow.

## 📋 Overview

This setup includes two Pipedream components:
1. **ADP Scraper** - Scrapes data from DraftSharks
2. **Database Loader** - Processes and sends data to your database

## 🔧 Component Setup

### Step 1: Create New Workflow

1. Go to [pipedream.com](https://pipedream.com)
2. Click **"New Workflow"**
3. Choose **"Start from scratch"**

### Step 2: Add ADP Scraper Component

1. Click **"Add Step"** → **"Run custom code"**
2. Replace the default code with the contents of `pipedream_sleeper_adp_scraper.js`
3. Configure the component:

**Component Name:** `scraper`

**Configuration Options:**
- **Max Retry Attempts:** `3` (default)
- **Season Year:** `2025` (default)
- **Platform ID:** `3` (for Sleeper)

### Step 3: Add Database Loader Component (Optional)

1. Click **"Add Step"** → **"Run custom code"**
2. Replace the default code with the contents of `pipedream_database_loader.js`
3. Configure the component:

**Component Name:** `database_loader`

**Configuration Options:**
- **Database Webhook URL:** Your API endpoint URL
- **API Key:** Your authentication key (stored securely)
- **Batch Size:** `50` (default)
- **Match Confidence Threshold:** `0.8` (default)

## ⚙️ Configuration Details

### ADP Scraper Component

```javascript
// Props you can configure:
{
  maxRetries: 3,        // Number of retry attempts
  season: 2025,         // Fantasy season year
  platformId: 3         // Sleeper platform ID
}
```

**What it returns:**
```javascript
{
  success: true,
  data: [...],          // Array of player ADP data
  summary: {
    total_players: 250,
    position_breakdown: { QB: 25, RB: 80, WR: 120, TE: 25 },
    source_url: "...",
    scraped_at: "2025-01-01T12:00:00Z",
    season: 2025,
    platform_id: 3
  },
  sample_players: [...]  // First 5 players for debugging
}
```

### Database Loader Component

```javascript
// Props you can configure:
{
  webhook_url: "https://your-api.com/adp-data",  // Your endpoint
  api_key: "your-secret-key",                    // Authentication
  batch_size: 50,                                // Records per batch
  confidence_threshold: 0.8                     // Matching threshold
}
```

## 🌐 Webhook Endpoint Setup

### Expected Payload Format

Your webhook endpoint will receive:

```javascript
{
  data: [
    {
      full_name: "Christian McCaffrey",
      overall_rank: 1,
      position_rank: 1,
      platform_id: 3,
      season: 2025,
      source_url: "https://www.draftsharks.com/adp/ppr/sleeper/12",
      note: "RB from DraftSharks Sleeper ADP",
      position: "RB",
      team: "SF",
      scraped_at: "2025-01-01T12:00:00Z",
      processed_at: "2025-01-01T12:01:00Z",
      batch_id: "adp_1704110460000"
    }
    // ... more players
  ],
  metadata: {
    batch_number: 1,
    total_batches: 5,
    total_records: 250,
    confidence_threshold: 0.8,
    source: "pipedream_adp_scraper",
    timestamp: "2025-01-01T12:01:00Z"
  }
}
```

### Sample Webhook Handler (Node.js/Express)

```javascript
app.post('/adp-data', async (req, res) => {
  try {
    const { data, metadata } = req.body;
    
    console.log(`Received batch ${metadata.batch_number}/${metadata.total_batches}`);
    console.log(`Processing ${data.length} players`);
    
    // Process each player
    for (const player of data) {
      // Fuzzy match with your player database
      const matchedPlayer = await fuzzyMatchPlayer(player.full_name);
      
      if (matchedPlayer && matchedPlayer.confidence >= metadata.confidence_threshold) {
        // Insert/update ADP data
        await insertADPData({
          player_id: matchedPlayer.player_id,
          platform_id: player.platform_id,
          overall_rank: player.overall_rank,
          position_rank: player.position_rank,
          season: player.season,
          source_url: player.source_url,
          note: player.note
        });
      } else {
        // Log unmatched players for review
        console.log(`Unmatched player: ${player.full_name}`);
      }
    }
    
    res.json({ 
      success: true, 
      processed: data.length,
      batch: metadata.batch_number
    });
    
  } catch (error) {
    console.error('Webhook error:', error);
    res.status(500).json({ success: false, error: error.message });
  }
});
```

## 🔄 Workflow Triggers

### Option 1: Manual Trigger
- Run workflow manually from Pipedream dashboard
- Good for testing and one-off runs

### Option 2: Scheduled Trigger
1. Click **"New Trigger"** → **"Schedule"**
2. Set frequency (e.g., weekly during fantasy season)
3. Example: `0 6 * * 1` (Every Monday at 6 AM)

### Option 3: HTTP Trigger
1. Click **"New Trigger"** → **"HTTP"**
2. Get webhook URL
3. Call from external system when needed

### Option 4: GitHub Trigger
1. Click **"New Trigger"** → **"GitHub"**
2. Trigger on repository events
3. Good for CI/CD integration

## 📊 Data Flow

```
1. Trigger (Schedule/Manual/HTTP)
   ↓
2. ADP Scraper Component
   ↓ (scraped data)
3. Database Loader Component
   ↓ (batched HTTP requests)
4. Your Database Webhook
   ↓ (processed data)
5. Your Database
```

## 🛠 Testing & Debugging

### Test the Scraper Only

1. Add just the scraper component
2. Run workflow manually
3. Check the output data structure
4. Verify player counts and positions

### Test with Mock Webhook

1. Use [webhook.site](https://webhook.site) for testing
2. Set the generated URL in Database Loader
3. Run workflow and check received data

### Debug Failed Runs

1. Check Pipedream execution logs
2. Look for browser timeout errors
3. Verify website structure hasn't changed
4. Check retry attempts and error messages

## ⚡ Performance & Limits

### Pipedream Limits
- **Execution time:** 5 minutes max per step
- **Memory:** 1GB per step
- **HTTP requests:** No specific limit
- **Browser usage:** Included in platform

### Optimization Tips
- **Use batch processing** for database inserts
- **Add delays** between retries to be respectful
- **Block unnecessary resources** (images, CSS) for faster loading
- **Monitor execution time** and adjust timeouts

## 🔐 Security Best Practices

### API Keys
- Store in Pipedream's encrypted props
- Never hardcode in component code
- Use environment-specific keys

### Webhook Security
- Use HTTPS endpoints
- Implement API key authentication
- Validate incoming payloads
- Rate limit your endpoints

### Browser Usage
- Always close browser in finally blocks
- Handle errors gracefully to prevent hanging
- Use reasonable timeouts

## 📈 Monitoring & Alerts

### Pipedream Built-in Monitoring
- View execution history
- Set up email notifications for failures
- Monitor execution time trends

### Custom Monitoring
- Track match rates in your database
- Alert on significant data changes
- Monitor webhook response times

### Health Checks
- Verify expected player counts
- Check position distributions
- Monitor for missing data

## 🚨 Troubleshooting

### Common Issues

#### 1. Browser Timeout
```
Error: Navigation timeout of 120000 ms exceeded
```
**Solutions:**
- Increase timeout in component props
- Check if website is accessible
- Try running at different times

#### 2. No Data Found
```
Error: Table container not found after multiple attempts
```
**Solutions:**
- Website structure may have changed
- Check if URL is still valid
- Verify selector IDs in scraper code

#### 3. Webhook Failures
```
Error: Request failed with status code 500
```
**Solutions:**
- Check webhook endpoint logs
- Verify authentication headers
- Test with smaller batches

#### 4. Memory Issues
```
Error: Process ran out of memory
```
**Solutions:**
- Reduce batch sizes
- Optimize data processing
- Close browser promptly

## 🎯 Success Checklist

- [ ] Workflow created in Pipedream
- [ ] Scraper component configured and tested
- [ ] Database loader component setup (if using)
- [ ] Webhook endpoint implemented and tested
- [ ] Trigger configured (manual/scheduled)
- [ ] Test run completed successfully
- [ ] Data appears correctly in database
- [ ] Monitoring and alerts configured
- [ ] Error handling tested

## 📞 Getting Help

### Pipedream Resources
- [Pipedream Documentation](https://pipedream.com/docs/)
- [Community Forum](https://pipedream.com/community)
- [GitHub Issues](https://github.com/PipedreamHQ/pipedream)

### Component Issues
- Check browser console logs in debug mode
- Verify website structure hasn't changed
- Test individual functions with simplified data

---

🎉 **You're ready to automate your ADP data collection!**

The workflow will now automatically scrape fresh ADP data and load it into your database on whatever schedule you configure.