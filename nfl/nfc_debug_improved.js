const puppeteer = require('puppeteer');

async function debugNFCForm() {
  let browser;
  
  try {
    console.log('🏈 NFC Form Debug - Improved Version');
    console.log('='.repeat(50));
    
    browser = await puppeteer.launch({
      headless: false,
      slowMo: 1000,
      args: ['--no-sandbox', '--disable-setuid-sandbox', '--disable-web-security'],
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
    
    // Take initial screenshot
    await page.screenshot({ path: 'nfc_debug_1_initial.png', fullPage: true });
    console.log('📸 Initial screenshot saved');
    
    // === STEP 1: ANALYZE PAGE STRUCTURE ===
    console.log('\n🔍 === ANALYZING PAGE STRUCTURE ===');
    
    // Look for all form elements
    const formElements = await page.evaluate(() => {
      const elements = {
        selects: [],
        inputs: [],
        buttons: []
      };
      
      // Find all select elements
      document.querySelectorAll('select').forEach(select => {
        const options = Array.from(select.options).map(opt => ({
          value: opt.value,
          text: opt.textContent.trim()
        }));
        
        elements.selects.push({
          id: select.id,
          name: select.name,
          className: select.className,
          options: options
        });
      });
      
      // Find all input elements
      document.querySelectorAll('input').forEach(input => {
        elements.inputs.push({
          id: input.id,
          name: input.name,
          type: input.type,
          value: input.value,
          placeholder: input.placeholder,
          className: input.className
        });
      });
      
      // Find all buttons and submit elements
      document.querySelectorAll('button, input[type="submit"]').forEach(btn => {
        elements.buttons.push({
          id: btn.id,
          type: btn.type,
          value: btn.value,
          textContent: btn.textContent?.trim(),
          className: btn.className
        });
      });
      
      return elements;
    });
    
    console.log('📋 SELECT ELEMENTS:');
    formElements.selects.forEach((select, i) => {
      console.log(`  ${i + 1}. ID: "${select.id}", Name: "${select.name}"`);
      if (select.id === 'draft_type') {
        console.log('     🎯 DRAFT TYPE OPTIONS:');
        select.options.forEach((opt, j) => {
          const isRotoWire = opt.text.includes('RotoWire');
          console.log(`       ${j + 1}. "${opt.text}" (value: "${opt.value}") ${isRotoWire ? '← TARGET!' : ''}`);
        });
      }
    });
    
    console.log('\n📝 INPUT ELEMENTS:');
    formElements.inputs.forEach((input, i) => {
      const isDateField = input.id?.includes('date') || input.name?.includes('date');
      console.log(`  ${i + 1}. ID: "${input.id}", Name: "${input.name}", Type: "${input.type}" ${isDateField ? '← DATE FIELD!' : ''}`);
    });
    
    console.log('\n🔘 BUTTON ELEMENTS:');
    formElements.buttons.forEach((btn, i) => {
      console.log(`  ${i + 1}. ID: "${btn.id}", Type: "${btn.type}", Value: "${btn.value}", Text: "${btn.textContent}"`);
    });
    
    // === STEP 2: TRY TO SELECT ROTOWIRE ===
    console.log('\n🎯 === SELECTING ROTOWIRE ONLINE ===');
    
    try {
      // Look for the draft_type dropdown specifically
      const draftTypeExists = await page.$('#draft_type');
      if (draftTypeExists) {
        console.log('✅ Found #draft_type dropdown');
        
        // Try to select RotoWire Online (value "522" based on user confirmation)
        console.log('🔄 Attempting to select RotoWire Online (value: 522)...');
        
        const selectionResult = await page.evaluate(() => {
          const select = document.getElementById('draft_type');
          if (!select) return { success: false, error: 'Select not found' };
          
          // First, try to find RotoWire Online by text
          let targetOption = null;
          for (let i = 0; i < select.options.length; i++) {
            if (select.options[i].text.includes('RotoWire Online')) {
              targetOption = select.options[i];
              break;
            }
          }
          
          // If not found by text, try value "522" directly
          if (!targetOption) {
            for (let i = 0; i < select.options.length; i++) {
              if (select.options[i].value === '522') {
                targetOption = select.options[i];
                break;
              }
            }
          }
          
          if (!targetOption) {
            return { success: false, error: 'RotoWire Online option not found (neither by text nor value 522)' };
          }
          
          // Set the value using multiple methods for reliability
          select.value = targetOption.value;
          select.selectedIndex = targetOption.index;
          
          // Trigger change events
          select.dispatchEvent(new Event('change', { bubbles: true }));
          select.dispatchEvent(new Event('input', { bubbles: true }));
          
          return { 
            success: true, 
            selectedValue: targetOption.value,
            selectedText: targetOption.text,
            selectedIndex: targetOption.index,
            currentValue: select.value,
            currentSelectedIndex: select.selectedIndex
          };
        });
        
        if (selectionResult.success) {
          console.log(`✅ RotoWire Online selected successfully!`);
          console.log(`   Value: "${selectionResult.selectedValue}"`);
          console.log(`   Text: "${selectionResult.selectedText}"`);
          console.log(`   Index: ${selectionResult.selectedIndex}`);
          console.log(`   Current Value: "${selectionResult.currentValue}"`);
          console.log(`   Current Index: ${selectionResult.currentSelectedIndex}`);
          
          // Verify the selection stuck
          if (selectionResult.selectedValue === '522') {
            console.log('🎯 CONFIRMED: Value 522 (RotoWire Online) is selected!');
          } else {
            console.log(`⚠️ WARNING: Expected value 522, but got "${selectionResult.selectedValue}"`);
          }
        } else {
          console.log(`❌ Selection failed: ${selectionResult.error}`);
        }
        
      } else {
        console.log('❌ #draft_type dropdown not found!');
      }
      
    } catch (error) {
      console.log(`❌ Error selecting RotoWire: ${error.message}`);
    }
    
    // Take screenshot after dropdown selection
    await page.screenshot({ path: 'nfc_debug_2_dropdown.png', fullPage: true });
    console.log('📸 Post-dropdown screenshot saved');
    
    // === STEP 3: ANALYZE DATE FIELDS ===
    console.log('\n📅 === ANALYZING DATE FIELDS ===');
    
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
    
    // Look for date field structure
    const dateFieldAnalysis = await page.evaluate(() => {
      const analysis = {
        fromDateField: null,
        toDateField: null,
        possibleDateFields: []
      };
      
      // Look for the main date inputs
      const fromDate = document.getElementById('from_date');
      const toDate = document.getElementById('to_date');
      
      if (fromDate) {
        analysis.fromDateField = {
          id: fromDate.id,
          type: fromDate.type,
          value: fromDate.value,
          placeholder: fromDate.placeholder,
          tagName: fromDate.tagName
        };
      }
      
      if (toDate) {
        analysis.toDateField = {
          id: toDate.id,
          type: toDate.type,
          value: toDate.value,
          placeholder: toDate.placeholder,
          tagName: toDate.tagName
        };
      }
      
      // Look for any input that might be date-related
      document.querySelectorAll('input').forEach(input => {
        if (input.id?.includes('date') || input.name?.includes('date') || 
            input.type === 'date' || input.placeholder?.includes('date')) {
          analysis.possibleDateFields.push({
            id: input.id,
            name: input.name,
            type: input.type,
            value: input.value,
            placeholder: input.placeholder
          });
        }
      });
      
      return analysis;
    });
    
    console.log('📅 DATE FIELD ANALYSIS:');
    console.log('   From Date Field:', dateFieldAnalysis.fromDateField);
    console.log('   To Date Field:', dateFieldAnalysis.toDateField);
    console.log('   All Possible Date Fields:', dateFieldAnalysis.possibleDateFields);
    
    // === STEP 4: TRY TO SET DATES ===
    console.log('\n📝 === SETTING DATE FIELDS ===');
    
    try {
      if (dateFieldAnalysis.fromDateField) {
        console.log('🔄 Setting FROM date...');
        
        // HTML date input requires YYYY-MM-DD format
        const fromDateString = `${startYear}-${startMonth}-${startDay}`;
        console.log(`📅 Using HTML date format: ${fromDateString}`);
        
        await page.focus('#from_date');
        await page.evaluate((dateValue) => {
          const input = document.getElementById('from_date');
          if (input) {
            input.value = dateValue;
            input.dispatchEvent(new Event('input', { bubbles: true }));
            input.dispatchEvent(new Event('change', { bubbles: true }));
          }
        }, fromDateString);
        
        console.log(`✅ FROM date set to: ${fromDateString}`);
        
        // Verify the value was set
        const verifyFrom = await page.evaluate(() => {
          const input = document.getElementById('from_date');
          return input ? input.value : 'NOT FOUND';
        });
        console.log(`📊 Verification - FROM date value: "${verifyFrom}"`);
      }
      
      if (dateFieldAnalysis.toDateField) {
        console.log('🔄 Setting TO date...');
        
        // HTML date input requires YYYY-MM-DD format
        const toDateString = `${endYear}-${endMonth}-${endDay}`;
        console.log(`📅 Using HTML date format: ${toDateString}`);
        
        await page.focus('#to_date');
        await page.evaluate((dateValue) => {
          const input = document.getElementById('to_date');
          if (input) {
            input.value = dateValue;
            input.dispatchEvent(new Event('input', { bubbles: true }));
            input.dispatchEvent(new Event('change', { bubbles: true }));
          }
        }, toDateString);
        
        console.log(`✅ TO date set to: ${toDateString}`);
        
        // Verify the value was set
        const verifyTo = await page.evaluate(() => {
          const input = document.getElementById('to_date');
          return input ? input.value : 'NOT FOUND';
        });
        console.log(`📊 Verification - TO date value: "${verifyTo}"`);
      }
      
    } catch (error) {
      console.log(`❌ Error setting dates: ${error.message}`);
    }
    
    // Take screenshot after date setting
    await page.screenshot({ path: 'nfc_debug_3_dates.png', fullPage: true });
    console.log('📸 Post-date screenshot saved');
    
    // === STEP 5: TRY FORM SUBMISSION ===
    console.log('\n🚀 === FORM SUBMISSION ===');
    
    try {
      const submitButton = await page.$('input[type="submit"][value="Submit"]');
      if (submitButton) {
        console.log('✅ Submit button found');
        console.log('🔄 Clicking submit...');
        
        // Wait for the page to navigate/reload after submit
        await Promise.all([
          page.waitForNavigation({ waitUntil: 'networkidle2', timeout: 30000 }),
          page.click('input[type="submit"][value="Submit"]')
        ]);
        
        console.log('✅ Form submitted successfully!');
        
        // Wait for data to load
        await new Promise(resolve => setTimeout(resolve, 3000));
        
        // Take final screenshot
        await page.screenshot({ path: 'nfc_debug_4_final.png', fullPage: true });
        console.log('📸 Final screenshot saved');
        
        // Quick check for data
        const hasData = await page.$('#adp tbody tr');
        console.log(`📊 Data table ${hasData ? 'HAS' : 'DOES NOT HAVE'} rows`);
        
        if (hasData) {
          const rowCount = await page.$$eval('#adp tbody tr', rows => rows.length);
          console.log(`📊 Found ${rowCount} data rows in table`);
          
          // Show first few rows for verification
          const sampleData = await page.evaluate(() => {
            const rows = document.querySelectorAll('#adp tbody tr');
            const samples = [];
            
            for (let i = 0; i < Math.min(3, rows.length); i++) {
              const cells = rows[i].querySelectorAll('td');
              if (cells.length >= 3) {
                samples.push({
                  rank: cells[0]?.textContent?.trim(),
                  name: cells[1]?.textContent?.trim(),
                  position: cells[2]?.textContent?.trim()
                });
              }
            }
            
            return samples;
          });
          
          console.log('📋 SAMPLE DATA:');
          sampleData.forEach((player, i) => {
            console.log(`   ${i + 1}. Rank: ${player.rank}, Name: ${player.name}, Position: ${player.position}`);
          });
        }
        
      } else {
        console.log('❌ Submit button not found');
      }
      
    } catch (error) {
      console.log(`❌ Form submission error: ${error.message}`);
    }
    
    console.log('\n✅ === DEBUG COMPLETE ===');
    console.log('Check the following files for visual confirmation:');
    console.log('  - nfc_debug_1_initial.png (initial page load)');
    console.log('  - nfc_debug_2_dropdown.png (after dropdown selection)');
    console.log('  - nfc_debug_3_dates.png (after date setting)');
    console.log('  - nfc_debug_4_final.png (after form submission)');
    
    // Keep browser open for manual inspection
    console.log('\n⏳ Browser will stay open for 30 seconds for manual inspection...');
    await new Promise(resolve => setTimeout(resolve, 30000));
    
  } catch (error) {
    console.error(`💥 Fatal error: ${error.message}`);
  } finally {
    if (browser) {
      await browser.close();
      console.log('🔚 Browser closed');
    }
  }
}

// Run the debug
debugNFCForm().catch(console.error);