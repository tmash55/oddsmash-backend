const fs = require('fs');
const path = require('path');

// Setup script to help configure database credentials
function setupDatabase() {
    console.log('🔧 Database Setup Helper');
    console.log('=' * 30);
    
    const envPath = path.join(__dirname, '.env');
    const templatePath = path.join(__dirname, 'env.template');
    
    // Check if .env already exists
    if (fs.existsSync(envPath)) {
        console.log('✅ .env file already exists');
        
        // Read and display current config
        const envContent = fs.readFileSync(envPath, 'utf8');
        const hasDB = envContent.includes('DB_HOST') || envContent.includes('DATABASE_URL');
        const hasSupabase = envContent.includes('SUPABASE_URL');
        
        console.log('\n📋 Current configuration:');
        if (hasDB) console.log('  ✅ PostgreSQL credentials found');
        if (hasSupabase) console.log('  ✅ Supabase credentials found');
        
        if (!hasDB && !hasSupabase) {
            console.log('  ⚠️  No database credentials found');
            console.log('  📝 Please edit .env file and add your database credentials');
        }
        
    } else {
        // Create .env from template
        if (fs.existsSync(templatePath)) {
            console.log('📝 Creating .env file from template...');
            fs.copyFileSync(templatePath, envPath);
            console.log('✅ .env file created');
        } else {
            console.log('📝 Creating .env file...');
            createDefaultEnvFile(envPath);
        }
        
        console.log('\n⚠️  IMPORTANT: Edit the .env file with your actual database credentials!');
    }
    
    // Display setup instructions
    console.log('\n🔧 Setup Instructions:');
    console.log('');
    console.log('1. Edit the .env file with your database credentials');
    console.log('');
    console.log('📊 For Supabase:');
    console.log('   SUPABASE_URL=https://your-project-id.supabase.co');
    console.log('   SUPABASE_SERVICE_KEY=your-service-role-key');
    console.log('');
    console.log('🐘 For PostgreSQL:');
    console.log('   DB_HOST=your-host');
    console.log('   DB_USER=your-username');
    console.log('   DB_PASSWORD=your-password');
    console.log('   DB_NAME=your-database');
    console.log('');
    console.log('📋 Or use connection string:');
    console.log('   DATABASE_URL=postgresql://user:pass@host:port/database');
    console.log('');
    console.log('2. Install dependencies:');
    console.log('   npm install');
    console.log('');
    console.log('3. Test your connection:');
    console.log('   npm run test-db');
    console.log('');
    console.log('4. Run the complete workflow:');
    console.log('   npm run scrape-and-load');
    
    // Test if dependencies are installed
    console.log('\n📦 Checking dependencies...');
    
    const packageJson = JSON.parse(fs.readFileSync(path.join(__dirname, 'package.json'), 'utf8'));
    const requiredDeps = ['dotenv', 'pg', '@supabase/supabase-js'];
    
    const nodeModulesPath = path.join(__dirname, 'node_modules');
    const missingDeps = [];
    
    if (fs.existsSync(nodeModulesPath)) {
        requiredDeps.forEach(dep => {
            const depPath = path.join(nodeModulesPath, dep);
            if (!fs.existsSync(depPath)) {
                missingDeps.push(dep);
            }
        });
        
        if (missingDeps.length === 0) {
            console.log('✅ All dependencies installed');
        } else {
            console.log(`⚠️  Missing dependencies: ${missingDeps.join(', ')}`);
            console.log('💡 Run: npm install');
        }
    } else {
        console.log('⚠️  node_modules not found');
        console.log('💡 Run: npm install');
    }
}

function createDefaultEnvFile(envPath) {
    const defaultEnv = `# Database Configuration
# Fill in your actual credentials

# PostgreSQL/Supabase Database Connection
DB_HOST=localhost
DB_PORT=5432
DB_NAME=your_database_name
DB_USER=your_username
DB_PASSWORD=your_password

# For Supabase (alternative to above)
SUPABASE_URL=https://your-project-id.supabase.co
SUPABASE_ANON_KEY=your-anon-key-here
SUPABASE_SERVICE_KEY=your-service-role-key-here

# Optional: Direct connection string
# DATABASE_URL=postgresql://username:password@host:port/database

# Application Settings
NODE_ENV=development
LOG_LEVEL=info
`;
    
    fs.writeFileSync(envPath, defaultEnv);
}

// Test database connection
async function testDatabaseConnection() {
    console.log('🧪 Testing Database Connection');
    console.log('=' * 30);
    
    try {
        require('dotenv').config();
        
        // Test Supabase connection
        if (process.env.SUPABASE_URL && process.env.SUPABASE_SERVICE_KEY) {
            console.log('📡 Testing Supabase connection...');
            const { createClient } = require('@supabase/supabase-js');
            const supabase = createClient(process.env.SUPABASE_URL, process.env.SUPABASE_SERVICE_KEY);
            
            const { data, error } = await supabase
                .from('sleeper_players')
                .select('count')
                .limit(1);
                
            if (error) {
                console.log(`❌ Supabase test failed: ${error.message}`);
            } else {
                console.log('✅ Supabase connection successful');
            }
        }
        
        // Test PostgreSQL connection
        if (process.env.DATABASE_URL || (process.env.DB_HOST && process.env.DB_USER)) {
            console.log('🐘 Testing PostgreSQL connection...');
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
            
            const pool = new Pool(config);
            
            try {
                const client = await pool.connect();
                const result = await client.query('SELECT NOW()');
                client.release();
                await pool.end();
                
                console.log('✅ PostgreSQL connection successful');
                console.log(`   Server time: ${result.rows[0].now}`);
            } catch (error) {
                console.log(`❌ PostgreSQL test failed: ${error.message}`);
            }
        }
        
        if (!process.env.SUPABASE_URL && !process.env.DATABASE_URL && !process.env.DB_HOST) {
            console.log('⚠️  No database credentials found in .env file');
            console.log('💡 Run: node setup_database.js');
        }
        
    } catch (error) {
        console.error('❌ Test failed:', error.message);
        
        if (error.message.includes('Cannot find module')) {
            console.log('💡 Missing dependencies. Run: npm install');
        }
    }
}

// Main function
function main() {
    const args = process.argv.slice(2);
    
    if (args.includes('--test') || args.includes('-t')) {
        testDatabaseConnection();
    } else {
        setupDatabase();
    }
}

module.exports = { setupDatabase, testDatabaseConnection };

if (require.main === module) {
    main();
}