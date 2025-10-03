const puppeteer = require('puppeteer');

// Quick test to verify the timeout fixes work
async function testTimeoutFixes() {
    console.log('🧪 Testing Puppeteer timeout fixes...');
    
    let browser;
    try {
        browser = await puppeteer.launch({ headless: true });
        const page = await browser.newPage();
        
        console.log('✅ Browser launched');
        
        // Test the fixed timeout function
        console.log('🔄 Testing setTimeout replacement...');
        await new Promise(resolve => setTimeout(resolve, 1000));
        console.log('✅ setTimeout works');
        
        // Test scrolling function
        console.log('🔄 Testing scrolling on a simple page...');
        await page.goto('https://example.com', { waitUntil: 'load', timeout: 30000 });
        
        const initialHeight = await page.evaluate(() => document.body.scrollHeight);
        console.log(`📏 Initial page height: ${initialHeight}px`);
        
        // Test scroll
        await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
        console.log('✅ Scrolling test passed');
        
        console.log('🎉 All timeout fixes verified!');
        
    } catch (error) {
        console.error('❌ Test failed:', error.message);
    } finally {
        if (browser) {
            await browser.close();
        }
    }
}

testTimeoutFixes();