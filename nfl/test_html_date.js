const puppeteer = require('puppeteer');

async function testHTMLDateFormat() {
  let browser;
  
  try {
    console.log('📅 Testing HTML Date Input Format');
    console.log('='.repeat(40));
    
    browser = await puppeteer.launch({
      headless: false,
      slowMo: 500,
      args: ['--no-sandbox', '--disable-setuid-sandbox']
    });
    
    const page = await browser.newPage();
    
    console.log('🌐 Navigating to NFC page...');
    await page.goto('https://nfc.shgn.com/adp/football', { 
      waitUntil: 'networkidle2',
      timeout: 30000 
    });
    
    console.log('✅ Page loaded');
    await new Promise(resolve => setTimeout(resolve, 3000));
    
    // Calculate dates (3 days ago to today)
    const endDate = new Date();
    const startDate = new Date();
    startDate.setDate(endDate.getDate() - 3);
    
    // Format for HTML date input (YYYY-MM-DD)
    const startDateFormatted = startDate.toISOString().split('T')[0];
    const endDateFormatted = endDate.toISOString().split('T')[0];
    
    console.log(`📅 Start Date (YYYY-MM-DD): ${startDateFormatted}`);
    console.log(`📅 End Date (YYYY-MM-DD): ${endDateFormatted}`);
    
    // Test setting the FROM date
    console.log('\n🔄 Setting FROM date using HTML date format...');
    
    const fromResult = await page.evaluate((dateValue) => {
      const input = document.getElementById('from_date');
      if (!input) return { success: false, error: 'from_date input not found' };
      
      console.log('Input type:', input.type);
      console.log('Current value before:', input.value);
      
      // Set the value
      input.value = dateValue;
      
      // Trigger events
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
      
      console.log('Value after setting:', input.value);
      
      return {
        success: true,
        inputType: input.type,
        valueBefore: '',
        valueAfter: input.value,
        expectedValue: dateValue
      };
    }, startDateFormatted);
    
    if (fromResult.success) {
      console.log('✅ FROM date setting result:');
      console.log(`   Input Type: ${fromResult.inputType}`);
      console.log(`   Expected: ${fromResult.expectedValue}`);
      console.log(`   Actual: ${fromResult.valueAfter}`);
      console.log(`   Match: ${fromResult.valueAfter === fromResult.expectedValue ? '✅ YES' : '❌ NO'}`);
    } else {
      console.log(`❌ FROM date failed: ${fromResult.error}`);
    }
    
    // Test setting the TO date
    console.log('\n🔄 Setting TO date using HTML date format...');
    
    const toResult = await page.evaluate((dateValue) => {
      const input = document.getElementById('to_date');
      if (!input) return { success: false, error: 'to_date input not found' };
      
      console.log('Input type:', input.type);
      console.log('Current value before:', input.value);
      
      // Set the value
      input.value = dateValue;
      
      // Trigger events
      input.dispatchEvent(new Event('input', { bubbles: true }));
      input.dispatchEvent(new Event('change', { bubbles: true }));
      
      console.log('Value after setting:', input.value);
      
      return {
        success: true,
        inputType: input.type,
        valueBefore: '',
        valueAfter: input.value,
        expectedValue: dateValue
      };
    }, endDateFormatted);
    
    if (toResult.success) {
      console.log('✅ TO date setting result:');
      console.log(`   Input Type: ${toResult.inputType}`);
      console.log(`   Expected: ${toResult.expectedValue}`);
      console.log(`   Actual: ${toResult.valueAfter}`);
      console.log(`   Match: ${toResult.valueAfter === toResult.expectedValue ? '✅ YES' : '❌ NO'}`);
    } else {
      console.log(`❌ TO date failed: ${toResult.error}`);
    }
    
    // Take screenshot
    await page.screenshot({ path: 'nfc_html_date_test.png', fullPage: true });
    console.log('📸 Screenshot saved as nfc_html_date_test.png');
    
    // Test 1: Select RotoWire Online first
    console.log('\n🎯 Testing RotoWire Online selection (value 522)...');
    
    const dropdownResult = await page.evaluate(() => {
      const select = document.getElementById('draft_type');
      if (!select) return { success: false, error: 'draft_type not found' };
      
      // Set to value 522 (RotoWire Online)
      select.value = '522';
      select.dispatchEvent(new Event('change', { bubbles: true }));
      
      return {
        success: true,
        value: select.value,
        selectedText: select.options[select.selectedIndex]?.text
      };
    });
    
    if (dropdownResult.success) {
      console.log(`✅ Dropdown set to: "${dropdownResult.selectedText}" (value: ${dropdownResult.value})`);
    } else {
      console.log(`❌ Dropdown failed: ${dropdownResult.error}`);
    }
    
    await new Promise(resolve => setTimeout(resolve, 1000));
    
    // Test 2: Submit the form
    console.log('\n🚀 Testing form submission...');
    
    try {
      const submitButton = await page.$('input[type="submit"][value="Submit"]');
      if (submitButton) {
        console.log('✅ Submit button found');
        
        // Submit and wait for navigation
        await Promise.all([
          page.waitForNavigation({ waitUntil: 'networkidle2', timeout: 30000 }),
          page.click('input[type="submit"][value="Submit"]')
        ]);
        
        console.log('✅ Form submitted successfully!');
        
        // Check for data
        await new Promise(resolve => setTimeout(resolve, 3000));
        const hasData = await page.$('#adp tbody tr');
        
        if (hasData) {
          const rowCount = await page.$$eval('#adp tbody tr', rows => rows.length);
          console.log(`📊 SUCCESS: Found ${rowCount} data rows!`);
          
          // Get sample data
          const sampleData = await page.evaluate(() => {
            const rows = document.querySelectorAll('#adp tbody tr');
            return Array.from(rows.slice(0, 3)).map(row => {
              const cells = row.querySelectorAll('td');
              return {
                rank: cells[0]?.textContent?.trim(),
                name: cells[1]?.textContent?.trim(),
                position: cells[2]?.textContent?.trim()
              };
            });
          });
          
          console.log('📋 Sample data:');
          sampleData.forEach((player, i) => {
            console.log(`   ${i + 1}. ${player.rank} - ${player.name} (${player.position})`);
          });
        } else {
          console.log('❌ No data found in table');
        }
        
        await page.screenshot({ path: 'nfc_final_result.png', fullPage: true });
        console.log('📸 Final result screenshot saved');
        
      } else {
        console.log('❌ Submit button not found');
      }
      
    } catch (error) {
      console.log(`❌ Form submission failed: ${error.message}`);
    }
    
    console.log('\n✅ === TEST COMPLETE ===');
    console.log('If successful, you should see:');
    console.log('  - Dates properly set in YYYY-MM-DD format');
    console.log('  - RotoWire Online selected');
    console.log('  - Data loaded after form submission');
    
    // Keep browser open for inspection
    console.log('\n⏳ Keeping browser open for 15 seconds...');
    await new Promise(resolve => setTimeout(resolve, 15000));
    
  } catch (error) {
    console.error(`💥 Error: ${error.message}`);
  } finally {
    if (browser) {
      await browser.close();
      console.log('🔚 Browser closed');
    }
  }
}

testHTMLDateFormat().catch(console.error);