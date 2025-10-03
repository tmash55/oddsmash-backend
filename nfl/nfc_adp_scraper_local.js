const puppeteer = require('puppeteer');
const fs = require('fs');
const path = require('path');

// Helper functions
const randomDelay = (min = 1000, max = 3000) => {
  const delay = Math.floor(Math.random() * (max - min + 1)) + min;
  return new Promise(resolve => setTimeout(resolve, delay));
};

const getRandomUserAgent = () => {
  const userAgents = [
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36',
    'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
  ];
  return userAgents[Math.floor(Math.random() * userAgents.length)];
};

const formatDate = (date) => {
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  const year = date.getFullYear();
  return `${month}/${day}/${year}`;
};

async function scrapeNFCADP() {
  let browser;
  
  try {
    console.log('🏈 Starting NFC ADP Scraper (Local Debug Version)');
    console.log('='.repeat(60));
    
    // Launch browser with extensive logging
    console.log('🚀 Launching browser...');
    browser = await puppeteer.launch({
      headless: false, // Show browser for debugging
      devtools: false,
      slowMo: 100, // Add delay between actions for visibility
      args: [
        '--no-sandbox',
        '--disable-setuid-sandbox',
        '--disable-dev-shm-usage',
        '--disable-accelerated-2d-canvas',
        '--no-first-run',
        '--no-zygote',
        '--disable-gpu',
        '--disable-features=VizDisplayCompositor'
      ]
    });
    console.log('✅ Browser launched successfully');
    
    const page = await browser.newPage();
    console.log('✅ New page created');
    
    // Enhanced page configuration with logging
    await page.setViewport({ width: 1920, height: 1080 });
    console.log('✅ Viewport set to 1920x1080');
    
    const userAgent = getRandomUserAgent();
    await page.setUserAgent(userAgent);
    console.log(`✅ User agent set: ${userAgent.substring(0, 80)}...`);
    
    // Set additional headers
    await page.setExtraHTTPHeaders({
      'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
      'Accept-Language': 'en-US,en;q=0.5',
      'Accept-Encoding': 'gzip, deflate, br',
      'DNT': '1',
      'Connection': 'keep-alive',
      'Upgrade-Insecure-Requests': '1',
    });
    console.log('✅ HTTP headers configured');
    
    // Enable console logging from the page
    page.on('console', msg => {
      console.log('🌐 PAGE LOG:', msg.text());
    });
    
    // Log network failures
    page.on('requestfailed', request => {
      console.log('❌ REQUEST FAILED:', request.url(), request.failure().errorText);
    });
    
    // Navigate to the URL
    const url = 'https://nfc.shgn.com/adp/football';
    console.log(`🌐 Navigating to: ${url}`);
    console.log('⏳ This may take up to 1 minute...');
    
    const navigationStart = Date.now();
    await page.goto(url, { 
      waitUntil: 'domcontentloaded',
      timeout: 60000 
    });
    const navigationTime = Date.now() - navigationStart;
    console.log(`✅ Page loaded successfully in ${navigationTime}ms`);
    
    // Wait for initial page elements
    await randomDelay(3000, 5000);
    console.log('✅ Initial page load delay completed');
    
    // Debug: Check what's on the page
    console.log('\n🔍 === PAGE ANALYSIS ===');
    
    // Get page title
    const title = await page.title();
    console.log(`📄 Page title: "${title}"`);
    
    // Check if we're on the right page
    const currentUrl = page.url();
    console.log(`🔗 Current URL: ${currentUrl}`);
    
    // Look for form elements
    console.log('\n🔍 Looking for form elements...');
    
    // Check for draft_type dropdown
    try {
      console.log('🔍 Checking for #draft_type dropdown...');
      const draftTypeExists = await page.$('#draft_type');
      if (draftTypeExists) {
        console.log('✅ #draft_type dropdown found');
        
        // Get dropdown options
        const options = await page.evaluate(() => {
          const select = document.getElementById('draft_type');
          if (select) {
            return Array.from(select.options).map(option => ({
              value: option.value,
              text: option.textContent.trim()
            }));
          }
          return null;
        });
        
        console.log('📋 Available dropdown options:');
        if (options) {
          options.forEach((option, index) => {
            console.log(`   ${index + 1}. "${option.text}" (value: "${option.value}")`);
          });
        } else {
          console.log('   ❌ Could not read dropdown options');
        }
        
        // Check if "RotoWire Online" exists
        const hasRotoWire = options && options.some(opt => opt.text.includes('RotoWire Online'));
        console.log(`🎯 "RotoWire Online" option exists: ${hasRotoWire ? '✅ YES' : '❌ NO'}`);
        
      } else {
        console.log('❌ #draft_type dropdown NOT found');
        
        // Look for similar elements
        const selects = await page.$$eval('select', elements => 
          elements.map(el => ({
            id: el.id,
            name: el.name,
            className: el.className,
            optionCount: el.options.length
          }))
        );
        console.log('🔍 Found select elements:', selects);
      }
    } catch (error) {
      console.log(`❌ Error checking draft_type: ${error.message}`);
    }
    
    // Check for date inputs
    console.log('\n🔍 Checking for date inputs...');
    
    try {
      const fromDateExists = await page.$('#from_date');
      const toDateExists = await page.$('#to_date');
      
      console.log(`📅 #from_date input: ${fromDateExists ? '✅ FOUND' : '❌ NOT FOUND'}`);
      console.log(`📅 #to_date input: ${toDateExists ? '✅ FOUND' : '❌ NOT FOUND'}`);
      
      if (fromDateExists || toDateExists) {
        // Get current values
        const dateValues = await page.evaluate(() => {
          const fromDate = document.getElementById('from_date');
          const toDate = document.getElementById('to_date');
          return {
            fromDate: fromDate ? fromDate.value : 'N/A',
            toDate: toDate ? toDate.value : 'N/A'
          };
        });
        console.log(`📅 Current date values: from="${dateValues.fromDate}", to="${dateValues.toDate}"`);
      }
      
    } catch (error) {
      console.log(`❌ Error checking date inputs: ${error.message}`);
    }
    
    // Check for submit button
    console.log('\n🔍 Checking for submit button...');
    
    try {
      const submitButton = await page.$('input[type="submit"][value="Submit"]');
      if (submitButton) {
        console.log('✅ Submit button found');
        
        // Check if button is visible and enabled
        const buttonInfo = await page.evaluate(() => {
          const btn = document.querySelector('input[type="submit"][value="Submit"]');
          if (btn) {
            const rect = btn.getBoundingClientRect();
            return {
              visible: rect.width > 0 && rect.height > 0,
              enabled: !btn.disabled,
              text: btn.value,
              type: btn.type
            };
          }
          return null;
        });
        
        console.log('🔘 Submit button info:', buttonInfo);
      } else {
        console.log('❌ Submit button NOT found');
        
        // Look for other submit elements
        const submitElements = await page.$$eval('input[type="submit"], button[type="submit"], button', elements =>
          elements.map(el => ({
            tagName: el.tagName,
            type: el.type,
            value: el.value,
            textContent: el.textContent?.trim(),
            id: el.id,
            className: el.className
          }))
        );
        console.log('🔍 Found submit-like elements:', submitElements);
      }
      
    } catch (error) {
      console.log(`❌ Error checking submit button: ${error.message}`);
    }
    
    // Check for data table
    console.log('\n🔍 Checking for data table...');
    
    try {
      const table = await page.$('#adp');
      if (table) {
        console.log('✅ #adp table found');
        
        // Count rows
        const rowCount = await page.$$eval('#adp tbody tr', rows => rows.length);
        console.log(`📊 Table has ${rowCount} data rows`);
        
        if (rowCount > 0) {
          // Get sample row data
          const sampleData = await page.evaluate(() => {
            const firstRow = document.querySelector('#adp tbody tr:first-child');
            if (firstRow) {
              const cells = firstRow.querySelectorAll('td');
              return Array.from(cells).map(cell => cell.textContent.trim());
            }
            return null;
          });
          
          console.log('📋 Sample first row:', sampleData);
        }
        
      } else {
        console.log('❌ #adp table NOT found');
        
        // Look for other tables
        const tables = await page.$$eval('table', tables =>
          tables.map(table => ({
            id: table.id,
            className: table.className,
            rowCount: table.rows.length
          }))
        );
        console.log('🔍 Found tables:', tables);
      }
      
    } catch (error) {
      console.log(`❌ Error checking data table: ${error.message}`);
    }
    
    // Now let's try the actual form interactions if elements exist
    console.log('\n🚀 === ATTEMPTING FORM INTERACTIONS ===');
    
    // Step 1: Try to select dropdown
    try {
      console.log('🔍 Attempting to select RotoWire Online...');
      await page.waitForSelector('#draft_type', { timeout: 10000 });
      
      // Try different selection methods
      console.log('🔄 Method 1: Using page.select()...');
      try {
        const selectedValue = await page.select('#draft_type', 'RotoWire Online');
        console.log(`✅ Selected value: ${selectedValue}`);
      } catch (selectError) {
        console.log(`⚠️ page.select() failed: ${selectError.message}`);
        
        console.log('🔄 Method 2: Using page.evaluate()...');
        const manualSelect = await page.evaluate(() => {
          const select = document.getElementById('draft_type');
          if (select) {
            for (let i = 0; i < select.options.length; i++) {
              if (select.options[i].text.includes('RotoWire Online')) {
                select.selectedIndex = i;
                select.dispatchEvent(new Event('change', { bubbles: true }));
                return select.options[i].text;
              }
            }
          }
          return null;
        });
        
        if (manualSelect) {
          console.log(`✅ Manual selection successful: ${manualSelect}`);
        } else {
          console.log('❌ Manual selection failed');
        }
      }
      
      await randomDelay(1000, 2000);
      
    } catch (error) {
      console.log(`❌ Dropdown selection failed: ${error.message}`);
    }
    
    // Step 2: Try to set dates
    try {
      console.log('\n📅 Setting date range...');
      
      const endDate = new Date();
      const startDate = new Date();
      startDate.setDate(endDate.getDate() - 3);
      
      const formattedStartDate = formatDate(startDate);
      const formattedEndDate = formatDate(endDate);
      
      console.log(`📅 Target dates: ${formattedStartDate} to ${formattedEndDate}`);
      
      // Set start date
      await page.waitForSelector('#from_date', { timeout: 5000 });
      await page.click('#from_date', { clickCount: 3 });
      await page.type('#from_date', formattedStartDate, { delay: 100 });
      console.log(`✅ Start date set to: ${formattedStartDate}`);
      
      await randomDelay(500, 1000);
      
      // Set end date
      await page.waitForSelector('#to_date', { timeout: 5000 });
      await page.click('#to_date', { clickCount: 3 });
      await page.type('#to_date', formattedEndDate, { delay: 100 });
      console.log(`✅ End date set to: ${formattedEndDate}`);
      
      await randomDelay(1000, 2000);
      
    } catch (error) {
      console.log(`❌ Date setting failed: ${error.message}`);
    }
    
    // Step 3: Try to submit form
    try {
      console.log('\n🚀 Attempting form submission...');
      
      await page.waitForSelector('input[type="submit"][value="Submit"]', { timeout: 5000 });
      
      console.log('🔄 Clicking submit button...');
      
      // Wait for navigation after clicking
      await Promise.all([
        page.waitForNavigation({ waitUntil: 'domcontentloaded', timeout: 30000 }),
        page.click('input[type="submit"][value="Submit"]')
      ]);
      
      console.log('✅ Form submitted and page refreshed');
      
      // Wait for new data to load
      await randomDelay(3000, 5000);
      console.log('✅ Post-submit delay completed');
      
    } catch (error) {
      console.log(`❌ Form submission failed: ${error.message}`);
      console.log('🔄 Continuing with current page content...');
    }
    
    // Final check: Try to scrape data
    console.log('\n📊 === ATTEMPTING DATA SCRAPING ===');
    
    try {
      await page.waitForSelector('#adp tbody tr', { timeout: 10000 });
      
      const playerData = await page.evaluate(() => {
        const rows = document.querySelectorAll('#adp tbody tr');
        const data = [];
        
        console.log(`Found ${rows.length} rows in the table`);
        
        for (let i = 0; i < Math.min(rows.length, 5); i++) { // Only first 5 for testing
          const row = rows[i];
          const columns = row.querySelectorAll('td');
          
          if (columns.length > 1) {
            try {
              const playerLinkElement = columns[1].querySelector('a.PlayerLinkV');
              if (!playerLinkElement) continue;
              
              const playerName = playerLinkElement.textContent.trim();
              const team = columns[2].textContent.trim();
              const position = columns[3].textContent.trim();
              const adp = columns[4].textContent.trim();
              
              data.push({
                name: playerName,
                team: team,
                position: position,
                adp: adp,
                columnCount: columns.length
              });
              
            } catch (error) {
              console.log(`Error processing row ${i}:`, error.message);
            }
          }
        }
        
        return data;
      });
      
      console.log(`✅ Successfully scraped ${playerData.length} players (sample)`);
      console.log('\n📋 Sample data:');
      playerData.forEach((player, index) => {
        console.log(`   ${index + 1}. ${player.name} (${player.position}) - ${player.team} - ADP: ${player.adp}`);
      });
      
      // Save to CSV for verification
      if (playerData.length > 0) {
        const csvHeader = 'Name,Team,Position,ADP\n';
        const csvData = playerData.map(p => `"${p.name}","${p.team}","${p.position}","${p.adp}"`).join('\n');
        const csvContent = csvHeader + csvData;
        
        const csvPath = path.join(__dirname, 'nfc_adp_debug.csv');
        fs.writeFileSync(csvPath, csvContent);
        console.log(`💾 Debug data saved to: ${csvPath}`);
      }
      
    } catch (error) {
      console.log(`❌ Data scraping failed: ${error.message}`);
    }
    
    // Take a screenshot for debugging
    try {
      const screenshotPath = path.join(__dirname, 'nfc_debug_screenshot.png');
      await page.screenshot({ path: screenshotPath, fullPage: true });
      console.log(`📸 Debug screenshot saved to: ${screenshotPath}`);
    } catch (error) {
      console.log(`⚠️ Screenshot failed: ${error.message}`);
    }
    
    console.log('\n✅ Debug scraping completed!');
    
  } catch (error) {
    console.error('💥 Fatal error:', error.message);
    console.error(error.stack);
  } finally {
    if (browser) {
      await browser.close();
      console.log('🔚 Browser closed');
    }
  }
}

// Run the scraper
if (require.main === module) {
  scrapeNFCADP().catch(console.error);
}

module.exports = { scrapeNFCADP };