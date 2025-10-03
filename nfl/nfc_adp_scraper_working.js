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

const escapeCSV = (field) => {
  if (field === null || field === undefined) return '';
  const str = String(field);
  if (str.includes(',') || str.includes('"') || str.includes('\n')) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
};

const writeCSV = (data, filename) => {
  if (!data || data.length === 0) {
    console.log('⚠️ No data to write to CSV');
    return;
  }

  const headers = Object.keys(data[0]);
  const csvContent = [
    headers.join(','),
    ...data.map(row => headers.map(header => escapeCSV(row[header])).join(','))
  ].join('\n');

  fs.writeFileSync(filename, csvContent, 'utf8');
  console.log(`✅ CSV saved: ${filename} (${data.length} records)`);
};

async function scrapeNFCData() {
  let browser;
  
  try {
    console.log('🏈 NFC ADP Scraper - Production Version');
    console.log('='.repeat(50));
    
    browser = await puppeteer.launch({
      headless: true, // Headless for faster execution
      args: [
        '--no-sandbox',
        '--disable-setuid-sandbox',
        '--disable-web-security',
        '--disable-features=VizDisplayCompositor',
        '--disable-gpu',
        '--disable-dev-shm-usage'
      ],
      defaultViewport: { width: 1920, height: 1080 }
    });
    
    const page = await browser.newPage();
    
    // Set user agent and headers
    const userAgent = getRandomUserAgent();
    await page.setUserAgent(userAgent);
    console.log(`🔧 User agent set: ${userAgent.substring(0, 50)}...`);
    
    await page.setExtraHTTPHeaders({
      'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
      'Accept-Language': 'en-US,en;q=0.5',
      'Accept-Encoding': 'gzip, deflate, br',
      'DNT': '1',
      'Connection': 'keep-alive',
      'Upgrade-Insecure-Requests': '1',
    });
    
    // Navigate to the page
    console.log('🌐 Navigating to NFC ADP page...');
    await page.goto('https://nfc.shgn.com/adp/football', { 
      waitUntil: 'networkidle2',
      timeout: 60000 
    });
    
    console.log('✅ Page loaded successfully');
    await randomDelay(3000, 5000);
    
    // === STEP 1: SELECT ROTOWIRE ONLINE ===
    console.log('\n🎯 Step 1: Selecting RotoWire Online...');
    
    const dropdownResult = await page.evaluate(() => {
      const select = document.getElementById('draft_type');
      if (!select) return { success: false, error: 'draft_type dropdown not found' };
      
      // Set to value 522 (RotoWire Online)
      select.value = '522';
      select.dispatchEvent(new Event('change', { bubbles: true }));
      select.dispatchEvent(new Event('input', { bubbles: true }));
      
      return {
        success: true,
        value: select.value,
        selectedText: select.options[select.selectedIndex]?.text || 'Unknown'
      };
    });
    
    if (dropdownResult.success) {
      console.log(`✅ Dropdown set to: "${dropdownResult.selectedText}" (value: ${dropdownResult.value})`);
    } else {
      throw new Error(`Dropdown selection failed: ${dropdownResult.error}`);
    }
    
    await randomDelay(1000, 2000);
    
    // === STEP 2: SET DATE RANGE ===
    console.log('\n📅 Step 2: Setting date range...');
    
    // Calculate dates (3 days ago to today)
    const endDate = new Date();
    const startDate = new Date();
    startDate.setDate(endDate.getDate() - 3);
    
    // Format for HTML date input (YYYY-MM-DD)
    const startDateFormatted = startDate.toISOString().split('T')[0];
    const endDateFormatted = endDate.toISOString().split('T')[0];
    
    console.log(`📅 Date range: ${startDateFormatted} to ${endDateFormatted}`);
    
    // Set FROM date
    const fromDateResult = await page.evaluate((dateValue) => {
      const input = document.getElementById('from_date');
      if (!input) return { success: false, error: 'from_date input not found' };
      
      input.value = dateValue;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
      
      return {
        success: true,
        value: input.value,
        expectedValue: dateValue
      };
    }, startDateFormatted);
    
    if (fromDateResult.success) {
      console.log(`✅ FROM date set: ${fromDateResult.value}`);
    } else {
      throw new Error(`FROM date setting failed: ${fromDateResult.error}`);
    }
    
    // Set TO date
    const toDateResult = await page.evaluate((dateValue) => {
      const input = document.getElementById('to_date');
      if (!input) return { success: false, error: 'to_date input not found' };
      
      input.value = dateValue;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
      
      return {
        success: true,
        value: input.value,
        expectedValue: dateValue
      };
    }, endDateFormatted);
    
    if (toDateResult.success) {
      console.log(`✅ TO date set: ${toDateResult.value}`);
    } else {
      throw new Error(`TO date setting failed: ${toDateResult.error}`);
    }
    
    await randomDelay(1000, 2000);
    
    // === STEP 3: SUBMIT FORM ===
    console.log('\n🚀 Step 3: Submitting form...');
    
    const submitButton = await page.$('input[type=\"submit\"][value=\"Submit\"]');
    if (!submitButton) {
      throw new Error('Submit button not found');
    }
    
    console.log('✅ Submit button found, clicking...');
    
    // Submit and wait for navigation/reload
    try {
      await Promise.all([
        page.waitForNavigation({ waitUntil: 'networkidle2', timeout: 60000 }),
        page.click('input[type=\"submit\"][value=\"Submit\"]')
      ]);
      console.log('✅ Form submitted successfully');
    } catch (navError) {
      console.log(`⚠️ Navigation timeout, but form may have submitted: ${navError.message}`);
    }
    
    await randomDelay(3000, 5000);
    
    // === STEP 4: SCRAPE DATA ===
    console.log('\n📊 Step 4: Scraping ADP data...');
    
    // Wait for data table with more flexible approach
    console.log('🔍 Looking for data table...');
    
    let tableFound = false;
    let retries = 3;
    
    while (!tableFound && retries > 0) {
      try {
        await page.waitForSelector('#adp', { timeout: 10000 });
        console.log('✅ Found #adp table');
        
        // Check if it has data rows
        const hasRows = await page.$('#adp tbody tr');
        if (hasRows) {
          console.log('✅ Table has data rows');
          tableFound = true;
        } else {
          console.log('⚠️ Table found but no data rows yet, waiting...');
          await randomDelay(3000, 5000);
          retries--;
        }
      } catch (error) {
        console.log(`⚠️ Table not found yet, retries left: ${retries - 1}`);
        retries--;
        if (retries > 0) {
          await randomDelay(3000, 5000);
        }
      }
    }
    
    if (!tableFound) {
      throw new Error('Data table not found after multiple attempts');
    }
    
    const playerData = await page.evaluate(() => {
      const rows = document.querySelectorAll('#adp tbody tr');
      const data = [];
      const positionCounters = {};
      
      console.log(`Found ${rows.length} rows in the ADP table`);
      
      // Name replacements (from the working Pipedream version)
      const nameReplacements = {
        "Marvin Harrison": "Marvin Harrison Jr.",
        "Michael Pittman": "Michael Pittman Jr.",
        "Kenneth Walker": "Kenneth Walker III",
        "DJ Moore": "D.J. Moore",
        "DK Metcalf": "D.K. Metcalf",
        "Hollywood Brown": "Marquise Brown",
        "Brian Robinson": "Brian Robinson Jr.",
        "Tyrone Tracy": "Tyrone Tracy Jr.",
        "Brian Thomas": "Brian Thomas Jr.",
        "Nathaniel Dell": "Tank Dell",
        "Gabriel Davis": "Gabe Davis"
      };
      
      let rank = 1; // Overall rank counter
      
      for (let i = 0; i < rows.length; i++) {
        const row = rows[i];
        const columns = row.querySelectorAll('td');
        
        if (columns.length > 1) {
          try {
            // Extract player name from link (NFC specific structure)
            const playerLinkElement = columns[1].querySelector('a.PlayerLinkV') || 
                                    columns[1].querySelector('a') || 
                                    columns[1];
            
            if (!playerLinkElement) continue;
            
            let playerName = playerLinkElement.textContent.trim();
            
            // Apply name replacements
            if (nameReplacements[playerName]) {
              playerName = nameReplacements[playerName];
            }
            
            const team = columns[2]?.textContent?.trim() || '';
            const position = columns[3]?.textContent?.trim() || '';
            
            // Skip positions TK and TDSP (as in the Pipedream version)
            if (position === 'TK' || position === 'TDSP' || position === 'DEF' || position === 'K') {
              continue;
            }
            
            // Skip if no valid data
            if (!playerName || !position) continue;
            
            // Calculate position rank
            if (!positionCounters[position]) {
              positionCounters[position] = 0;
            }
            positionCounters[position]++;
            
            // Helper functions for conversion
            const convertToFloat = (value, defaultValue = 0.0) => {
              try {
                const parsed = parseFloat(value);
                return isNaN(parsed) ? defaultValue : parsed;
              } catch {
                return defaultValue;
              }
            };
            
            const convertToInt = (value, defaultValue = 0) => {
              try {
                const parsed = parseInt(value);
                return isNaN(parsed) ? defaultValue : parsed;
              } catch {
                return defaultValue;
              }
            };
            
            // Extract numeric values (columns may vary)
            const adp = convertToFloat(columns[4]?.textContent?.trim());
            const drafts = convertToInt(columns[5]?.textContent?.trim());
            const minPick = convertToInt(columns[6]?.textContent?.trim());
            const maxPick = convertToInt(columns[7]?.textContent?.trim());
            
            // Create player record
            const playerRecord = {
              full_name: playerName,
              overall_rank: rank,
              position_rank: positionCounters[position],
              Position: position,
              Team: team,
              platform_id: 4, // NFC platform ID
              season: 2025,
              source_url: 'https://nfc.shgn.com/adp/football',
              note: `${position} from NFC (SHGN) RotoWire Online ADP`,
              // NFC-specific fields
              platform_adp: adp > 0 ? adp : null,
              drafts_count: drafts > 0 ? drafts : null,
              min_pick: minPick > 0 ? minPick : null,
              max_pick: maxPick > 0 ? maxPick : null,
              scraped_at: new Date().toISOString()
            };
            
            data.push(playerRecord);
            rank++; // Increment overall rank
            
            if (data.length % 50 === 0) {
              console.log(`Processed ${data.length} players...`);
            }
            
          } catch (error) {
            console.log(`Error processing row ${i + 1}:`, error.message);
            continue;
          }
        }
      }
      
      return data;
    });
    
    console.log(`✅ Successfully scraped ${playerData.length} players`);
    
    if (playerData.length === 0) {
      throw new Error('No data was scraped from the table');
    }
    
    // === STEP 5: SAVE TO CSV ===
    console.log('\n💾 Step 5: Saving data to CSV...');
    
    const timestamp = new Date().toISOString().replace(/[:.]/g, '-').split('T')[0];
    const filename = `nfc_adp_data_${timestamp}.csv`;
    
    writeCSV(playerData, filename);
    
    // === STEP 6: DISPLAY SUMMARY ===
    console.log('\n📊 === SCRAPING SUMMARY ===');
    
    const positionCounts = {};
    playerData.forEach(player => {
      positionCounts[player.Position] = (positionCounts[player.Position] || 0) + 1;
    });
    
    console.log(`📈 Total players scraped: ${playerData.length}`);
    console.log('📋 Players by position:');
    Object.entries(positionCounts).forEach(([position, count]) => {
      console.log(`   ${position}: ${count}`);
    });
    
    console.log('\n🏆 Top 10 players:');
    playerData.slice(0, 10).forEach((player, index) => {
      console.log(`   ${index + 1}. ${player.full_name} (${player.Position}${player.position_rank}) - ${player.Team} - ADP: ${player.platform_adp || 'N/A'}`);
    });
    
    console.log(`\n💾 Data saved to: ${filename}`);
    console.log('🎯 Platform: NFC (SHGN) - RotoWire Online');
    console.log(`📅 Date range: ${startDateFormatted} to ${endDateFormatted}`);
    
    // Take final screenshot
    await page.screenshot({ path: 'nfc_final_success.png', fullPage: true });
    console.log('📸 Final screenshot saved: nfc_final_success.png');
    
    console.log('\n✅ === SCRAPING COMPLETE ===');
    console.log('Ready to integrate into Pipedream workflow!');
    
    // Keep browser open for a moment
    await new Promise(resolve => setTimeout(resolve, 5000));
    
    return {
      success: true,
      data: playerData,
      summary: {
        total_players: playerData.length,
        position_breakdown: positionCounts,
        source_url: 'https://nfc.shgn.com/adp/football',
        scraped_at: new Date().toISOString(),
        season: 2025,
        platform_id: 4,
        date_range: {
          from: startDateFormatted,
          to: endDateFormatted
        }
      },
      filename: filename
    };
    
  } catch (error) {
    console.error(`💥 Fatal error: ${error.message}`);
    
    // Take error screenshot
    if (browser) {
      try {
        const page = await browser.newPage();
        await page.screenshot({ path: 'nfc_error_screenshot.png', fullPage: true });
        console.log('📸 Error screenshot saved: nfc_error_screenshot.png');
      } catch (screenshotError) {
        console.log('⚠️ Could not take error screenshot');
      }
    }
    
    return {
      success: false,
      error: error.message,
      timestamp: new Date().toISOString()
    };
    
  } finally {
    if (browser) {
      await browser.close();
      console.log('🔚 Browser closed');
    }
  }
}

// Run the scraper
scrapeNFCData()
  .then(result => {
    if (result.success) {
      console.log('\n🎉 SUCCESS! NFC ADP data scraped and saved to CSV');
      console.log(`📁 File: ${result.filename}`);
      console.log(`📊 Records: ${result.summary.total_players}`);
    } else {
      console.log('\n❌ FAILED! Check error messages above');
    }
  })
  .catch(error => {
    console.error('💥 Unexpected error:', error.message);
  });