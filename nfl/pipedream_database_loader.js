import { axios } from "@pipedream/platform";

export default defineComponent({
  name: "ADP Database Loader",
  description: "Processes scraped ADP data and loads it into database via API or webhook",
  version: "0.1.0",
  
  props: {
    webhook_url: {
      type: "string",
      label: "Database Webhook URL",
      description: "URL endpoint to send ADP data for database insertion",
      optional: true
    },
    api_key: {
      type: "string",
      label: "API Key",
      description: "API key for database endpoint authentication",
      secret: true,
      optional: true
    },
    batch_size: {
      type: "integer",
      label: "Batch Size",
      description: "Number of records to send per batch",
      default: 50
    },
    confidence_threshold: {
      type: "number",
      label: "Match Confidence Threshold",
      description: "Minimum confidence score for player matching (0.0 to 1.0)",
      default: 0.8
    }
  },

  async run({ steps, $ }) {
    console.log('📊 Starting ADP Database Loader');
    console.log('='.repeat(40));
    
    // Get scraped data from previous step
    const scrapedData = steps.scraper; // Assuming previous step is named 'scraper'
    
    if (!scrapedData || !scrapedData.success) {
      console.error('❌ No valid scraped data found');
      return {
        success: false,
        error: 'No scraped data available or scraping failed',
        scraped_data: scrapedData
      };
    }
    
    const playerData = scrapedData.data;
    console.log(`📋 Processing ${playerData.length} scraped players`);
    
    // Transform data for database insertion
    const transformedData = playerData.map(player => ({
      // Core ADP data
      full_name: player.full_name,
      overall_rank: player.overall_rank,
      position_rank: player.position_rank,
      platform_id: player.platform_id,
      season: player.season,
      source_url: player.source_url,
      note: player.note,
      
      // Metadata for processing
      position: player.Position,
      team: player.Team,
      scraped_at: player.scraped_at,
      
      // Add fields for fuzzy matching if needed
      search_name: player.full_name.toLowerCase().replace(/[^a-z\s]/g, ''),
      name_parts: player.full_name.split(' '),
      
      // Processing status
      processed_at: new Date().toISOString(),
      batch_id: `adp_${Date.now()}`
    }));
    
    console.log('✅ Data transformation completed');
    
    // If webhook URL is provided, send data to database
    if (this.webhook_url) {
      console.log('🌐 Sending data to database webhook...');
      
      try {
        // Send data in batches
        const batches = [];
        for (let i = 0; i < transformedData.length; i += this.batch_size) {
          batches.push(transformedData.slice(i, i + this.batch_size));
        }
        
        console.log(`📦 Sending ${batches.length} batches of data`);
        
        const results = [];
        
        for (let i = 0; i < batches.length; i++) {
          const batch = batches[i];
          console.log(`📤 Sending batch ${i + 1}/${batches.length} (${batch.length} records)`);
          
          const payload = {
            data: batch,
            metadata: {
              batch_number: i + 1,
              total_batches: batches.length,
              total_records: transformedData.length,
              confidence_threshold: this.confidence_threshold,
              source: 'pipedream_adp_scraper',
              timestamp: new Date().toISOString()
            }
          };
          
          const headers = {
            'Content-Type': 'application/json',
            'User-Agent': 'Pipedream-ADP-Scraper/1.0'
          };
          
          // Add API key if provided
          if (this.api_key) {
            headers['Authorization'] = `Bearer ${this.api_key}`;
            // Alternative auth header formats:
            // headers['X-API-Key'] = this.api_key;
            // headers['Authorization'] = `API-Key ${this.api_key}`;
          }
          
          try {
            const response = await axios($, {
              method: 'POST',
              url: this.webhook_url,
              headers: headers,
              data: payload,
              timeout: 30000 // 30 second timeout
            });
            
            console.log(`✅ Batch ${i + 1} sent successfully`);
            results.push({
              batch: i + 1,
              success: true,
              records_sent: batch.length,
              response_status: response.status || 'unknown'
            });
            
            // Small delay between batches to be respectful
            if (i < batches.length - 1) {
              await new Promise(resolve => setTimeout(resolve, 1000));
            }
            
          } catch (batchError) {
            console.error(`❌ Batch ${i + 1} failed:`, batchError.message);
            results.push({
              batch: i + 1,
              success: false,
              records_sent: 0,
              error: batchError.message
            });
          }
        }
        
        const successfulBatches = results.filter(r => r.success).length;
        const totalRecordsSent = results.filter(r => r.success).reduce((sum, r) => sum + r.records_sent, 0);
        
        console.log(`📊 Database loading completed:`);
        console.log(`   Successful batches: ${successfulBatches}/${batches.length}`);
        console.log(`   Records sent: ${totalRecordsSent}/${transformedData.length}`);
        
        return {
          success: true,
          database_loading: {
            webhook_used: true,
            total_records: transformedData.length,
            records_sent: totalRecordsSent,
            batches_sent: successfulBatches,
            batches_failed: batches.length - successfulBatches,
            batch_results: results
          },
          processed_data: transformedData,
          summary: scrapedData.summary
        };
        
      } catch (webhookError) {
        console.error('❌ Webhook sending failed:', webhookError.message);
        
        return {
          success: false,
          database_loading: {
            webhook_used: true,
            error: webhookError.message
          },
          processed_data: transformedData,
          summary: scrapedData.summary
        };
      }
      
    } else {
      // No webhook - just return processed data for next step
      console.log('📋 No webhook URL provided - returning processed data');
      
      return {
        success: true,
        database_loading: {
          webhook_used: false,
          message: 'Data processed but not sent to database'
        },
        processed_data: transformedData,
        summary: scrapedData.summary,
        
        // Provide data in different formats for flexibility
        formats: {
          // JSON array for direct use
          json: transformedData,
          
          // CSV format for easy import
          csv: convertToCSV(transformedData),
          
          // SQL INSERT statements (basic example)
          sql_inserts: generateSQLInserts(transformedData)
        }
      };
    }
  }
});

// Helper function to convert data to CSV
function convertToCSV(data) {
  if (data.length === 0) return '';
  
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

// Helper function to generate basic SQL INSERT statements
function generateSQLInserts(data) {
  if (data.length === 0) return '';
  
  const tableName = 'adp_values';
  const columns = ['full_name', 'overall_rank', 'position_rank', 'platform_id', 'season', 'source_url', 'note'];
  
  const inserts = data.map(player => {
    const values = columns.map(col => {
      const value = player[col];
      if (typeof value === 'string') {
        return `'${value.replace(/'/g, "''")}'`; // Escape single quotes
      }
      return value;
    });
    
    return `INSERT INTO ${tableName} (${columns.join(', ')}) VALUES (${values.join(', ')});`;
  });
  
  return inserts.join('\n');
}