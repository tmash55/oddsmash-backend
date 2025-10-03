import { puppeteer } from '@pipedream/browsers';

export default defineComponent({
  name: "Yahoo ADP Scraper",
  description: "Scrapes Yahoo ADP data from DraftSharks and returns structured data",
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
      description: "Yahoo platform ID for database",
      default: 2
    }
  },

  async run({ steps, $ }) {
    console.log('🏈 Starting Yahoo ADP Scraper (Pipedream)');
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
    
    const autoScrollToBottom = async (page) => {
      console.log('🔄 Scrolling to load all content...');
      
      try {
        let previousHeight = 0;
        let currentHeight = await page.evaluate(() => document.body.scrollHeight);
        let attempts = 0;
        const maxScrollAttempts = 20;
        
        while (previousHeight !== currentHeight && attempts < maxScrollAttempts) {
          console.log(`📊 Scroll attempt ${attempts + 1}, page height: ${currentHeight}px`);
          
          previousHeight = currentHeight;
          
          await page.evaluate(() => {
            window.scrollTo(0, document.body.scrollHeight);
          });
          
          await new Promise(resolve => setTimeout(resolve, 1500));
          currentHeight = await page.evaluate(() => document.body.scrollHeight);
          attempts++;
        }
        
        console.log(`✅ Scrolling completed after ${attempts} attempts`);
        console.log(`📏 Final page height: ${currentHeight}px`);
        
        await new Promise(resolve => setTimeout(resolve, 2000));
        console.log('✅ Finished scrolling');
        
      } catch (error) {
        console.error('⚠️ Scrolling error:', error.message);
        console.log('🔄 Continuing with current page content...');
      }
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
        
        // Block unnecessary resources for faster loading
        await page.setRequestInterception(true);
        page.on('request', (request) => {
          const resourceType = request.resourceType();
          if (['image', 'stylesheet', 'font', 'media'].includes(resourceType)) {
            request.abort();
          } else {
            request.continue();
          }
        });
        console.log('✅ Request interception enabled (blocking images/CSS)');
        
        // Random delay before navigation
        const preNavDelay = Math.floor(Math.random() * 2000) + 1000;
        console.log(`⏳ Pre-navigation delay: ${preNavDelay}ms`);
        await new Promise(resolve => setTimeout(resolve, preNavDelay));
        
        // Navigate to the URL
        const url = 'https://www.draftsharks.com/adp/half-ppr/yahoo/12';
        console.log(`🌐 Navigating to: ${url}`);
        console.log('⏳ This may take up to 2 minutes...');
        
        await page.goto(url, { 
          waitUntil: 'domcontentloaded',
          timeout: 120000 
        });
        
        console.log('✅ Page loaded successfully');
        
        // Post-load delay
        await randomDelay(2000, 4000);
        console.log('✅ Post-load delay completed');
      
        // Wait for table container with retry logic
        console.log('🔍 Looking for table container...');
        let tableFound = false;
        let tableRetries = 3;
        
        while (!tableFound && tableRetries > 0) {
          try {
            await page.waitForSelector('#adp-table-container', { timeout: 15000 });
            tableFound = true;
            console.log('✅ Table container found');
          } catch (error) {
            tableRetries--;
            console.log(`⚠️ Table not found, retrying... (${tableRetries} attempts left)`);
            if (tableRetries > 0) {
              await randomDelay(3000, 5000);
              console.log('🔄 Refreshing page...');
              await page.reload({ waitUntil: 'domcontentloaded', timeout: 60000 });
              await randomDelay(2000, 4000);
            }
          }
        }
        
        if (!tableFound) {
          throw new Error('Table container not found after multiple attempts');
        }
        
        // Scroll to load all content
        await autoScrollToBottom(page);
        
        // Extract data from the table
        console.log('📊 Extracting player data...');
        
        const playerData = await page.evaluate((season, platformId) => {
          const container = document.getElementById('adp-table-container');
          if (!container) {
            throw new Error('Table container not found');
          }
          
          const table = container.querySelector('#adp-table');
          if (!table) {
            throw new Error('Table not found');
          }
          
          const rows = table.querySelectorAll('tr');
          const data = [];
          const positionRanks = {};
          
          // Skip header row (index 0)
          for (let i = 1; i < rows.length; i++) {
            const row = rows[i];
            const columns = row.querySelectorAll('td');
            
            if (columns.length > 1) {
              try {
                // Extract data from columns
                const rank = columns[1].textContent.trim();
                const nameElement = columns[2].querySelector('.name');
                const positionElement = columns[2].querySelector('.position');
                const teamElement = columns[2].querySelector('.team');
                
                if (!nameElement || !positionElement || !teamElement) {
                  continue;
                }
                
                let playerName = nameElement.textContent.trim();
                const position = positionElement.textContent.trim();
                const team = teamElement.textContent.trim();
                
                // Replace specific player names
                if (playerName === "Nathaniel Dell") {
                  playerName = "Tank Dell";
                } else if (playerName === "Gabriel Davis") {
                  playerName = "Gabe Davis";
                }
                
                // Skip if the position is DEF or K
                if (position === 'DEF' || position === 'K') {
                  continue;
                }
                
                // Calculate position rank
                if (!positionRanks[position]) {
                  positionRanks[position] = 1;
                } else {
                  positionRanks[position]++;
                }
                
                // Add to data array in database-ready format
                data.push({
                  full_name: playerName,
                  overall_rank: parseInt(rank),
                  position_rank: parseInt(positionRanks[position]),
                  Position: position,
                  Team: team,
                  platform_id: platformId,
                  season: season,
                  source_url: 'https://www.draftsharks.com/adp/half-ppr/yahoo/12',
                  note: `${position} from DraftSharks Yahoo ADP (Half-PPR)`,
                  scraped_at: new Date().toISOString()
                });
                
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
          console.log(`   ${index + 1}. ${player.full_name} (${player.Position}${player.position_rank}) - ${player.Team} - Overall: ${player.overall_rank}`);
        });
        
        // Return structured data for next workflow steps
        return {
          success: true,
          data: playerData,
          summary: {
            total_players: playerData.length,
            position_breakdown: positionCounts,
            source_url: 'https://www.draftsharks.com/adp/half-ppr/yahoo/12',
            scraped_at: new Date().toISOString(),
            season: this.season,
            platform_id: this.platformId,
            scoring_format: 'Half-PPR'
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