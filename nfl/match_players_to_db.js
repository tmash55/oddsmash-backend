const fs = require('fs');
const path = require('path');

// Simple fuzzy matching function
function fuzzyMatch(str1, str2, threshold = 0.8) {
    if (!str1 || !str2) return false;
    
    // Normalize strings
    const normalize = (str) => str.toLowerCase().replace(/[^a-z]/g, '');
    const norm1 = normalize(str1);
    const norm2 = normalize(str2);
    
    // Exact match
    if (norm1 === norm2) return true;
    
    // Calculate similarity using Levenshtein-like approach
    const longer = norm1.length > norm2.length ? norm1 : norm2;
    const shorter = norm1.length > norm2.length ? norm2 : norm1;
    
    if (longer.length === 0) return true;
    
    const similarity = (longer.length - editDistance(longer, shorter)) / longer.length;
    return similarity >= threshold;
}

// Calculate edit distance between two strings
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

// Main function to match ADP data with NFL players
function matchPlayersToDatabase(adpCsvPath, nflPlayersCsvPath) {
    console.log('🔍 Fuzzy Matching ADP Players with NFL Database');
    console.log('=' * 50);
    
    try {
        // Read ADP data
        console.log(`📊 Reading ADP data from: ${adpCsvPath}`);
        const adpData = readCSV(adpCsvPath);
        console.log(`✅ Loaded ${adpData.length} ADP records`);
        
        // Read NFL players data  
        console.log(`📊 Reading NFL players from: ${nflPlayersCsvPath}`);
        const nflPlayers = readCSV(nflPlayersCsvPath);
        console.log(`✅ Loaded ${nflPlayers.length} NFL player records`);
        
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
            
            if (bestMatch) {
                matchedData.push({
                    ...adpPlayer,
                    player_id: bestMatch.player_id || bestMatch.api_player_id,
                    matched_name: bestMatch.full_name,
                    match_confidence: bestScore.toFixed(3)
                });
            } else {
                unmatchedPlayers.push(adpPlayer);
            }
            
            // Progress indicator
            if ((index + 1) % 50 === 0) {
                console.log(`   Processed ${index + 1}/${adpData.length} players...`);
            }
        });
        
        console.log(`\n✅ Matching completed!`);
        console.log(`   Matched: ${matchedData.length} players`);
        console.log(`   Unmatched: ${unmatchedPlayers.length} players`);
        
        // Save matched data
        const matchedFilename = adpCsvPath.replace('.csv', '_with_player_ids.csv');
        const matchedCsv = arrayToCSV(matchedData);
        fs.writeFileSync(matchedFilename, matchedCsv);
        console.log(`💾 Saved matched data to: ${path.basename(matchedFilename)}`);
        
        // Save unmatched data for manual review
        if (unmatchedPlayers.length > 0) {
            const unmatchedFilename = adpCsvPath.replace('.csv', '_unmatched.csv');
            const unmatchedCsv = arrayToCSV(unmatchedPlayers);
            fs.writeFileSync(unmatchedFilename, unmatchedCsv);
            console.log(`⚠️  Saved unmatched players to: ${path.basename(unmatchedFilename)}`);
            
            console.log('\n📋 Unmatched players (first 10):');
            unmatchedPlayers.slice(0, 10).forEach((player, index) => {
                console.log(`   ${index + 1}. ${player.full_name} (${player.Position}) - ${player.Team}`);
            });
        }
        
        // Show match confidence distribution
        console.log('\n📊 Match Confidence Distribution:');
        const confidenceRanges = {
            'Perfect (1.0)': 0,
            'Excellent (0.9-0.99)': 0,
            'Good (0.8-0.89)': 0,
            'Fair (0.7-0.79)': 0
        };
        
        matchedData.forEach(player => {
            const conf = parseFloat(player.match_confidence);
            if (conf === 1.0) confidenceRanges['Perfect (1.0)']++;
            else if (conf >= 0.9) confidenceRanges['Excellent (0.9-0.99)']++;
            else if (conf >= 0.8) confidenceRanges['Good (0.8-0.89)']++;
            else if (conf >= 0.7) confidenceRanges['Fair (0.7-0.79)']++;
        });
        
        Object.entries(confidenceRanges).forEach(([range, count]) => {
            console.log(`   ${range}: ${count} players`);
        });
        
        return {
            matched: matchedData,
            unmatched: unmatchedPlayers,
            matchedFilename
        };
        
    } catch (error) {
        console.error('❌ Error during matching:', error.message);
        return null;
    }
}

// Helper function to read CSV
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

// Helper function to parse CSV line (handles quotes)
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

// Helper function to convert array to CSV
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

// Helper function to calculate similarity
function calculateSimilarity(str1, str2) {
    const longer = str1.length > str2.length ? str1 : str2;
    const shorter = str1.length > str2.length ? str2 : str1;
    
    if (longer.length === 0) return 1.0;
    
    return (longer.length - editDistance(longer, shorter)) / longer.length;
}

// Auto-run if latest files are found
function autoMatch() {
    console.log('🔍 Looking for latest files...');
    
    // Find latest ADP file
    const adpFiles = fs.readdirSync('.')
        .filter(f => f.startsWith('sleeper_adp_db_ready_') && f.endsWith('.csv'))
        .sort()
        .reverse();
    
    // Find NFL players file
    const nflFiles = fs.readdirSync('.')
        .filter(f => f.startsWith('sleeper_all_players_') && f.endsWith('.csv'))
        .sort()
        .reverse();
    
    if (adpFiles.length === 0) {
        console.log('❌ No ADP files found. Run the scraper first.');
        return;
    }
    
    if (nflFiles.length === 0) {
        console.log('❌ No NFL players file found. Make sure sleeper_all_players_*.csv exists.');
        return;
    }
    
    const latestADP = adpFiles[0];
    const latestNFL = nflFiles[0];
    
    console.log(`📁 Found ADP file: ${latestADP}`);
    console.log(`📁 Found NFL file: ${latestNFL}`);
    
    return matchPlayersToDatabase(latestADP, latestNFL);
}

// Export functions and run if called directly
module.exports = { matchPlayersToDatabase, fuzzyMatch };

if (require.main === module) {
    autoMatch();
}