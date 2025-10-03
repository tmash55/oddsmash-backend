const puppeteer = require('puppeteer');

async function testNFCDateFields() {
  let browser;
  
  try {
    console.log('📅 NFC Date Fields Test');
    console.log('='.repeat(40));
    
    browser = await puppeteer.launch({
      headless: false,
      slowMo: 1000,
      args: ['--no-sandbox', '--disable-setuid-sandbox'],
      defaultViewport: { width: 1920, height: 1080 }
    });
    
    const page = await browser.newPage();
    
    // Navigate to the page
    console.log('🌐 Navigating to NFC ADP page...');
    await page.goto('https://nfc.shgn.com/adp/football', { 
      waitUntil: 'networkidle2',
      timeout: 30000 
    });
    
    console.log('✅ Page loaded successfully');
    await new Promise(resolve => setTimeout(resolve, 3000));
    
    // === ANALYZE DATE FIELD STRUCTURE ===
    console.log('\n🔍 === ANALYZING DATE FIELD STRUCTURE ===');
    
    const dateFieldStructure = await page.evaluate(() => {
      const analysis = {
        allInputs: [],
        fromDateContainer: null,
        toDateContainer: null,
        possibleDateInputs: []
      };
      
      // Get all input elements and their details
      document.querySelectorAll('input').forEach(input => {
        const inputInfo = {
          id: input.id,
          name: input.name,
          type: input.type,
          value: input.value,
          placeholder: input.placeholder,
          className: input.className,
          maxLength: input.maxLength,
          size: input.size,
          parentId: input.parentElement?.id,
          parentClass: input.parentElement?.className
        };
        
        analysis.allInputs.push(inputInfo);
        
        // Look for date-related inputs
        if (input.id?.includes('date') || input.name?.includes('date') || 
            input.id?.includes('from') || input.id?.includes('to') ||
            input.name?.includes('from') || input.name?.includes('to')) {
          analysis.possibleDateInputs.push(inputInfo);
        }
      });
      
      // Look specifically around the from_date and to_date areas
      const fromDateMain = document.getElementById('from_date');
      const toDateMain = document.getElementById('to_date');
      
      if (fromDateMain) {
        // Check if there are nearby inputs (MM/DD/YYYY structure)
        const container = fromDateMain.closest('td, div, span, form');
        if (container) {
          const nearbyInputs = container.querySelectorAll('input');
          analysis.fromDateContainer = {
            mainInput: {
              id: fromDateMain.id,
              value: fromDateMain.value,
              type: fromDateMain.type
            },
            nearbyInputs: Array.from(nearbyInputs).map(inp => ({
              id: inp.id,
              name: inp.name,
              value: inp.value,
              type: inp.type,
              maxLength: inp.maxLength,
              size: inp.size
            }))
          };
        }
      }
      
      if (toDateMain) {
        const container = toDateMain.closest('td, div, span, form');
        if (container) {
          const nearbyInputs = container.querySelectorAll('input');
          analysis.toDateContainer = {
            mainInput: {
              id: toDateMain.id,
              value: toDateMain.value,
              type: toDateMain.type
            },
            nearbyInputs: Array.from(nearbyInputs).map(inp => ({
              id: inp.id,
              name: inp.name,
              value: inp.value,
              type: inp.type,
              maxLength: inp.maxLength,
              size: inp.size
            }))
          };
        }
      }
      
      return analysis;
    });
    
    console.log('📋 ALL INPUT FIELDS:');
    dateFieldStructure.allInputs.forEach((input, i) => {
      if (input.id?.includes('date') || input.name?.includes('date')) {
        console.log(`  ${i + 1}. ID: "${input.id}", Name: "${input.name}", Type: "${input.type}", MaxLength: ${input.maxLength}, Size: ${input.size}`);
      }
    });
    
    console.log('\n📅 FROM DATE CONTAINER:');
    if (dateFieldStructure.fromDateContainer) {
      console.log('  Main Input:', dateFieldStructure.fromDateContainer.mainInput);
      console.log('  Nearby Inputs:');
      dateFieldStructure.fromDateContainer.nearbyInputs.forEach((inp, i) => {
        console.log(`    ${i + 1}. ID: "${inp.id}", Name: "${inp.name}", MaxLength: ${inp.maxLength}, Size: ${inp.size}`);
      });
    }
    
    console.log('\n📅 TO DATE CONTAINER:');
    if (dateFieldStructure.toDateContainer) {
      console.log('  Main Input:', dateFieldStructure.toDateContainer.mainInput);
      console.log('  Nearby Inputs:');
      dateFieldStructure.toDateContainer.nearbyInputs.forEach((inp, i) => {
        console.log(`    ${i + 1}. ID: "${inp.id}", Name: "${inp.name}", MaxLength: ${inp.maxLength}, Size: ${inp.size}`);
      });
    }
    
    // Take screenshot to see current state
    await page.screenshot({ path: 'nfc_date_analysis.png', fullPage: true });
    console.log('📸 Date analysis screenshot saved');
    
    // === TEST DATE INPUT STRATEGY ===
    console.log('\n🎯 === TESTING DATE INPUT STRATEGY ===');
    
    // Calculate target dates
    const endDate = new Date();
    const startDate = new Date();
    startDate.setDate(endDate.getDate() - 3);
    
    const startMonth = String(startDate.getMonth() + 1).padStart(2, '0');
    const startDay = String(startDate.getDate()).padStart(2, '0');
    const startYear = String(startDate.getFullYear());
    
    const endMonth = String(endDate.getMonth() + 1).padStart(2, '0');
    const endDay = String(endDate.getDate()).padStart(2, '0');
    const endYear = String(endDate.getFullYear());
    
    console.log(`📅 Target Start Date: ${startMonth}/${startDay}/${startYear}`);
    console.log(`📅 Target End Date: ${endMonth}/${endDay}/${endYear}`);
    
    // Strategy 1: Try to input MM/DD/YYYY format directly into from_date
    console.log('\n🔄 Strategy 1: Direct MM/DD/YYYY input into #from_date...');
    
    try {
      await page.focus('#from_date');
      await page.click('#from_date', { clickCount: 3 }); // Select all existing content
      
      // Try inputting in MM/DD/YYYY format
      const fullFromDate = `${startMonth}/${startDay}/${startYear}`;
      await page.type('#from_date', fullFromDate, { delay: 200 });
      
      console.log(`✅ Typed "${fullFromDate}" into from_date field`);
      
      // Check what actually got entered
      const fromResult = await page.evaluate(() => {
        const input = document.getElementById('from_date');
        return input ? input.value : 'NOT FOUND';
      });
      
      console.log(`📊 Result in from_date field: "${fromResult}"`);
      
    } catch (error) {
      console.log(`❌ Strategy 1 failed: ${error.message}`);
    }
    
    await new Promise(resolve => setTimeout(resolve, 2000));
    await page.screenshot({ path: 'nfc_date_strategy1.png', fullPage: true });
    
    // Strategy 2: Try Tab navigation to move between MM/DD/YYYY fields
    console.log('\n🔄 Strategy 2: Tab navigation method...');
    
    try {
      // Clear and try again with tab navigation
      await page.focus('#from_date');
      await page.click('#from_date', { clickCount: 3 });
      await page.keyboard.press('Delete');
      
      // Start with day first (as user suggested)
      console.log(`🔄 Typing day first: ${startDay}`);
      await page.type('#from_date', startDay, { delay: 300 });
      
      console.log('🔄 Pressing Tab to move to next field...');
      await page.keyboard.press('Tab');
      await new Promise(resolve => setTimeout(resolve, 500));
      
      console.log(`🔄 Typing month: ${startMonth}`);
      await page.keyboard.type(startMonth, { delay: 300 });
      
      console.log('🔄 Pressing Tab to move to year field...');
      await page.keyboard.press('Tab');
      await new Promise(resolve => setTimeout(resolve, 500));
      
      console.log(`🔄 Typing year: ${startYear}`);
      await page.keyboard.type(startYear, { delay: 300 });
      
      // Check result
      const tabResult = await page.evaluate(() => {
        const input = document.getElementById('from_date');
        return input ? input.value : 'NOT FOUND';
      });
      
      console.log(`📊 Tab method result: "${tabResult}"`);
      
    } catch (error) {
      console.log(`❌ Strategy 2 failed: ${error.message}`);
    }
    
    await new Promise(resolve => setTimeout(resolve, 2000));
    await page.screenshot({ path: 'nfc_date_strategy2.png', fullPage: true });
    
    // Strategy 3: Try clicking specific positions within the input field
    console.log('\n🔄 Strategy 3: Click positioning method...');
    
    try {
      await page.focus('#from_date');
      await page.click('#from_date', { clickCount: 3 });
      await page.keyboard.press('Delete');
      
      // Get the input field's bounding box
      const inputBox = await page.$eval('#from_date', el => {
        const rect = el.getBoundingClientRect();
        return {
          x: rect.x,
          y: rect.y,
          width: rect.width,
          height: rect.height
        };
      });
      
      console.log(`📐 Input field dimensions:`, inputBox);
      
      // Click at the beginning of the input (where DD should be)
      const leftPosition = inputBox.x + 5; // Small offset from left edge
      const centerY = inputBox.y + (inputBox.height / 2);
      
      console.log(`🖱️ Clicking at beginning of input field (${leftPosition}, ${centerY})`);
      await page.mouse.click(leftPosition, centerY);
      
      console.log(`🔄 Typing full date with slashes: ${startMonth}/${startDay}/${startYear}`);
      await page.keyboard.type(`${startMonth}/${startDay}/${startYear}`, { delay: 200 });
      
      const clickResult = await page.evaluate(() => {
        const input = document.getElementById('from_date');
        return input ? input.value : 'NOT FOUND';
      });
      
      console.log(`📊 Click positioning result: "${clickResult}"`);
      
    } catch (error) {
      console.log(`❌ Strategy 3 failed: ${error.message}`);
    }
    
    await new Promise(resolve => setTimeout(resolve, 2000));
    await page.screenshot({ path: 'nfc_date_strategy3.png', fullPage: true });
    
    // Show final results
    console.log('\n📊 === FINAL RESULTS ===');
    const finalFromValue = await page.evaluate(() => {
      const input = document.getElementById('from_date');
      return input ? input.value : 'NOT FOUND';
    });
    
    console.log(`📅 Final from_date value: "${finalFromValue}"`);
    
    console.log('\n✅ === DATE TEST COMPLETE ===');
    console.log('Check these files for visual confirmation:');
    console.log('  - nfc_date_analysis.png (initial analysis)');
    console.log('  - nfc_date_strategy1.png (after strategy 1)');
    console.log('  - nfc_date_strategy2.png (after strategy 2)');
    console.log('  - nfc_date_strategy3.png (after strategy 3)');
    
    // Keep browser open for manual inspection
    console.log('\n⏳ Browser will stay open for 20 seconds for manual inspection...');
    await new Promise(resolve => setTimeout(resolve, 20000));
    
  } catch (error) {
    console.error(`💥 Fatal error: ${error.message}`);
  } finally {
    if (browser) {
      await browser.close();
      console.log('🔚 Browser closed');
    }
  }
}

// Run the test
testNFCDateFields().catch(console.error);