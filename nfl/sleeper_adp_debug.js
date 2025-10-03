const puppeteer = require('puppeteer');

// Debug version with visual browser and extensive logging
async function debugSleeperADP() {
    console.log('🔍 Sleeper ADP Debug Mode');
    console.log('=' * 40);
    console.log('This will open a visible browser window for debugging');
    
    let browser;
    
    try {
        // Launch with visible browser
        console.log('🚀 Launching visible browser...');
        browser = await puppeteer.launch({
            headless: false, // Visible browser
            devtools: true,  // Open dev tools
            slowMo: 250,     // Slow down actions
            args: [
                '--no-sandbox',
                '--disable-web-security',
                '--start-maximized'
            ],
            timeout: 30000
        });
        
        const page = await browser.newPage();
        await page.setViewport({ width: 1920, height: 1080 });
        
        // Set user agent
        await page.setUserAgent('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36');
        
        // Log all console messages from the page
        page.on('console', msg => {
            console.log('📺 PAGE LOG:', msg.text());
        });
        
        // Log all requests
        page.on('request', request => {
            console.log(`📤 REQUEST: ${request.method()} ${request.url()}`);
        });
        
        // Log all responses
        page.on('response', response => {
            console.log(`📥 RESPONSE: ${response.status()} ${response.url()}`);
        });
        
        // Log any errors
        page.on('pageerror', error => {
            console.error('💥 PAGE ERROR:', error.message);
        });
        
        const url = 'https://www.draftsharks.com/adp/ppr/sleeper/12';
        console.log(`🌐 Navigating to: ${url}`);
        console.log('👀 Watch the browser window...');
        
        // Try navigation with different strategies
        try {
            console.log('⏳ Attempting navigation...');
            await page.goto(url, { 
                waitUntil: 'domcontentloaded',
                timeout: 60000 
            });
            console.log('✅ Navigation completed');
        } catch (navError) {
            console.error('❌ Navigation failed:', navError.message);
            
            // Try alternative approach
            console.log('🔄 Trying alternative navigation...');
            await page.goto('https://www.draftsharks.com', { waitUntil: 'load', timeout: 30000 });
            await page.goto(url, { waitUntil: 'load', timeout: 60000 });
        }
        
        // Check if page loaded properly
        const title = await page.title();
        console.log('📄 Page title:', title);
        
        const currentUrl = page.url();
        console.log('🔗 Current URL:', currentUrl);
        
        // Wait a bit for user to observe
        console.log('⏳ Waiting 5 seconds for observation...');
        await new Promise(resolve => setTimeout(resolve, 5000));
        
        // Check for common blocking indicators
        const bodyText = await page.evaluate(() => document.body.innerText.toLowerCase());
        
        if (bodyText.includes('cloudflare') || bodyText.includes('checking your browser')) {
            console.log('🚫 Detected Cloudflare protection');
        }
        
        if (bodyText.includes('access denied') || bodyText.includes('blocked')) {
            console.log('🚫 Detected access blocking');
        }
        
        if (bodyText.includes('captcha')) {
            console.log('🚫 Detected CAPTCHA');
        }
        
        // Try to find the table
        console.log('🔍 Looking for table container...');
        
        try {
            await page.waitForSelector('#adp-table-container', { timeout: 10000 });
            console.log('✅ Table container found!');
            
            const tableExists = await page.evaluate(() => {
                const container = document.getElementById('adp-table-container');
                const table = container ? container.querySelector('#adp-table') : null;
                const rows = table ? table.querySelectorAll('tr') : [];
                
                return {
                    containerExists: !!container,
                    tableExists: !!table,
                    rowCount: rows.length
                };
            });
            
            console.log('📊 Table info:', tableExists);
            
        } catch (tableError) {
            console.log('❌ Table not found:', tableError.message);
            
            // List all elements with 'table' in their ID or class
            const tableElements = await page.evaluate(() => {
                const elements = document.querySelectorAll('*');
                const tableRelated = [];
                
                elements.forEach(el => {
                    if (el.id && el.id.toLowerCase().includes('table')) {
                        tableRelated.push({ type: 'id', value: el.id, tag: el.tagName });
                    }
                    if (el.className && el.className.toLowerCase().includes('table')) {
                        tableRelated.push({ type: 'class', value: el.className, tag: el.tagName });
                    }
                });
                
                return tableRelated.slice(0, 10); // First 10 matches
            });
            
            console.log('🔍 Found table-related elements:', tableElements);
        }
        
        // Screenshot for debugging
        console.log('📸 Taking screenshot...');
        await page.screenshot({ 
            path: 'debug_screenshot.png', 
            fullPage: true 
        });
        console.log('✅ Screenshot saved as debug_screenshot.png');
        
        console.log('\n🎯 Debug completed. Check the browser window and screenshot for insights.');
        console.log('⚠️  Browser will stay open for 30 seconds for manual inspection...');
        
        // Keep browser open for manual inspection
        await new Promise(resolve => setTimeout(resolve, 30000));
        
    } catch (error) {
        console.error('💥 Debug error:', error.message);
        console.error('Stack trace:', error.stack);
    } finally {
        if (browser) {
            console.log('🔚 Closing browser...');
            await browser.close();
        }
    }
}

// Run debug
if (require.main === module) {
    debugSleeperADP();
}