const puppeteer = require('puppeteer');

async function testNFCAccess() {
  let browser;
  
  try {
    console.log('🏈 Testing NFC Website Access');
    console.log('='.repeat(40));
    
    browser = await puppeteer.launch({
      headless: false,
      slowMo: 500,
      args: ['--no-sandbox', '--disable-setuid-sandbox']
    });
    
    const page = await browser.newPage();
    
    // Basic navigation test
    console.log('🌐 Testing basic navigation...');
    await page.goto('https://nfc.shgn.com/adp/football', { 
      waitUntil: 'networkidle2',
      timeout: 30000 
    });
    
    console.log('✅ Page loaded');
    
    // Check page content
    const title = await page.title();
    console.log(`📄 Title: ${title}`);
    
    // Take screenshot
    await page.screenshot({ path: 'nfc_initial.png' });
    console.log('📸 Screenshot saved as nfc_initial.png');
    
    // Check for CAPTCHA or blocking
    const bodyText = await page.evaluate(() => document.body.innerText);
    if (bodyText.includes('Access Denied') || bodyText.includes('Cloudflare') || bodyText.includes('CAPTCHA')) {
      console.log('🚫 Site appears to be blocking automated access');
      console.log('💡 Try different user agent or headers');
    }
    
    // Look for the main elements we need
    console.log('\n🔍 Checking for required elements...');
    
    const elements = await page.evaluate(() => {
      return {
        draftType: !!document.getElementById('draft_type'),
        fromDate: !!document.getElementById('from_date'),
        toDate: !!document.getElementById('to_date'),
        submitBtn: !!document.querySelector('input[type="submit"][value="Submit"]'),
        adpTable: !!document.getElementById('adp'),
        hasSelectDropdowns: document.querySelectorAll('select').length,
        hasInputs: document.querySelectorAll('input').length,
        formCount: document.querySelectorAll('form').length
      };
    });
    
    console.log('📋 Element Check Results:');
    Object.entries(elements).forEach(([key, value]) => {
      console.log(`   ${key}: ${value ? '✅' : '❌'}`);
    });
    
    // If elements are missing, let's see what IS there
    if (!elements.draftType || !elements.fromDate) {
      console.log('\n🔍 Elements missing, checking page structure...');
      
      const pageStructure = await page.evaluate(() => {
        const selects = Array.from(document.querySelectorAll('select')).map(s => ({
          id: s.id,
          name: s.name,
          options: Array.from(s.options).map(o => o.text).slice(0, 3)
        }));
        
        const inputs = Array.from(document.querySelectorAll('input')).map(i => ({
          id: i.id,
          name: i.name,
          type: i.type,
          value: i.value
        }));
        
        return { selects, inputs: inputs.slice(0, 10) };
      });
      
      console.log('📋 Found selects:', pageStructure.selects);
      console.log('📋 Found inputs (first 10):', pageStructure.inputs);
    }
    
    // Wait a bit to see the page
    await new Promise(resolve => setTimeout(resolve, 5000));
    
  } catch (error) {
    console.error('❌ Error:', error.message);
  } finally {
    if (browser) {
      await browser.close();
    }
  }
}

testNFCAccess();