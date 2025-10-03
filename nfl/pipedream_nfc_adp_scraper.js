import { puppeteer } from '@pipedream/browsers';

export default defineComponent({
  name: "NFC ADP Scraper",
  description: "Scrapes NFC (SHGN) ADP data with dropdown selections and form submission",
  version: "0.1.0",
  
  props: {
    maxRetries: {
      type: "integer",
      label: "Max Retry Attempts",
      description: "Number of retry attempts if scraping fails",
      default: 3
    },
    season: {
      type: "integer", 
      label: "Season Year",
      description: "Fantasy season year",
      default: 2025
    },
    platformId: {
      type: "integer",
      label: "Platform ID", 
      description: "NFC platform ID for database",
      default: 7
    },
    daysBack: {
      type: "integer",
      label: "Days Back",
      description: "Number of days back from today for date range",
      default: 3
    }
  },

  async run({ steps, $ }) {
    console.log('🏈 Starting NFC ADP Scraper (Pipedream)');
    console.log('='.repeat(50));
    
    let browser;
    let attempt = 1;
    const maxRetries = this.maxRetries;
    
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

    const formatDateForHTML = (date) => {
      // HTML date input requires YYYY-MM-DD format
      return date.toISOString().split('T')[0];
    };
    
    // Main scraping logic with retry
    while (attempt <= maxRetries) {
      try {
        console.log(`\n🔄 Attempt ${attempt}/${maxRetries}`);
        
        // Launch Pipedream browser
        console.log('🚀 Launching browser...');
        browser = await puppeteer.browser();
        console.log('✅ Browser launched successfully');
        
        const page = await browser.newPage();
        console.log('✅ New page created');
        
        // Enhanced page configuration
        await page.setViewport({ width: 1920, height: 1080 });
        console.log('✅ Viewport set');
        
        const userAgent = getRandomUserAgent();
        await page.setUserAgent(userAgent);
        console.log(`✅ User agent set: ${userAgent.substring(0, 50)}...`);
        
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
        
        // Navigate to the URL
        const url = 'https://nfc.shgn.com/adp/football';
        console.log(`🌐 Navigating to: ${url}`);
        
        await page.goto(url, { 
          waitUntil: 'domcontentloaded',
          timeout: 60000 
        });
        
        console.log('✅ Page loaded successfully');
        
        // Wait for form elements to be ready
        await randomDelay(2000, 4000);
        console.log('✅ Initial page load delay completed');
        
        // Step 1: Select "RotoWire Online" from draft_type dropdown
        console.log('🔍 Looking for draft_type dropdown...');
        await page.waitForSelector('#draft_type', { timeout: 15000 });
        console.log('✅ Draft type dropdown found');
        
        // Select RotoWire Online using value "522"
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
          console.log(`✅ Selected "${dropdownResult.selectedText}" (value: ${dropdownResult.value})`);
        } else {
          throw new Error(`Dropdown selection failed: ${dropdownResult.error}`);
        }
        
        await randomDelay(1000, 2000);
        
        // Step 2: Set date range
        const endDate = new Date();
        const startDate = new Date();
        startDate.setDate(endDate.getDate() - this.daysBack);
        
        const formattedStartDate = formatDateForHTML(startDate);
        const formattedEndDate = formatDateForHTML(endDate);
        
        console.log(`📅 Setting date range: ${formattedStartDate} to ${formattedEndDate}`);
        
        // Set FROM date using HTML date format (YYYY-MM-DD)
        const fromDateResult = await page.evaluate((dateValue) => {
          const input = document.getElementById('from_date');
          if (!input) return { success: false, error: 'from_date input not found' };
          
          input.value = dateValue;
          input.dispatchEvent(new Event('input', { bubbles: true }));
          input.dispatchEvent(new Event('change', { bubbles: true }));
          
          return { success: true, value: input.value };
        }, formattedStartDate);
        
        if (fromDateResult.success) {
          console.log(`✅ FROM date set to: ${fromDateResult.value}`);
        } else {
          throw new Error(`FROM date setting failed: ${fromDateResult.error}`);
        }
        
        // Set TO date using HTML date format (YYYY-MM-DD)
        const toDateResult = await page.evaluate((dateValue) => {
          const input = document.getElementById('to_date');
          if (!input) return { success: false, error: 'to_date input not found' };
          
          input.value = dateValue;
          input.dispatchEvent(new Event('input', { bubbles: true }));
          input.dispatchEvent(new Event('change', { bubbles: true }));
          
          return { success: true, value: input.value };
        }, formattedEndDate);
        
        if (toDateResult.success) {
          console.log(`✅ TO date set to: ${toDateResult.value}`);
        } else {
          throw new Error(`TO date setting failed: ${toDateResult.error}`);
        }
        
        await randomDelay(1000, 2000);
        
        // Step 3: Submit the form
        console.log('🔍 Looking for submit button...');
        await page.waitForSelector('input[type="submit"][value="Submit"]', { timeout: 10000 });
        console.log('✅ Submit button found');
        
        // Click submit and wait for navigation
        console.log('🚀 Submitting form...');
        try {
          await Promise.all([
            page.waitForNavigation({ waitUntil: 'networkidle2', timeout: 30000 }),
            page.click('input[type="submit"][value="Submit"]')
          ]);
          console.log('✅ Form submitted and page reloaded');
        } catch (navError) {
          console.log(`⚠️ Navigation timeout, but form may have submitted: ${navError.message}`);
        }
        
        // Wait for data to load
        await randomDelay(3000, 5000);
        console.log('✅ Post-submit delay completed');
        
        // Step 4: Wait for and scrape the data table with flexible approach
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
        
        // Extract data from the table
        console.log('📊 Extracting player data...');
        
        const playerData = await page.evaluate((season, platformId) => {
          const rows = document.querySelectorAll('#adp tbody tr');
          const data = [];
          const positionCounters = {};
          
          // Name replacements (from your Python script)
          const nameReplacements = {
            "Marvin Harrison": "Marvin Harrison Jr.",
            "Michael Pittman": "Michael Pittman Jr.",
            "Kenneth Walker": "Kenneth Walker III",
            "DJ Moore": "D.J. Moore",
            "DK Metcalf": "D.K. Metcalf",
            "Hollywood Brown": "Marquise Brown",
            "Brian Robinson": "Brian Robinson Jr.",
            "Tyrone Tracy": "Tyrone Tracy Jr.",
            "Brian Thomas": "Brian Thomas Jr."
          };
          
          console.log(`Found ${rows.length} rows in the table`);
          
          let rank = 1; // Overall rank counter
          
          for (let i = 0; i < rows.length; i++) {
            const row = rows[i];
            const columns = row.querySelectorAll('td');
            
            if (columns.length > 1) {
              try {
                // Extract player name from link (NFC specific structure) - with fallbacks
                const playerLinkElement = columns[1].querySelector('a.PlayerLinkV') || 
                                        columns[1].querySelector('a') || 
                                        columns[1];
                
                if (!playerLinkElement) continue;
                
                let playerName = playerLinkElement.textContent.trim();
                
                // Apply name replacements
                if (nameReplacements[playerName]) {
                  playerName = nameReplacements[playerName];
                }
                
                const team = columns[2].textContent.trim();
                const position = columns[3].textContent.trim();
                
                // Skip positions TK and TDSP (as in your Python script)
                if (position === 'TK' || position === 'TDSP') {
                  continue;
                }
                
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
                  platform_id: platformId,
                  season: season,
                  source_url: 'https://nfc.shgn.com/adp/football',
                  note: `${position} from NFC RotoWire Online ADP`,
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
                console.log(`Error processing row ${i}:`, error.message);
                continue;
              }
            }
          }
          
          return data;
        }, this.season, this.platformId);
        
        console.log(`✅ Extracted ${playerData.length} players`);
        
        // **CRITICAL: Close browser before returning data**
        await browser.close();
        console.log('🔚 Browser closed successfully');
        browser = null; // Prevent double-close in catch block
        
        // Calculate statistics
        const positionCounts = {};
        playerData.forEach(player => {
          positionCounts[player.Position] = (positionCounts[player.Position] || 0) + 1;
        });
        
        console.log('\n📊 Statistics:');
        console.log(`   Total players: ${playerData.length}`);
        console.log('   Players by position:');
        Object.entries(positionCounts).forEach(([position, count]) => {
          console.log(`     ${position}: ${count}`);
        });
        
        // Show sample of first 5 players
        console.log('\n📋 Sample data (first 5 players):');
        playerData.slice(0, 5).forEach((player, index) => {
          console.log(`   ${index + 1}. ${player.full_name} (${player.Position}${player.position_rank}) - ${player.Team} - Overall: ${player.overall_rank} - ADP: ${player.platform_adp}`);
        });
        
        // Return structured data for next workflow steps
        return {
          success: true,
          data: playerData,
          summary: {
            total_players: playerData.length,
            position_breakdown: positionCounts,
            source_url: 'https://nfc.shgn.com/adp/football',
            draft_type: 'RotoWire Online',
            date_range: `${formatDateForHTML(new Date(Date.now() - this.daysBack * 24 * 60 * 60 * 1000))} to ${formatDateForHTML(new Date())}`,
            scraped_at: new Date().toISOString(),
            season: this.season,
            platform_id: this.platformId
          },
          // Include sample for debugging
          sample_players: playerData.slice(0, 5)
        };
        
      } catch (error) {
        console.error(`❌ Attempt ${attempt} failed:`, error.message);
        
        // **CRITICAL: Always close browser on error to prevent hanging**
        if (browser) {
          try {
            await browser.close();
            console.log('🔚 Browser closed after error');
          } catch (closeError) {
            console.error('⚠️ Error closing browser:', closeError.message);
          }
          browser = null;
        }
        
        if (attempt === maxRetries) {
          console.error(`💥 All ${maxRetries} attempts failed. Final error:`, error.message);
          
          // Return error structure for workflow handling
          return {
            success: false,
            error: error.message,
            attempts: maxRetries,
            debugging_suggestions: [
              'Check internet connection',
              'Website might be blocking automated requests',
              'Form elements might have changed',
              'Try again later - site may be temporarily unavailable',
              'Consider increasing maxRetries parameter'
            ]
          };
        }
        
        // Wait before retry
        const retryDelay = Math.floor(Math.random() * 5000) + 5000;
        console.log(`⏳ Waiting ${retryDelay}ms before retry...`);
        await new Promise(resolve => setTimeout(resolve, retryDelay));
        
        attempt++;
      }
    }
  }
});