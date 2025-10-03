const fs = require('fs');
const path = require('path');
require('dotenv').config();

// Database connection options
let db = null;

// Initialize database connection
async function initDatabase() {
    console.log('🔌 Initializing database connection...');
    
    // Option 1: Supabase connection
    if (process.env.SUPABASE_URL && process.env.SUPABASE_SERVICE_KEY) {
        console.log('📡 Using Supabase connection');
        const { createClient } = require('@supabase/supabase-js');
        db = createClient(process.env.SUPABASE_URL, process.env.SUPABASE_SERVICE_KEY);
        return 'supabase';
    }
    
    // Option 2: Direct PostgreSQL connection
    if (process.env.DATABASE_URL || (process.env.DB_HOST && process.env.DB_USER)) {
        console.log('🐘 Using PostgreSQL connection');
        const { Pool } = require('pg');
        
        const config = process.env.DATABASE_URL ? {
            connectionString: process.env.DATABASE_URL,
            ssl: process.env.NODE_ENV === 'production' ? { rejectUnauthorized: false } : false
        } : {
            host: process.env.DB_HOST,
            port: process.env.DB_PORT || 5432,
            database: process.env.DB_NAME,
            user: process.env.DB_USER,
            password: process.env.DB_PASSWORD,
            ssl: process.env.NODE_ENV === 'production' ? { rejectUnauthorized: false } : false
        };
        
        db = new Pool(config);
        
        // Test connection
        try {
            const client = await db.connect();
            client.release();
            console.log('✅ PostgreSQL connection successful');
        } catch (error) {
            console.error('❌ PostgreSQL connection failed:', error.message);
            throw error;
        }
        
        return 'postgresql';
    }
    
    throw new Error('No database configuration found. Please set up your environment variables.');
}

// Fetch NFL players from database
async function fetchNFLPlayersFromDB(dbType) {
    console.log('📊 Fetching NFL players from database...');
    
    try {
        if (dbType === 'supabase') {
            const { data, error } = await db
                .from('sleeper_players')  // Adjust table name as needed
                .select('player_id, full_name, position, team');
                
            if (error) throw error;
            console.log(`✅ Loaded ${data.length} NFL players from Supabase`);
            return data;
            
        } else if (dbType === 'postgresql') {
            const query = `
                SELECT player_id, full_name, position, team 
                FROM sleeper_players 
                WHERE full_name IS NOT NULL AND full_name != ''
            `;
            
            const result = await db.query(query);
            console.log(`✅ Loaded ${result.rows.length} NFL players from PostgreSQL`);
            return result.rows;
        }
    } catch (error) {
        console.error('❌ Error fetching NFL players:', error.message);
        throw error;
    }
}

// Insert matched ADP data directly into database
async function insertADPData(matchedData, dbType) {
    console.log('💾 Inserting ADP data into database...');
    
    try {
        let insertedCount = 0;
        const batchSize = 100;
        
        for (let i = 0; i < matchedData.length; i += batchSize) {
            const batch = matchedData.slice(i, i + batchSize);
            
            if (dbType === 'supabase') {
                const { data, error } = await db
                    .from('adp_values')
                    .upsert(batch.map(player => ({
                        player_id: player.player_id,
                        platform_id: player.platform_id,
                        overall_rank: player.overall_rank,
                        position_rank: player.position_rank,
                        season: player.season,
                        source_url: player.source_url,
                        note: `${player.note} (Match confidence: ${player.match_confidence})`
                    })), {
                        onConflict: 'player_id,platform_id,season'
                    });
                    
                if (error) {
                    console.error('❌ Supabase insert error:', error);
                    continue;
                }
                insertedCount += batch.length;
                
            } else if (dbType === 'postgresql') {
                const values = batch.map(player => 
                    `('${player.player_id}', ${player.platform_id}, ${player.overall_rank}, ${player.position_rank}, ${player.season}, '${player.source_url}', '${player.note} (Match confidence: ${player.match_confidence})')`
                ).join(',');
                
                const query = `
                    INSERT INTO adp_values (player_id, platform_id, overall_rank, position_rank, season, source_url, note)
                    VALUES ${values}
                    ON CONFLICT (player_id, platform_id, season) 
                    DO UPDATE SET
                        overall_rank = EXCLUDED.overall_rank,
                        position_rank = EXCLUDED.position_rank,
                        source_url = EXCLUDED.source_url,
                        note = EXCLUDED.note,
                        updated_at = NOW()
                `;
                
                await db.query(query);
                insertedCount += batch.length;
            }
            
            console.log(`   Processed ${Math.min(i + batchSize, matchedData.length)}/${matchedData.length} records`);
        }
        
        console.log(`✅ Successfully inserted/updated ${insertedCount} ADP records`);
        return insertedCount;
        
    } catch (error) {
        console.error('❌ Error inserting ADP data:', error.message);
        throw error;
    }
}

// Simple fuzzy matching function (same as before)
function fuzzyMatch(str1, str2, threshold = 0.8) {
    if (!str1 || !str2) return false;
    
    const normalize = (str) => str.toLowerCase().replace(/[^a-z]/g, '');
    const norm1 = normalize(str1);
    const norm2 = normalize(str2);
    
    if (norm1 === norm2) return true;
    
    const longer = norm1.length > norm2.length ? norm1 : norm2;
    const shorter = norm1.length > norm2.length ? norm2 : norm1;
    
    if (longer.length === 0) return true;
    
    const similarity = (longer.length - editDistance(longer, shorter)) / longer.length;
    return similarity >= threshold;
}

// Calculate edit distance
function editDistance(str1, str2) {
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
}

// Calculate similarity
function calculateSimilarity(str1, str2) {
    const longer = str1.length > str2.length ? str1 : str2;
    const shorter = str1.length > str2.length ? str2 : str1;
    
    if (longer.length === 0) return 1.0;
    
    return (longer.length - editDistance(longer, shorter)) / longer.length;
}

// Read CSV helper
function readCSV(filePath) {
    const content = fs.readFileSync(filePath, 'utf8');
    const lines = content.split('\n').filter(line => line.trim());
    const headers = lines[0].split(',').map(h => h.trim());
    
    return lines.slice(1).map(line => {
        const values = parseCSVLine(line);
        const obj = {};
        headers.forEach((header, index) => {
            obj[header] = values[index] || '';
        });
        return obj;
    });
}

// Parse CSV line with quote handling
function parseCSVLine(line) {
    const result = [];
    let current = '';
    let inQuotes = false;
    
    for (let i = 0; i < line.length; i++) {
        const char = line[i];
        
        if (char === '"') {
            inQuotes = !inQuotes;
        } else if (char === ',' && !inQuotes) {
            result.push(current.trim());
            current = '';
        } else {
            current += char;
        }
    }
    
    result.push(current.trim());
    return result;
}

// Main function with database integration
async function matchAndLoadToDatabase(adpCsvPath) {
    console.log('🏈 ADP Data Matcher & Database Loader');
    console.log('=' * 50);
    
    let dbType = null;
    
    try {
        // Initialize database connection
        dbType = await initDatabase();
        
        // Read ADP data from CSV
        console.log(`📊 Reading ADP data from: ${adpCsvPath}`);
        const adpData = readCSV(adpCsvPath);
        console.log(`✅ Loaded ${adpData.length} ADP records`);
        
        // Fetch NFL players from database
        const nflPlayers = await fetchNFLPlayersFromDB(dbType);
        
        // Perform matching
        console.log('\n🔄 Performing fuzzy matching...');
        const matchedData = [];
        const unmatchedPlayers = [];
        
        adpData.forEach((adpPlayer, index) => {
            const adpName = adpPlayer.full_name;
            let bestMatch = null;
            let bestScore = 0;
            
            // Try exact match first
            const exactMatch = nflPlayers.find(nflPlayer => 
                nflPlayer.full_name && 
                nflPlayer.full_name.toLowerCase() === adpName.toLowerCase()
            );
            
            if (exactMatch) {
                bestMatch = exactMatch;
                bestScore = 1.0;
            } else {
                // Try fuzzy matching
                nflPlayers.forEach(nflPlayer => {
                    if (nflPlayer.full_name && fuzzyMatch(adpName, nflPlayer.full_name, 0.7)) {
                        const similarity = calculateSimilarity(adpName, nflPlayer.full_name);
                        if (similarity > bestScore) {
                            bestMatch = nflPlayer;
                            bestScore = similarity;
                        }
                    }
                });
            }
            
            if (bestMatch && bestScore >= 0.8) {
                matchedData.push({
                    ...adpPlayer,
                    player_id: bestMatch.player_id,
                    matched_name: bestMatch.full_name,
                    match_confidence: bestScore.toFixed(3)
                });
            } else {
                unmatchedPlayers.push(adpPlayer);
            }
            
            if ((index + 1) % 50 === 0) {
                console.log(`   Processed ${index + 1}/${adpData.length} players...`);
            }
        });
        
        console.log(`\n✅ Matching completed!`);
        console.log(`   Matched: ${matchedData.length} players`);
        console.log(`   Unmatched: ${unmatchedPlayers.length} players`);
        
        // Insert matched data into database
        if (matchedData.length > 0) {
            await insertADPData(matchedData, dbType);
        }
        
        // Save unmatched for review
        if (unmatchedPlayers.length > 0) {
            const unmatchedFile = adpCsvPath.replace('.csv', '_unmatched.csv');
            const unmatchedCsv = arrayToCSV(unmatchedPlayers);
            fs.writeFileSync(unmatchedFile, unmatchedCsv);
            console.log(`⚠️  Saved unmatched players to: ${path.basename(unmatchedFile)}`);
        }
        
        return {
            matched: matchedData.length,
            unmatched: unmatchedPlayers.length,
            inserted: matchedData.length
        };
        
    } catch (error) {
        console.error('❌ Error:', error.message);
        throw error;
    } finally {
        // Close database connection
        if (db && dbType === 'postgresql') {
            await db.end();
            console.log('🔚 Database connection closed');
        }
    }
}

// Helper to convert array to CSV
function arrayToCSV(data) {
    if (data.length === 0) return '';
    
    const headers = Object.keys(data[0]);
    const csvRows = [];
    
    csvRows.push(headers.join(','));
    
    for (const row of data) {
        const values = headers.map(header => {
            const value = row[header];
            if (typeof value === 'string' && (value.includes(',') || value.includes('"'))) {
                return `"${value.replace(/"/g, '""')}"`;
            }
            return value;
        });
        csvRows.push(values.join(','));
    }
    
    return csvRows.join('\n');
}

// Auto-run with latest ADP file
async function autoRun() {
    try {
        // Find latest ADP file
        const adpFiles = fs.readdirSync('.')
            .filter(f => f.startsWith('sleeper_adp_db_ready_') && f.endsWith('.csv'))
            .sort()
            .reverse();
        
        if (adpFiles.length === 0) {
            console.log('❌ No ADP files found. Run the scraper first.');
            return;
        }
        
        const latestADP = adpFiles[0];
        console.log(`📁 Found ADP file: ${latestADP}`);
        
        const result = await matchAndLoadToDatabase(latestADP);
        
        console.log('\n🎉 Process completed successfully!');
        console.log(`📊 Summary:`);
        console.log(`   • Matched & inserted: ${result.matched} players`);
        console.log(`   • Unmatched: ${result.unmatched} players`);
        
    } catch (error) {
        console.error('\n💥 Process failed:', error.message);
        console.log('\n🔧 Troubleshooting:');
        console.log('1. Check your database credentials in .env file');
        console.log('2. Ensure your database is running and accessible');
        console.log('3. Verify table names match your schema');
        process.exit(1);
    }
}

// Export and run
module.exports = { matchAndLoadToDatabase, fuzzyMatch };

if (require.main === module) {
    autoRun();
}