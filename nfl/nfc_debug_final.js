const puppeteer = require('puppeteer');

async function debugNFCFinal() {
  let browser;
  
  try {
    console.log('🏈 NFC ADP Debug - Final Test');
    console.log('='.repeat(40));
    
    browser = await puppeteer.launch({
      headless: false, // Keep visible to see what happens
      slowMo: 1000,
      args: ['--no-sandbox', '--disable-setuid-sandbox'],
      defaultViewport: { width: 1920, height: 1080 }
    });
    
    const page = await browser.newPage();
    
    console.log('🌐 Navigating to NFC page...');
    await page.goto('https://nfc.shgn.com/adp/football', { 
      waitUntil: 'networkidle2',
      timeout: 30000 
    });
    
    console.log('✅ Page loaded');
    await new Promise(resolve => setTimeout(resolve, 3000));
    
    // 1. Select RotoWire Online
    console.log('\n🎯 Step 1: Selecting RotoWire Online...');
    const dropdownResult = await page.evaluate(() => {
      const select = document.getElementById('draft_type');
      if (!select) return { success: false, error: 'dropdown not found' };
      
      select.value = '522';
      select.dispatchEvent(new Event('change', { bubbles: true }));
      
      return {
        success: true,
        value: select.value,
        selectedText: select.options[select.selectedIndex]?.text
      };
    });
    
    console.log(`✅ Dropdown: ${dropdownResult.selectedText} (${dropdownResult.value})`);
    
    // 2. Set dates
    console.log('\n📅 Step 2: Setting dates...');
    const endDate = new Date();
    const startDate = new Date();
    startDate.setDate(endDate.getDate() - 3);
    
    const startDateFormatted = startDate.toISOString().split('T')[0];
    const endDateFormatted = endDate.toISOString().split('T')[0];
    
    console.log(`Dates: ${startDateFormatted} to ${endDateFormatted}`);
    
    const dateResults = await page.evaluate((start, end) => {
      const fromInput = document.getElementById('from_date');
      const toInput = document.getElementById('to_date');
      
      if (!fromInput || !toInput) {
        return { success: false, error: 'date inputs not found' };
      }
      
      fromInput.value = start;
      fromInput.dispatchEvent(new Event('input', { bubbles: true }));
      fromInput.dispatchEvent(new Event('change', { bubbles: true }));
      
      toInput.value = end;
      toInput.dispatchEvent(new Event('input', { bubbles: true }));
      toInput.dispatchEvent(new Event('change', { bubbles: true }));
      
      return {
        success: true,
        fromValue: fromInput.value,
        toValue: toInput.value
      };
    }, startDateFormatted, endDateFormatted);
    
    console.log(`✅ Dates set: FROM=${dateResults.fromValue}, TO=${dateResults.toValue}`);
    
    await new Promise(resolve => setTimeout(resolve, 2000));
    
    // 3. Submit form
    console.log('\n🚀 Step 3: Submitting form...');
    
    try {
      await Promise.all([
        page.waitForNavigation({ waitUntil: 'networkidle2', timeout: 30000 }),
        page.click('input[type=\"submit\"][value=\"Submit\"]')
      ]);
      console.log('✅ Form submitted and page reloaded');
    } catch (navError) {
      console.log(`⚠️ Navigation timeout, but form may have submitted: ${navError.message}`);
    }
    
    // 4. Wait and check for data
    console.log('\n📊 Step 4: Looking for data...');
    
    await new Promise(resolve => setTimeout(resolve, 5000));
    
    // Check page content
    const pageAnalysis = await page.evaluate(() => {
      const analysis = {
        hasAdpTable: !!document.getElementById('adp'),
        tableRowCount: 0,
        visibleTables: [],
        allTableIds: [],
        pageContent: document.body.innerText.substring(0, 500)
      };
      
      // Count rows in #adp table
      const adpTable = document.getElementById('adp');
      if (adpTable) {
        const rows = adpTable.querySelectorAll('tbody tr');
        analysis.tableRowCount = rows.length;
      }
      
      // Find all tables
      document.querySelectorAll('table').forEach((table, i) => {
        const id = table.id || `table-${i}`;
        const rowCount = table.querySelectorAll('tr').length;
        analysis.visibleTables.push({ id, rowCount });
        if (table.id) analysis.allTableIds.push(table.id);
      });
      
      return analysis;
    });
    
    console.log('📋 Page Analysis:');
    console.log(`   Has #adp table: ${pageAnalysis.hasAdpTable}`);
    console.log(`   ADP table rows: ${pageAnalysis.tableRowCount}`);
    console.log(`   All tables:`, pageAnalysis.visibleTables);
    console.log(`   Table IDs:`, pageAnalysis.allTableIds);
    
    // Take screenshot
    await page.screenshot({ path: 'nfc_debug_final.png', fullPage: true });
    console.log('📸 Screenshot saved: nfc_debug_final.png');
    
    // If we have data, try to extract some
    if (pageAnalysis.hasAdpTable && pageAnalysis.tableRowCount > 0) {
      console.log('\n🎯 Step 5: Extracting sample data...');
      
      const sampleData = await page.evaluate(() => {
        const rows = document.querySelectorAll('#adp tbody tr');
        const samples = [];
        
        for (let i = 0; i < Math.min(5, rows.length); i++) {
          const row = rows[i];
          const cells = row.querySelectorAll('td');
          
          if (cells.length > 0) {
            const sample = {
              cellCount: cells.length,
              data: []
            };
            
            for (let j = 0; j < Math.min(8, cells.length); j++) {
              sample.data.push(cells[j].textContent.trim());
            }
            
            samples.push(sample);
          }
        }
        
        return samples;
      });
      
      console.log('📋 Sample data structure:');
      sampleData.forEach((sample, i) => {
        console.log(`   Row ${i + 1} (${sample.cellCount} cells): [${sample.data.join(', ')}]`);
      });
      
      console.log('\n🎉 SUCCESS! Data extraction is possible');
    } else {
      console.log('\n❌ No data found in table');
      console.log('Page content preview:', pageAnalysis.pageContent);
    }
    
    // Keep browser open for manual inspection
    console.log('\n⏳ Keeping browser open for 30 seconds for manual inspection...');
    await new Promise(resolve => setTimeout(resolve, 30000));
    
  } catch (error) {
    console.error(`💥 Error: ${error.message}`);
  } finally {
    if (browser) {
      await browser.close();
      console.log('🔚 Browser closed');
    }
  }
}

debugNFCFinal().catch(console.error);