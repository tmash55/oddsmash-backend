# 🔧 Troubleshooting Guide - Sleeper ADP Scraper

## 🚨 Common Issues & Solutions

### Issue: Navigation Timeout (60000 ms exceeded)

**What it means:** The script can't load the webpage within the timeout period.

**Solutions to try:**

#### 1. **Run Debug Mode First** 🔍
```bash
npm run debug
# or
node sleeper_adp_debug.js
```
This opens a visible browser so you can see what's happening.

#### 2. **Check Your Internet Connection** 🌐
```bash
# Test if you can reach the site manually
curl -I https://www.draftsharks.com/adp/ppr/sleeper/12
```

#### 3. **Test the URL in Your Browser** 🌏
Visit this URL manually: https://www.draftsharks.com/adp/ppr/sleeper/12
- Does it load properly?
- Do you see a CAPTCHA or blocking message?
- Are you prompted to enable JavaScript?

#### 4. **Try Different Retry Settings** 🔄
Edit `sleeper_adp_scraper.js` and change the retry count:
```javascript
// In the main() function, change:
const result = await scrapeSleeperADP(5); // Try 5 retries instead of 3
```

#### 5. **Use a VPN** 🛡️
The site might be geo-blocked or rate-limiting your IP address.

#### 6. **Run with Visible Browser** 👀
Edit `sleeper_adp_scraper.js` and change:
```javascript
headless: false, // Set to false to see the browser
```

---

## 🛠 Advanced Debugging

### Enable Request Logging
Add this to see all network requests:
```javascript
page.on('request', req => console.log('REQ:', req.url()));
page.on('response', res => console.log('RES:', res.status(), res.url()));
```

### Check for Bot Detection
Look for these phrases in the debug output:
- "Cloudflare"
- "Checking your browser"
- "Access denied"
- "CAPTCHA"
- "Rate limited"

### Alternative Approach
If the main script keeps failing, try running parts manually:

```javascript
// Test just the navigation part
const puppeteer = require('puppeteer');

(async () => {
  const browser = await puppeteer.launch({ headless: false });
  const page = await browser.newPage();
  
  try {
    await page.goto('https://www.draftsharks.com/adp/ppr/sleeper/12', {
      waitUntil: 'load',
      timeout: 90000
    });
    console.log('✅ Navigation successful');
    
    // Take screenshot
    await page.screenshot({ path: 'test.png' });
    
  } catch (error) {
    console.error('❌ Error:', error.message);
  }
  
  // Keep browser open for inspection
  await page.waitForTimeout(30000);
  await browser.close();
})();
```

---

## 📊 Performance Issues

### Slow Loading
- **Cause:** Site has heavy JavaScript/images
- **Solution:** Script already disables images and CSS for faster loading

### Memory Issues
- **Cause:** Large dataset or memory leaks
- **Solution:** Restart your terminal/system and try again

---

## 🔄 Alternative URLs to Try

If the default URL doesn't work, try these variations:

```javascript
// Different league sizes
'https://www.draftsharks.com/adp/ppr/sleeper/10'  // 10-team
'https://www.draftsharks.com/adp/ppr/sleeper/14'  // 14-team

// Different scoring
'https://www.draftsharks.com/adp/standard/sleeper/12'  // Standard scoring
'https://www.draftsharks.com/adp/half-ppr/sleeper/12' // Half-PPR
```

---

## 🚨 Emergency Backup Plan

If the scraper completely fails, you can:

1. **Manual CSV Creation:**
   - Visit the site manually
   - Copy the table data
   - Paste into Excel/Google Sheets
   - Export as CSV

2. **Browser Developer Tools:**
   ```javascript
   // Run this in browser console on the ADP page
   const rows = document.querySelectorAll('#adp-table tr');
   const data = [];
   rows.forEach((row, i) => {
     if (i === 0) return; // skip header
     const cols = row.querySelectorAll('td');
     if (cols.length > 2) {
       data.push({
         rank: cols[1].textContent.trim(),
         name: cols[2].querySelector('.name').textContent.trim(),
         position: cols[2].querySelector('.position').textContent.trim(),
         team: cols[2].querySelector('.team').textContent.trim()
       });
     }
   });
   console.log(JSON.stringify(data, null, 2));
   ```

---

## 📞 Getting Help

If none of these solutions work:

1. **Check the screenshot** from debug mode
2. **Share the error message** (full terminal output)
3. **Confirm your environment:**
   - Node.js version: `node --version`
   - npm version: `npm --version`
   - Operating system
   - Internet connection type

---

## ✅ Success Indicators

You know it's working when you see:
```
✅ Browser launched successfully
✅ New page created
✅ Page loaded successfully
✅ Table container found
✅ Finished scrolling
✅ Extracted XXX players
✅ Data saved to: sleeper_adp_XXXXXXXXX.csv
```

If you see these messages, your CSV file should be ready! 🎉