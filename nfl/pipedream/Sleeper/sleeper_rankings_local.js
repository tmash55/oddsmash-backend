// Local script to validate Sleeper login flow (headful by default)
// Usage (PowerShell):
//   $env:SLEEPER_EMAIL='your@email.com'; $env:SLEEPER_PASSWORD='yourpass'; node nfl/pipedream/Sleeper/sleeper_rankings_local.js
// Or:
//   node nfl/pipedream/Sleeper/sleeper_rankings_local.js --email your@email.com --password yourpass --headless=false

const puppeteer = require('puppeteer');

function parseArg(name, def = undefined) {
  const idx = process.argv.findIndex((a) => a === `--${name}` || a.startsWith(`--${name}=`));
  if (idx === -1) return def;
  const arg = process.argv[idx];
  if (arg.includes('=')) return arg.split('=').slice(1).join('=');
  return process.argv[idx + 1] || def;
}

const delay = (ms) => new Promise((r) => setTimeout(r, ms));

function waitForEnter(prompt = 'Press Enter to continue...') {
  return new Promise((resolve) => {
    process.stdin.resume();
    process.stdout.write(`\n⏸  ${prompt}\n`);
    process.stdin.once('data', () => {
      process.stdin.pause();
      resolve();
    });
  });
}

async function main() {
  // Hardcode here if you prefer not to use env/CLI
  const DEFAULT_EMAIL = 'tyler.maschoff@gmail.com';
  const DEFAULT_PASSWORD = 'Twolvessaints55!';

  const email = parseArg('email', process.env.SLEEPER_EMAIL || DEFAULT_EMAIL);
  const password = parseArg('password', process.env.SLEEPER_PASSWORD || DEFAULT_PASSWORD);
  const headlessArg = parseArg('headless', process.env.HEADLESS || 'false');
  const headless = String(headlessArg).toLowerCase() !== 'false';

  if (!email || !password) {
    console.error('Missing credentials. Provide --email and --password or set SLEEPER_EMAIL/SLEEPER_PASSWORD.');
    process.exit(1);
  }

  const browser = await puppeteer.launch({ headless, args: ['--no-sandbox', '--disable-setuid-sandbox'] });
  const page = await browser.newPage();
  await page.setViewport({ width: 1366, height: 900 });
  await page.setUserAgent('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36');

  try {
    console.log('🌐 Navigating to Sleeper login...');
    const LOGIN_URL = 'https://sleeper.com/login';
    await page.goto(LOGIN_URL, { waitUntil: 'domcontentloaded', timeout: 120000 });
    await delay(1000);

    // Allow manual login/captcha: pre-fill fields to help, but pause for user to complete
    try {
      await page.waitForSelector('input[placeholder*="Enter email" i]', { timeout: 15000 });
      await page.click('input[placeholder*="Enter email" i]', { clickCount: 3 });
      if (email) await page.type('input[placeholder*="Enter email" i]', email, { delay: 20 });
    } catch {}

    console.log('\n🧩 If a CAPTCHA or MFA appears, complete it manually in the browser.');
    console.log('➡️  If not already logged in, enter password and log in.');
    await waitForEnter('After you are fully logged in, press Enter here to continue...');

    // Verify login (best-effort)
    let loggedIn = false;
    try {
      await page.waitForFunction(() => !!document.querySelector('[data-testid*="avatar" i], img[alt*="avatar" i], a[href*="/account" i]'), { timeout: 5000 });
      loggedIn = true;
    } catch {}
    console.log(`Login status: ${loggedIn ? 'detected' : 'not detected (continuing anyway)'}`);

    const shot = 'sleeper_login_result.png';
    await page.screenshot({ path: shot, fullPage: true });
    console.log('📸 Saved screenshot:', shot);

    // Navigate to target draft URL after login
    const TARGET_URL = 'https://sleeper.com/draft/nfl/1259539187615408128';
    console.log('🧭 Navigating to draft:', TARGET_URL);
    await page.goto(TARGET_URL, { waitUntil: 'domcontentloaded', timeout: 120000 });
    await delay(2000);
    const shot2 = 'sleeper_draft_page.png';
    await page.screenshot({ path: shot2, fullPage: true });
    console.log('📸 Saved screenshot:', shot2);

    await browser.close();
    console.log('✅ Done');
  } catch (err) {
    console.error('❌ Error:', err?.message || err);
    try { await browser.close(); } catch {}
    process.exit(1);
  }
}

main();


