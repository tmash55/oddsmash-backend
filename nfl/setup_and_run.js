const { execSync } = require('child_process');
const fs = require('fs');
const path = require('path');

function runCommand(command, description) {
    console.log(`\n🔄 ${description}...`);
    try {
        execSync(command, { stdio: 'inherit', cwd: __dirname });
        console.log(`✅ ${description} completed`);
        return true;
    } catch (error) {
        console.error(`❌ ${description} failed:`, error.message);
        return false;
    }
}

function checkNodeVersion() {
    const nodeVersion = process.version;
    const majorVersion = parseInt(nodeVersion.slice(1).split('.')[0]);
    
    console.log(`📋 Node.js version: ${nodeVersion}`);
    
    if (majorVersion < 16) {
        console.error('❌ Node.js version 16 or higher is required');
        console.log('💡 Please update Node.js: https://nodejs.org/');
        return false;
    }
    
    console.log('✅ Node.js version is compatible');
    return true;
}

function checkFiles() {
    const requiredFiles = [
        'sleeper_adp_scraper.js',
        'package.json'
    ];
    
    console.log('\n📁 Checking required files...');
    
    for (const file of requiredFiles) {
        const filePath = path.join(__dirname, file);
        if (!fs.existsSync(filePath)) {
            console.error(`❌ Missing required file: ${file}`);
            return false;
        }
        console.log(`✅ Found: ${file}`);
    }
    
    return true;
}

async function main() {
    console.log('🏈 Sleeper ADP Scraper - Setup & Run');
    console.log('====================================');
    
    // Check Node.js version
    if (!checkNodeVersion()) {
        process.exit(1);
    }
    
    // Check required files
    if (!checkFiles()) {
        process.exit(1);
    }
    
    // Install dependencies
    const installSuccess = runCommand('npm install', 'Installing dependencies');
    if (!installSuccess) {
        console.log('\n💡 Try running manually: npm install');
        process.exit(1);
    }
    
    console.log('\n🎉 Setup completed successfully!');
    console.log('\n🚀 Starting the scraper...');
    console.log('=' * 40);
    
    // Run the scraper
    const runSuccess = runCommand('node sleeper_adp_scraper.js', 'Running ADP scraper');
    
    if (runSuccess) {
        console.log('\n🎊 All done! Check the generated CSV file.');
    } else {
        console.log('\n❌ Scraper failed. Check the error messages above.');
        process.exit(1);
    }
}

// Export for testing
module.exports = { checkNodeVersion, checkFiles };

// Run if called directly
if (require.main === module) {
    main().catch(error => {
        console.error('💥 Unexpected error:', error.message);
        process.exit(1);
    });
}