import { puppeteer } from '@pipedream/browsers';

export default defineComponent({
  name: "Sleeper Mock Draft Scraper",
  description: "Logs into Sleeper and scrapes the player table from a mock draft room",
  version: "0.3.0",
  
  props: {
    maxRetries: {
      type: "integer",
      label: "Max Retry Attempts",
      description: "Number of retry attempts if scraping fails",
      default: 3,
    },
    email: {
      type: "string",
      label: "Sleeper Email",
      description: "Account email to log into Sleeper",
    },
    password: {
      type: "string",
      label: "Sleeper Password",
      description: "Account password to log into Sleeper",
      secret: true,
    },
    draftId: {
      type: "string",
      label: "Mock Draft ID",
      description: "Sleeper mock draft ID (e.g. 123456789012345678)",
    },
    draftUrl: {
      type: "string",
      label: "Mock Draft URL",
      description: "Alternative to draftId; a full URL to the mock draft page",
    },
  },

  async run({ steps, $ }) {
    console.log('🏈 Starting Sleeper Mock Draft Scraper (Pipedream)');
    console.log('='.repeat(50));
    
    const maxRetries = this.maxRetries;
    let browser;
    let attempt = 1;

    const randomDelay = (min = 800, max = 1600) => new Promise((resolve) => setTimeout(resolve, Math.floor(Math.random() * (max - min + 1)) + min));
    
    const getRandomUserAgent = () => {
      const userAgents = [
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
      ];
      return userAgents[Math.floor(Math.random() * userAgents.length)];
    };
    
    const extractDraftId = (urlOrId) => {
      if (!urlOrId) return null;
      const input = String(urlOrId).trim();
      // If it's already a numeric ID
      if (/^\d{6,}$/.test(input)) return input;
      // Try as URL
      try {
        const u = new URL(input);
        const path = u.pathname || '';
        // Prefer a long numeric segment anywhere in the path
        let m = path.match(/(\d{6,})/);
        if (m) return m[1];
        // Fallbacks for older patterns
        m = path.match(/draft\/(?:[a-z]+\/)?([A-Za-z0-9]+)/i);
        if (m) return m[1];
      } catch {}
      // Last resort: scan the string for a long number
      const m2 = input.match(/(\d{6,})/);
      return m2 ? m2[1] : null;
    };

    while (attempt <= maxRetries) {
      try {
        console.log(`\n🔄 Attempt ${attempt}/${maxRetries}`);
        
        // Launch browser
        browser = await puppeteer.browser();
        const page = await browser.newPage();
        await page.setViewport({ width: 1366, height: 900 });
        await page.setUserAgent(getRandomUserAgent());

        // Block heavy resources
        await page.setRequestInterception(true);
        page.on('request', (request) => {
          const type = request.resourceType();
          if (['image', 'stylesheet', 'font', 'media'].includes(type)) {
            request.abort();
          } else {
            request.continue();
          }
        });

        // Navigate to Sleeper and log in (best-effort)
        console.log('🌐 Opening Sleeper...');
        await page.goto('https://sleeper.com/', { waitUntil: 'domcontentloaded', timeout: 120000 });
        await randomDelay();

        try {
          // Open login modal/page
          const loginSelectors = [
            'a[href="/login"]',
            'a[href="https://sleeper.com/login"]',
            'button:has-text("Log In")',
            'button:has-text("Sign In")',
          ];
          let clicked = false;
          for (const sel of loginSelectors) {
            const el = await page.$(sel);
            if (el) { await el.click(); clicked = true; break; }
          }
          if (!clicked) {
            await page.evaluate(() => {
              const link = Array.from(document.querySelectorAll('a')).find(a => /login/i.test(a.textContent || '') || /login/.test(a.getAttribute('href') || ''));
              link && link.click();
            });
          }
          await randomDelay();

          // Fill credentials if provided
          if (this.email && this.password) {
            await page.waitForSelector('input[type="email"], input[name="email"]', { timeout: 15000 });
            const emailSel = await page.$('input[type="email"], input[name="email"]');
            const passSel = await page.$('input[type="password"], input[name="password"]');
            if (emailSel && passSel) {
              await emailSel.click({ clickCount: 3 });
              await emailSel.type(this.email, { delay: 20 });
              await passSel.type(this.password, { delay: 20 });
              // Click login
              const submit = await page.$('button[type="submit"], button:has-text("Log In"), button:has-text("Sign In")');
              if (submit) await submit.click();
            }

            // Wait for user area to appear (avatar or nav change). Best-effort with timeout
            try {
              await page.waitForFunction(
                () => !!document.querySelector('img[alt*="avatar" i], [data-testid*="avatar" i]'),
                { timeout: 15000 }
              );
              console.log('✅ Logged into Sleeper');
            } catch {
              console.log('⚠️ Login not confirmed; continuing (public data should still be accessible)');
            }
          } else {
            console.log('ℹ️ No credentials provided; continuing without login');
          }
        } catch (e) {
          console.log('⚠️ Login flow encountered an issue, continuing:', e?.message || e);
        }

        // Resolve draft id
        const draftId = extractDraftId(this.draftId || this.draftUrl);
        if (!draftId) {
          throw new Error('No valid mock draft ID or URL provided');
        }

        // Open the mock draft page (new and legacy routes)
        const possibleDraftUrls = [
          `https://sleeper.com/draft/nfl/${draftId}`,
          `https://sleeper.com/draft/nfl/mock/${draftId}`,
          `https://sleeper.com/mock/draft/${draftId}`,
          `https://sleeper.com/mock/nfl/draft/${draftId}`,
        ];
        let opened = false;
        let openedUrl = null;
        for (const du of possibleDraftUrls) {
          try {
            console.log(`🧭 Opening mock draft page: ${du}`);
            await page.goto(du, { waitUntil: 'domcontentloaded', timeout: 60000 });
            await randomDelay(1200, 1800);
            opened = true;
            openedUrl = du;
            break;
          } catch {}
        }
        if (!opened) throw new Error('Could not open mock draft page');

        // Accept cookies if present
        try {
          const accept = await page.$('#onetrust-accept-btn-handler');
          if (accept) { await accept.click(); await randomDelay(800, 1200); }
        } catch {}

        // Click "Join Draft" if present (robust)
        try {
          let clicked = false;
          const tryClick = async (handle) => {
            if (!handle) return false;
            try { await handle.evaluate((el) => el.scrollIntoView({ block: 'center', inline: 'center' })); } catch {}
            try { await handle.click({ delay: 20 }); return true; } catch {}
            return false;
          };

          let handle = await page.$('button[data-testid="join-draft"]');
          if (await tryClick(handle)) clicked = true;

          if (!clicked) {
            const [xBtn] = await page.$x("//button[contains(translate(normalize-space(.), 'abcdefghijklmnopqrstuvwxyz', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'), 'JOIN DRAFT')]");
            if (await tryClick(xBtn)) clicked = true;
          }

          if (!clicked) {
            const textBtn = await page.evaluateHandle(() => {
              const btns = Array.from(document.querySelectorAll('button'));
              return btns.find(b => /\\bjoin\\s+draft\\b/i.test(b.textContent || '')) || null;
            });
            if (await tryClick(textBtn.asElement())) clicked = true;
          }

          if (clicked) await randomDelay(1500, 2500);
        } catch {}

        // Wait for player table/grid to be present (use multiple selector fallbacks)
        const playerRowSelectors = [
          'div.PlayerGrid__Player-sc-1f5gwyh-1',
          '[data-testid="player-row"]',
          '[class*="PlayerGrid__Player"]',
          'div.player-grid div.player-row',
        ];
        let foundSelector = null;
        for (const sel of playerRowSelectors) {
          try {
            await page.waitForSelector(sel, { timeout: 12000 });
            foundSelector = sel;
            break;
          } catch {}
        }
        if (!foundSelector) throw new Error('Player grid not found');

        // Scroll the player list container (or the page) to load all entries
        const scrolledCount = await page.evaluate(async (sel) => {
          const sleep = (ms) => new Promise(r => setTimeout(r, ms));
          const containerCandidates = [
            document.querySelector('[data-testid="player-list"]'),
            document.querySelector('[class*="player-list" i]'),
            document.querySelector('[class*="PlayerGrid" i]'),
            document.scrollingElement || document.documentElement,
          ].filter(Boolean);
          const container = containerCandidates[0];
          let last = -1;
          let sameCount = 0;
          for (let i = 0; i < 60; i++) { // up to ~60 scrolls
            container.scrollTo({ top: container.scrollHeight, behavior: 'auto' });
            await sleep(600);
            const rows = Array.from(document.querySelectorAll(sel));
            if (rows.length === last) {
              sameCount += 1;
              if (sameCount >= 3) break; // stop after stability
            } else {
              sameCount = 0;
            }
            last = rows.length;
          }
          return Array.from(document.querySelectorAll(sel)).length;
        }, foundSelector);
        console.log(`📜 Visible player rows after scroll: ${scrolledCount}`);

        // Extract players
        const players = await page.$$eval(foundSelector, (nodes) => {
          const getText = (el, selectors) => {
            for (const s of selectors) {
              const n = el.querySelector(s);
              if (n && n.textContent) return n.textContent.trim();
            }
            return '';
          };
          return nodes.map((node) => {
            const name = getText(node, ['div.player-name', '[data-testid="player-name"]', '[class*="player-name" i]']);
            const position = getText(node, ['div.player-position', '[data-testid="player-position"]', '[class*="player-position" i]']);
            const team = getText(node, ['div.player-team', '[data-testid="player-team"]', '[class*="player-team" i]']);
            return { full_name: name, Position: position, Team: team };
          }).filter(p => p.full_name);
        });

        await browser.close();
        browser = null;

        console.log(`✅ Retrieved ${players.length} players from grid`);
        return {
          success: true,
          draft_id: draftId,
          total_players: players.length,
          sample_players: players.slice(0, 10),
          data: players,
          source_url: openedUrl,
        };
      } catch (error) {
        console.error(`❌ Attempt ${attempt} failed:`, error?.message || error);
        if (browser) {
          try { await browser.close(); } catch {}
          browser = null;
        }
        if (attempt >= maxRetries) {
          return { success: false, error: String(error?.message || error) };
        }
        await randomDelay(1500, 3000);
        attempt += 1;
      }
    }
  },
});