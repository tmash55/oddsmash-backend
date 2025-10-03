# Sleeper ADP Scraper (JavaScript/Puppeteer)

A JavaScript script that scrapes Average Draft Position (ADP) data from DraftSharks for Sleeper fantasy football leagues.

## 🚀 Quick Start

### Prerequisites
- Node.js (version 16 or higher)
- npm (comes with Node.js)

### Installation

1. **Install dependencies:**
   ```bash
   npm install
   ```

2. **Run the scraper:**
   ```bash
   npm start
   # or
   node sleeper_adp_scraper.js
   ```

## 📊 What it does

The script:
1. 🌐 Navigates to `https://www.draftsharks.com/adp/ppr/sleeper/12`
2. 🔄 Scrolls through the page to load all player data
3. 📋 Extracts player information from the ADP table
4. 🧹 Cleans and processes the data:
   - Filters out DEF and K positions
   - Calculates position rankings (QB1, RB1, WR1, etc.)
   - Handles specific name replacements
5. 💾 Saves data to a timestamped CSV file

## 📁 Output

The script creates a CSV file with the following columns:
- `playerRank` - Overall ADP ranking
- `full_name` - Player's full name
- `Position` - Position (QB, RB, WR, TE)
- `Team` - NFL team abbreviation
- `positionRank` - Position-specific ranking (e.g., "RB1", "WR12")

**Example filename:** `sleeper_adp_20250804_143022.csv`

## 🔧 Configuration

### Headless Mode
To see the browser in action (for debugging), edit the script and change:
```javascript
headless: false  // Set to false to see the browser
```

### Custom URL
To scrape different league settings, modify the URL in the script:
```javascript
const url = 'https://www.draftsharks.com/adp/ppr/sleeper/12';  // 12-team PPR
// Change to:
// const url = 'https://www.draftsharks.com/adp/standard/sleeper/10';  // 10-team Standard
```

## 🛠 Troubleshooting

### Common Issues

1. **"Module not found" error:**
   ```bash
   npm install
   ```

2. **Browser won't launch:**
   - Install Chrome/Chromium
   - On Linux: `sudo apt-get install chromium-browser`

3. **Timeout errors:**
   - Check your internet connection
   - The site might be slow or temporarily unavailable

### Debug Mode
Run with debug information:
```javascript
// In the script, change:
headless: false,  // See the browser
// And add console logs as needed
```

## 📈 Performance

- **Typical runtime:** 30-60 seconds
- **Data volume:** ~300-500 players (excluding DEF/K)
- **File size:** ~15-25KB CSV file

## 🔄 Comparison with Python Version

| Feature | Python/Selenium | JavaScript/Puppeteer |
|---------|----------------|---------------------|
| Speed | ⭐⭐⭐ | ⭐⭐⭐⭐ |
| Setup | Complex | Simple |
| Dependencies | ChromeDriver + Selenium | Just Node.js |
| Output | CSV + Database | CSV only |
| Memory Usage | Higher | Lower |

## 📋 Sample Output

```
🏈 Starting Sleeper ADP Scraper
==================================================
🚀 Launching browser...
🌐 Navigating to: https://www.draftsharks.com/adp/ppr/sleeper/12
✅ Page loaded successfully
✅ Table container found
🔄 Scrolling to load all content...
✅ Finished scrolling
📊 Extracting player data...
✅ Extracted 456 players
💾 Saving to CSV...
✅ Data saved to: sleeper_adp_20250804_143022.csv

📊 Statistics:
   Total players: 456
   Players by position:
     QB: 24
     RB: 89
     WR: 156
     TE: 32

📋 Sample data (first 5 players):
   1. Christian McCaffrey (RB1) - SF
   2. Tyreek Hill (WR1) - MIA
   3. Austin Ekeler (RB2) - LAC
   4. Cooper Kupp (WR2) - LAR
   5. Stefon Diggs (WR3) - BUF

🎉 Scraping completed successfully!
📁 File saved: sleeper_adp_20250804_143022.csv
📊 Total records: 456
```

## 🤝 Contributing

Feel free to submit issues or pull requests for improvements!

## 📄 License

MIT License - feel free to use and modify as needed.