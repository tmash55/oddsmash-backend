import { puppeteer } from '@pipedream/browsers';

export default defineComponent({
  name: "Complete ADP Workflow",
  description: "Scrapes ADP data, fuzzy matches with NFL players, and loads into database",
  version: "0.1.0",
  
  props: {
    // Scraping configuration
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
      description: "Sleeper platform ID for database",
      default: 3
    },
    
    // Database configuration (using environment variables like your Python scripts)
    // Note: Set SUPABASE_URL and SUPABASE_KEY in your Pipedream account environment variables
    
    // Matching configuration
    confidence_threshold: {
      type: "number",
      label: "Match Confidence Threshold",
      description: "Minimum confidence score for player matching (0.0 to 1.0)",
      default: 0.8
    },
    players_table: {
      type: "string",
      label: "NFL Players Table Name",
      description: "Name of your NFL players table",
      default: "sleeper_players"
    },
    adp_table: {
      type: "string",
      label: "ADP Values Table Name", 
      description: "Name of your ADP values table",
      default: "adp_values"
    }
  },

  async run({ steps, $ }) {
    console.log('🏈 Starting Complete ADP Workflow');
    console.log('='.repeat(50));
    
    let browser;
    let supabase;
    
    // Initialize Supabase client using environment variables (like your Python scripts)
    try {
      const { createClient } = await import('@supabase/supabase-js');
      
      const SUPABASE_URL = process.env.SUPABASE_URL;
      const SUPABASE_KEY = process.env.SUPABASE_KEY;
      const BATCH_SIZE = 100; // Batch size for database operations
      
      if (!SUPABASE_URL || !SUPABASE_KEY) {
        return {
          success: false,
          error: 'Missing Supabase environment variables',
          details: 'Please set SUPABASE_URL and SUPABASE_KEY in your Pipedream environment variables'
        };
      }
      
      supabase = createClient(SUPABASE_URL, SUPABASE_KEY);
      console.log('✅ Supabase client initialized from environment variables');
    } catch (error) {
      return {
        success: false,
        error: 'Failed to initialize Supabase client',
        details: error.message
      };
    }
    
    // Helper functions
    const randomDelay = (min = 1000, max = 3000) => {
      const delay = Math.floor(Math.random() * (max - min + 1)) + min;
      return new Promise(resolve => setTimeout(resolve, delay));
    };
    
    const getRandomUserAgent = () => {
      const userAgents = [
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36'
      ];
      return userAgents[Math.floor(Math.random() * userAgents.length)];
    };
    
    // Fuzzy matching functions
    const editDistance = (str1, str2) => {
      const matrix = [];
      
      for (let i = 0; i <= str2.length; i++) {
        matrix[i] = [i];
      }
      
      for (let j = 0; j <= str1.length; j++) {
        matrix[0][j] = j;
      }
      
      for (let i = 1; i <= str2.length; i++) {
        for (let j = 1; j <= str1.length; j++) {
          if (str2.charAt(i - 1) === str1.charAt(j - 1)) {
            matrix[i][j] = matrix[i - 1][j - 1];
          } else {
            matrix[i][j] = Math.min(
              matrix[i - 1][j - 1] + 1,
              matrix[i][j - 1] + 1,
              matrix[i - 1][j] + 1
            );
          }
        }
      }
      
      return matrix[str2.length][str1.length];
    };
    
    const calculateSimilarity = (str1, str2) => {
      if (!str1 || !str2) return 0;
      const longer = str1.length > str2.length ? str1 : str2;
      const shorter = str1.length > str2.length ? str2 : str1;
      
      if (longer.length === 0) return 1.0;
      
      return (longer.length - editDistance(longer, shorter)) / longer.length;
    };
    
    const fuzzyMatch = (str1, str2, threshold = 0.7) => {
      if (!str1 || !str2) return false;
      
      const normalize = (str) => str.toLowerCase().replace(/[^a-z]/g, '');
      const norm1 = normalize(str1);
      const norm2 = normalize(str2);
      
      if (norm1 === norm2) return true;
      
      const similarity = calculateSimilarity(norm1, norm2);
      return similarity >= threshold;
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
        
      } catch (error) {
        console.error('⚠️ Scrolling error:', error.message);
      }
    };
    
    // STEP 1: SCRAPE ADP DATA
    console.log('\n🕷️ STEP 1: Scraping ADP Data');
    console.log('-'.repeat(30));
    
    let playerData = [];
    let attempt = 1;
    
    while (attempt <= this.maxRetries) {
      try {
        console.log(`🔄 Scraping attempt ${attempt}/${this.maxRetries}`);
        
        browser = await puppeteer.browser();
        const page = await browser.newPage();
        
        await page.setViewport({ width: 1920, height: 1080 });
        await page.setUserAgent(getRandomUserAgent());
        
        // Block unnecessary resources
        await page.setRequestInterception(true);
        page.on('request', (request) => {
          const resourceType = request.resourceType();
          if (['image', 'stylesheet', 'font', 'media'].includes(resourceType)) {
            request.abort();
          } else {
            request.continue();
          }
        });
        
        await randomDelay(1000, 2000);
        
        const url = 'https://www.draftsharks.com/adp/ppr/sleeper/12';
        console.log(`🌐 Navigating to: ${url}`);
        
        await page.goto(url, { 
          waitUntil: 'domcontentloaded',
          timeout: 120000 
        });
        
        console.log('✅ Page loaded successfully');
        await randomDelay(2000, 4000);
        
        // Wait for table
        await page.waitForSelector('#adp-table-container', { timeout: 15000 });
        console.log('✅ Table container found');
        
        await autoScrollToBottom(page);
        
        // Extract data
        console.log('📊 Extracting player data...');
        
        playerData = await page.evaluate((season, platformId) => {
          const container = document.getElementById('adp-table-container');
          const table = container.querySelector('#adp-table');
          const rows = table.querySelectorAll('tr');
          const data = [];
          const positionRanks = {};
          
          for (let i = 1; i < rows.length; i++) {
            const row = rows[i];
            const columns = row.querySelectorAll('td');
            
            if (columns.length > 1) {
              try {
                const rank = columns[1].textContent.trim();
                const nameElement = columns[2].querySelector('.name');
                const positionElement = columns[2].querySelector('.position');
                const teamElement = columns[2].querySelector('.team');
                
                if (!nameElement || !positionElement || !teamElement) continue;
                
                let playerName = nameElement.textContent.trim();
                const position = positionElement.textContent.trim();
                const team = teamElement.textContent.trim();
                
                // Name replacements
                if (playerName === "Nathaniel Dell") playerName = "Tank Dell";
                else if (playerName === "Gabriel Davis") playerName = "Gabe Davis";
                
                if (position === 'DEF' || position === 'K') continue;
                
                if (!positionRanks[position]) positionRanks[position] = 1;
                else positionRanks[position]++;
                
                data.push({
                  full_name: playerName,
                  overall_rank: parseInt(rank),
                  position_rank: parseInt(positionRanks[position]),
                  position: position,
                  team: team,
                  platform_id: platformId,
                  season: season,
                  source_url: 'https://www.draftsharks.com/adp/ppr/sleeper/12',
                  note: `${position} from DraftSharks Sleeper ADP`
                });
                
              } catch (error) {
                continue;
              }
            }
          }
          
          return data;
        }, this.season, this.platformId);
        
        await browser.close();
        browser = null;
        
        console.log(`✅ Extracted ${playerData.length} players`);
        break; // Success - exit retry loop
        
      } catch (error) {
        console.error(`❌ Scraping attempt ${attempt} failed:`, error.message);
        
        if (browser) {
          await browser.close();
          browser = null;
        }
        
        if (attempt === this.maxRetries) {
          return {
            success: false,
            error: 'Scraping failed after all retries',
            details: error.message
          };
        }
        
        await randomDelay(5000, 8000);
        attempt++;
      }
    }
    
    // STEP 2: FETCH NFL PLAYERS FOR MATCHING
    console.log('\n🔍 STEP 2: Fetching NFL Players');
    console.log('-'.repeat(30));
    
    let nflPlayers = [];
    try {
      const { data, error } = await supabase
        .from(this.players_table)
        .select('player_id, full_name, position, team')
        .not('full_name', 'is', null);
        
      if (error) throw error;
      
      nflPlayers = data;
      console.log(`✅ Loaded ${nflPlayers.length} NFL players for matching`);
      
    } catch (error) {
      return {
        success: false,
        error: 'Failed to fetch NFL players',
        details: error.message
      };
    }
    
    // STEP 3: FUZZY MATCH PLAYERS
    console.log('\n🎯 STEP 3: Fuzzy Matching Players');
    console.log('-'.repeat(30));
    
    const matchedData = [];
    const unmatchedPlayers = [];
    
    console.log('🔄 Performing fuzzy matching...');
    
    for (const adpPlayer of playerData) {
      const adpName = adpPlayer.full_name;
      let bestMatch = null;
      let bestScore = 0;
      
      // Try exact match first
      const exactMatch = nflPlayers.find(nflPlayer => 
        nflPlayer.full_name.toLowerCase() === adpName.toLowerCase()
      );
      
      if (exactMatch) {
        bestMatch = exactMatch;
        bestScore = 1.0;
      } else {
        // Try fuzzy matching
        for (const nflPlayer of nflPlayers) {
          if (fuzzyMatch(adpName, nflPlayer.full_name, 0.7)) {
            const similarity = calculateSimilarity(adpName, nflPlayer.full_name);
            if (similarity > bestScore) {
              bestMatch = nflPlayer;
              bestScore = similarity;
            }
          }
        }
      }
      
      if (bestMatch && bestScore >= this.confidence_threshold) {
        matchedData.push({
          player_id: bestMatch.player_id,
          platform_id: adpPlayer.platform_id,
          overall_rank: adpPlayer.overall_rank,
          position_rank: adpPlayer.position_rank,
          season: adpPlayer.season,
          source_url: adpPlayer.source_url,
          note: adpPlayer.note,
          // Metadata for tracking
          matched_name: bestMatch.full_name,
          scraped_name: adpPlayer.full_name,
          match_confidence: bestScore.toFixed(3)
        });
      } else {
        unmatchedPlayers.push({
          ...adpPlayer,
          reason: bestMatch ? 'Low confidence' : 'No match found',
          best_match: bestMatch ? bestMatch.full_name : null,
          best_score: bestScore.toFixed(3)
        });
      }
    }
    
    console.log(`✅ Matching completed:`);
    console.log(`   Matched: ${matchedData.length} players`);
    console.log(`   Unmatched: ${unmatchedPlayers.length} players`);
    
    // STEP 4: LOAD TO DATABASE
    console.log('\n💾 STEP 4: Loading to Database');
    console.log('-'.repeat(30));
    
    if (matchedData.length === 0) {
      return {
        success: false,
        error: 'No players matched with sufficient confidence',
        unmatched_players: unmatchedPlayers
      };
    }
    
    try {
      console.log(`🔄 Inserting ${matchedData.length} matched players...`);
      
      // Use upsert to handle duplicates
      const { data: insertedData, error: insertError } = await supabase
        .from(this.adp_table)
        .upsert(matchedData, {
          onConflict: 'player_id,platform_id,season',
          ignoreDuplicates: false
        })
        .select();
        
      if (insertError) throw insertError;
      
      console.log(`✅ Successfully loaded ${insertedData?.length || matchedData.length} records`);
      
      // STEP 5: GENERATE SUMMARY
      console.log('\n📊 STEP 5: Generating Summary');
      console.log('-'.repeat(30));
      
      const positionBreakdown = {};
      matchedData.forEach(player => {
        // Get position from matched NFL player or derive from note
        const position = player.note.split(' ')[0];
        positionBreakdown[position] = (positionBreakdown[position] || 0) + 1;
      });
      
      const confidenceBreakdown = {
        perfect: matchedData.filter(p => parseFloat(p.match_confidence) === 1.0).length,
        excellent: matchedData.filter(p => parseFloat(p.match_confidence) >= 0.9 && parseFloat(p.match_confidence) < 1.0).length,
        good: matchedData.filter(p => parseFloat(p.match_confidence) >= 0.8 && parseFloat(p.match_confidence) < 0.9).length,
        fair: matchedData.filter(p => parseFloat(p.match_confidence) >= this.confidence_threshold && parseFloat(p.match_confidence) < 0.8).length
      };
      
      const summary = {
        workflow_completed_at: new Date().toISOString(),
        season: this.season,
        platform_id: this.platformId,
        
        scraping: {
          total_scraped: playerData.length,
          source_url: 'https://www.draftsharks.com/adp/ppr/sleeper/12'
        },
        
        matching: {
          total_matched: matchedData.length,
          total_unmatched: unmatchedPlayers.length,
          match_rate: ((matchedData.length / playerData.length) * 100).toFixed(1) + '%',
          confidence_threshold: this.confidence_threshold,
          confidence_breakdown: confidenceBreakdown
        },
        
        database: {
          records_inserted: insertedData?.length || matchedData.length,
          table_name: this.adp_table,
          position_breakdown: positionBreakdown
        }
      };
      
      console.log(`🎉 Workflow completed successfully!`);
      console.log(`📊 Summary:`);
      console.log(`   Scraped: ${summary.scraping.total_scraped} players`);
      console.log(`   Matched: ${summary.matching.total_matched} players (${summary.matching.match_rate})`);
      console.log(`   Loaded: ${summary.database.records_inserted} records`);
      
      return {
        success: true,
        summary: summary,
        matched_players: matchedData,
        unmatched_players: unmatchedPlayers,
        sample_inserted: matchedData.slice(0, 5) // First 5 for verification
      };
      
    } catch (error) {
      return {
        success: false,
        error: 'Database insertion failed',
        details: error.message,
        matched_data: matchedData,
        unmatched_players: unmatchedPlayers
      };
    }
  }
});