const puppeteer = require('puppeteer');
const fs = require('fs');
const path = require('path');

// Function to create timestamped filename
function getTimestampedFilename() {
    const now = new Date();
    const timestamp = now.toISOString()
        .replace(/[-:]/g, '')
        .replace(/\..+/, '')
        .replace('T', '_');
    return `sleeper_adp_${timestamp}.csv`;
}

// Function to convert array of objects to CSV
function arrayToCSV(data) {
    if (data.length === 0) return '';
    
    // Get headers from first object
    const headers = Object.keys(data[0]);
    const csvRows = [];
    
    // Add header row
    csvRows.push(headers.join(','));
    
    // Add data rows
    for (const row of data) {
        const values = headers.map(header => {
            const value = row[header];
            // Escape values that contain commas or quotes
            if (typeof value === 'string' && (value.includes(',') || value.includes('"'))) {
                return `"${value.replace(/"/g, '""')}"`;
            }
            return value;
        });
        csvRows.push(values.join(','));
    }
    
    return csvRows.join('\n');
}

// Function to scroll to bottom and load all content
async function autoScrollToBottom(page) {
    console.log('🔄 Scrolling to load all content...');
    
    try {
        // More robust scrolling with retry logic
        let previousHeight = 0;
        let currentHeight = await page.evaluate(() => document.body.scrollHeight);
        let attempts = 0;
        const maxAttempts = 20; // Prevent infinite loops
        
        while (previousHeight !== currentHeight && attempts < maxAttempts) {
            console.log(`📊 Scroll attempt ${attempts + 1}, page height: ${currentHeight}px`);
            
            previousHeight = currentHeight;
            
            // Scroll to bottom
            await page.evaluate(() => {
                window.scrollTo(0, document.body.scrollHeight);
            });
            
            // Wait for content to load
            await new Promise(resolve => setTimeout(resolve, 1500));
            
            // Check new height
            currentHeight = await page.evaluate(() => document.body.scrollHeight);
            attempts++;
        }
        
        console.log(`✅ Scrolling completed after ${attempts} attempts`);
        console.log(`📏 Final page height: ${currentHeight}px`);
        
        // Final wait for any remaining lazy loading
        await new Promise(resolve => setTimeout(resolve, 2000));
        console.log('✅ Finished scrolling');
        
    } catch (error) {
        console.error('⚠️  Scrolling error:', error.message);
        console.log('🔄 Continuing with current page content...');
    }
}

// Function to get random user agent
function getRandomUserAgent() {
    const userAgents = [
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36',
        'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
    ];
    return userAgents[Math.floor(Math.random() * userAgents.length)];
}

// Function to add random delay
function randomDelay(min = 1000, max = 3000) {
    const delay = Math.floor(Math.random() * (max - min + 1)) + min;
    return new Promise(resolve => setTimeout(resolve, delay));
}

// Main scraping function with retry logic
async function scrapeSleeperADP(maxRetries = 3) {
    console.log('🏈 Starting Sleeper ADP Scraper');
    console.log('='.repeat(50));
    
    let browser;
    let attempt = 1;
    
    while (attempt <= maxRetries) {
        try {
            console.log(`\n🔄 Attempt ${attempt}/${maxRetries}`);
            
            // Launch Puppeteer browser with enhanced options
            console.log('🚀 Launching browser...');
            browser = await puppeteer.launch({
                headless: 'new', // Use new headless mode
                args: [
                    '--no-sandbox',
                    '--disable-setuid-sandbox',
                    '--disable-dev-shm-usage',
                    '--disable-gpu',
                    '--disable-web-security',
                    '--disable-features=VizDisplayCompositor',
                    '--disable-extensions',
                    '--disable-plugins',
                    '--disable-images', // Faster loading
                    '--disable-javascript-harmony-shipping',
                    '--disable-background-networking',
                    '--disable-background-timer-throttling',
                    '--disable-backgrounding-occluded-windows',
                    '--disable-renderer-backgrounding',
                    '--disable-field-trial-config',
                    '--disable-ipc-flooding-protection',
                    '--no-first-run',
                    '--no-default-browser-check',
                    '--no-pings',
                    '--password-store=basic',
                    '--use-mock-keychain'
                ],
                timeout: 120000 // 2 minutes timeout for launch
            });
            console.log('✅ Browser launched successfully');
            
            const page = await browser.newPage();
            console.log('✅ New page created');
            
            // Enhanced page configuration
            await page.setViewport({ width: 1920, height: 1080 });
            console.log('✅ Viewport set');
            
            const userAgent = getRandomUserAgent();
            await page.setUserAgent(userAgent);
            console.log(`✅ User agent set: ${userAgent.substring(0, 50)}...`);
            
            // Set additional headers to look more human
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
            
            // Add random delay before navigation
            const preNavDelay = Math.floor(Math.random() * 2000) + 1000;
            console.log(`⏳ Pre-navigation delay: ${preNavDelay}ms`);
            await new Promise(resolve => setTimeout(resolve, preNavDelay));
            
            // Navigate to the URL with extended timeout
            const url = 'https://www.draftsharks.com/adp/ppr/sleeper/12';
            console.log(`🌐 Navigating to: ${url}`);
            console.log('⏳ This may take up to 2 minutes...');
            
            const navigationPromise = page.goto(url, { 
                waitUntil: 'domcontentloaded', // Less strict than networkidle0
                timeout: 120000 // 2 minutes
            });
            
            // Add progress indicator
            const progressInterval = setInterval(() => {
                console.log('⏳ Still loading...');
            }, 10000);
            
            await navigationPromise;
            clearInterval(progressInterval);
            console.log('✅ Page loaded successfully');
            
            // Add delay after page load
            await randomDelay(2000, 4000);
            console.log('✅ Post-load delay completed');
        
            // Wait for the table container to be present with retry logic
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
                    console.log(`⚠️  Table not found, retrying... (${tableRetries} attempts left)`);
                    if (tableRetries > 0) {
                        await randomDelay(3000, 5000);
                        // Try refreshing the page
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
            
            const playerData = await page.evaluate(() => {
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
                            continue; // Skip if any element is missing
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
                        
                        const positionRank = `${position}${positionRanks[position]}`;
                        
                        // Add to data array in database-ready format
                        data.push({
                            full_name: playerName,           // For fuzzy matching with nfl_players
                            overall_rank: parseInt(rank),    // Renamed from playerRank
                            position_rank: parseInt(positionRanks[position]), // Extract number from positionRank
                            Position: position,              // Keep for reference
                            Team: team,                      // Keep for reference
                            platform_id: 3,                 // Sleeper platform ID
                            season: 2025,                    // Current season
                            source_url: 'https://www.draftsharks.com/adp/ppr/sleeper/12',
                            note: `${position} from DraftSharks Sleeper ADP`
                        });
                        
                    } catch (error) {
                        console.log(`Error processing row ${i}:`, error.message);
                        continue; // Skip this row and continue
                    }
                }
            }
            
            return data;
        });
        
        console.log(`✅ Extracted ${playerData.length} players`);
        
        // Generate CSV filename with timestamp (database-ready format)
        const csvFilename = getTimestampedFilename().replace('sleeper_adp_', 'sleeper_adp_db_ready_');
        const csvPath = path.join(__dirname, csvFilename);
        
        // Convert data to CSV and save
        console.log('💾 Saving to CSV...');
        const csvContent = arrayToCSV(playerData);
        fs.writeFileSync(csvPath, csvContent, 'utf8');
        
        console.log(`✅ Data saved to: ${csvFilename}`);
        
        // Display some statistics
        console.log('\n📊 Statistics:');
        console.log(`   Total players: ${playerData.length}`);
        
        // Count by position
        const positionCounts = {};
        playerData.forEach(player => {
            positionCounts[player.Position] = (positionCounts[player.Position] || 0) + 1;
        });
        
        console.log('   Players by position:');
        Object.entries(positionCounts).forEach(([position, count]) => {
            console.log(`     ${position}: ${count}`);
        });
        
        // Show sample of first 5 players
        console.log('\n📋 Sample data (first 5 players):');
        playerData.slice(0, 5).forEach((player, index) => {
            console.log(`   ${index + 1}. ${player.full_name} (${player.Position}${player.position_rank}) - ${player.Team} - Overall: ${player.overall_rank}`);
        });
        
            return { 
                data: playerData, 
                filename: csvFilename,
                count: playerData.length 
            };
            
        } catch (error) {
            console.error(`❌ Attempt ${attempt} failed:`, error.message);
            
            if (browser) {
                await browser.close();
                console.log('🔚 Browser closed for retry');
                browser = null;
            }
            
            if (attempt === maxRetries) {
                console.error(`💥 All ${maxRetries} attempts failed. Final error:`, error.message);
                
                // Provide helpful debugging information
                console.log('\n🔧 Debugging suggestions:');
                console.log('1. Check your internet connection');
                console.log('2. Try running with headless: false to see what\'s happening');
                console.log('3. The website might be blocking automated requests');
                console.log('4. Try visiting the URL manually in a browser first:');
                console.log('   https://www.draftsharks.com/adp/ppr/sleeper/12');
                console.log('5. Consider using a VPN if the site is geo-blocked');
                
                throw error;
            }
            
            // Wait before retry
            const retryDelay = Math.floor(Math.random() * 5000) + 5000; // 5-10 seconds
            console.log(`⏳ Waiting ${retryDelay}ms before retry...`);
            await new Promise(resolve => setTimeout(resolve, retryDelay));
            
            attempt++;
        } finally {
            if (browser && attempt > maxRetries) {
                await browser.close();
                console.log('🔚 Browser closed');
            }
        }
    }
}

// Function to validate environment and dependencies
async function validateEnvironment() {
    try {
        // Check if required modules are available
        const puppeteerVersion = require('puppeteer/package.json').version;
        console.log(`✅ Puppeteer version: ${puppeteerVersion}`);
        return true;
    } catch (error) {
        console.error('❌ Missing dependencies. Please run: npm install puppeteer');
        return false;
    }
}

// Main execution function
async function main() {
    console.log('🏈 Sleeper ADP Data Scraper (JavaScript/Puppeteer)');
    console.log('================================================');
    
    try {
        // Validate environment
        const isValid = await validateEnvironment();
        if (!isValid) {
            process.exit(1);
        }
        
        // Run the scraper
        const result = await scrapeSleeperADP();
        
        console.log('\n🎉 Scraping completed successfully!');
        console.log(`📁 File saved: ${result.filename}`);
        console.log(`📊 Total records: ${result.count}`);
        
    } catch (error) {
        console.error('\n💥 Scraping failed:', error.message);
        process.exit(1);
    }
}

// Export functions for use in other modules
module.exports = {
    scrapeSleeperADP,
    arrayToCSV,
    getTimestampedFilename
};

// Run the script if called directly
if (require.main === module) {
    main();
}