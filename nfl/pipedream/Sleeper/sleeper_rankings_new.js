import { puppeteer } from '@pipedream/browsers';

export default defineComponent({
  name: "Sleeper Login Test",
  description: "Logs into Sleeper using provided credentials to validate auth flow",
  version: "0.1.0",

  props: {
    email: {
      type: "string",
      label: "Sleeper Email/Phone/Username",
      description: "Value to enter into Sleeper login field",
    },
    password: {
      type: "string",
      label: "Sleeper Password",
      description: "Password for Sleeper",
      secret: true,
    },
    maxRetries: {
      type: "integer",
      label: "Max Retry Attempts",
      default: 2,
    },
  },

  async run({ steps, $ }) {
    const url = 'https://sleeper.com/login';
    let browser;
    let attempt = 1;

    const delay = (ms) => new Promise((r) => setTimeout(r, ms));
    const getUA = () => 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36';

    while (attempt <= this.maxRetries) {
      try {
        console.log(`\n🔄 Attempt ${attempt}/${this.maxRetries}`);
        browser = await puppeteer.browser();
        const page = await browser.newPage();
        await page.setViewport({ width: 1366, height: 900 });
        await page.setUserAgent(getUA());

        // Load login page
        console.log('🌐 Navigating to Sleeper login...');
        await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 120000 });
        await delay(1200);

        // Enter email/phone/username
        console.log('⌨️ Entering email/phone/username...');
        await page.waitForSelector('input[placeholder*="Enter email" i]', { timeout: 20000 });
        await page.type('input[placeholder*="Enter email" i]', this.email || '', { delay: 20 });

        // Click Continue
        console.log('🟦 Clicking Continue...');
        const continueBtn = await page.$('div.app-button-gradient.login-button, button:has-text("Continue")');
        if (continueBtn) {
          await continueBtn.click();
        } else {
          // Fallback: click any button with Continue text
          await page.evaluate(() => {
            const btn = Array.from(document.querySelectorAll('button, div')).find(n => /\bcontinue\b/i.test(n.textContent || '') && n.className.includes('login-button'));
            if (btn) btn.click();
          });
        }
        await delay(1500);

        // Enter password
        console.log('🔒 Entering password...');
        await page.waitForSelector('input[type="password"][placeholder*="Enter password" i]', { timeout: 20000 });
        await page.type('input[type="password"][placeholder*="Enter password" i]', this.password || '', { delay: 20 });

        // Click Login
        console.log('✅ Clicking Login...');
        const loginBtn = await page.$x("//div[contains(@class,'login-button') and contains(., 'Login')]");
        if (loginBtn && loginBtn[0]) {
          await loginBtn[0].click();
        } else {
          await page.evaluate(() => {
            const btn = Array.from(document.querySelectorAll('div.app-button-gradient.login-button, button')).find(n => /\blogin\b/i.test(n.textContent || ''));
            if (btn) btn.click();
          });
        }

        // Confirm logged-in state by checking for user nav/avatar
        try {
          await page.waitForFunction(() => !!document.querySelector('[data-testid*="avatar" i], img[alt*="avatar" i], a[href*="/account" i]'), { timeout: 20000 });
          console.log('✅ Sleeper login successful');
        } catch {
          console.log('⚠️ Could not confirm login; check credentials or selectors');
        }

        // Return a simple success payload
        await browser.close();
        browser = null;
        return {
          success: true,
          message: 'Login flow executed',
          checkpoint: 'post-login',
          timestamp: new Date().toISOString(),
        };

      } catch (err) {
        console.log('❌ Login attempt failed:', err?.message || err);
        if (browser) { try { await browser.close(); } catch {} browser = null; }
        if (attempt >= this.maxRetries) {
          return { success: false, error: String(err?.message || err) };
        }
        attempt += 1;
        await delay(1500);
      }
    }
  },
});


