import { puppeteer } from '@pipedream/browsers';

export default defineComponent({
  name: "Yahoo Draft Analysis (Half-PPR) Scraper",
  description: "Scrapes Yahoo Fantasy Football Draft Analysis and returns rank, name, Team, Position, with pagination",
  version: "0.1.0",

  props: {
    maxRetries: {
      type: "integer",
      label: "Max Retry Attempts",
      description: "Number of retry attempts if scraping fails",
      default: 3,
    },
    limit: {
      type: "integer",
      label: "Max Players",
      description: "Maximum number of players to collect",
      default: 300,
    },
    platformId: {
      type: "integer",
      label: "Platform ID",
      description: "Yahoo platform ID to include with each record",
      default: 2,
    },
    scoring: {
      type: "string",
      label: "Scoring Format",
      description: "Yahoo scoring format path segment",
      default: "standard",
      optional: true,
    },
  },

  async run({ steps, $ }) {
    const url = `https://football.fantasysports.yahoo.com/f1/draftanalysis?type=${this.scoring || 'half-ppr'}`;
    const maxRetries = this.maxRetries;
    const LIMIT = this.limit;
    let browser;
    let attempt = 1;

    const delay = (ms) => new Promise((r) => setTimeout(r, ms));

    const getRandomUserAgent = () => {
      const uas = [
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
      ];
      return uas[Math.floor(Math.random() * uas.length)];
    };

    while (attempt <= maxRetries) {
      try {
        console.log(`\n🔄 Attempt ${attempt}/${maxRetries}`);
        console.log('🚀 Launching browser...');
        browser = await puppeteer.browser();
        const page = await browser.newPage();
        await page.setViewport({ width: 1366, height: 900 });
        await page.setUserAgent(getRandomUserAgent());

        // Interception: allow CSS/fonts, block only images/media for performance
        await page.setRequestInterception(true);
        page.on('request', (request) => {
          const type = request.resourceType();
          if ([ 'image', 'media' ].includes(type)) {
            request.abort();
          } else {
            request.continue();
          }
        });

        console.log(`🌐 Navigating to: ${url}`);
        await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 120000 });
        await delay(1000);

        // Best-effort consent click
        try {
          const consentSelectors = [
            'button[name="agree"]',
            'button#agree',
            'button[aria-label*="Accept"]',
          ];
          for (const sel of consentSelectors) {
            const el = await page.$(sel);
            if (el) { await el.click(); await delay(800); break; }
          }
        } catch {}

        // Wait for table container
        await page.waitForSelector('#fantasy-stat-table', { timeout: 30000 });

        // Ensure sort by Rank: click the exact Rank button inside the table header
        try {
          let sorted = false;
          const getFirstRank = async () => {
            try {
              const txt = await page.$eval('#fantasy-stat-table tbody tr td, #fantasy-stat-table tr td', el => (el.textContent || '').trim());
              const n = parseInt(txt, 10);
              return Number.isNaN(n) ? null : n;
            } catch { return null; }
          };
          for (let i = 0; i < 3 && !sorted; i++) {
            const before = await getFirstRank();
            await page.evaluate(() => {
              const container = document.querySelector('#fantasy-stat-table');
              if (!container) return;
              const btns = Array.from(container.querySelectorAll('button'));
              const rankBtn = btns.find(b => (b.textContent || '').trim().toLowerCase() === 'rank');
              if (rankBtn) rankBtn.click();
            });
            await delay(600);
            const after = await getFirstRank();
            if (after === 1 || (before !== null && after !== null && after <= before)) sorted = true;
          }
        } catch (e) {
          console.log('⚠️ Rank sort step failed:', e?.message || e);
        }

        const results = [];
        const positionCounts = {};
        let prevFirstName = '';

        while (results.length < LIMIT) {
          await page.waitForSelector('#fantasy-stat-table [data-tst="player-name"]', { timeout: 30000 });

          const pageRows = await page.evaluate(() => {
            const normalize = (t) => (t || '').replace(/\s+/g, ' ').trim();
            const rows = Array.from(document.querySelectorAll('#fantasy-stat-table tbody tr, #fantasy-stat-table tr'))
              .filter(tr => tr.querySelector('[data-tst="player-name"]'));
            return rows.map(tr => {
              const name = normalize(tr.querySelector('[data-tst="player-name"]').textContent);
              let rank = '';
              const firstTd = tr.querySelector('td');
              if (firstTd) {
                const txt = normalize(firstTd.textContent || '');
                if (/^\d+$/.test(txt)) rank = txt;
              }
              // Position
              const posEl = tr.querySelector('[data-tst="player-position"]');
              const position = normalize(posEl ? posEl.textContent : '');
              // Team abbreviation is usually the leading text in the same container as position (e.g., "Was - QB")
              let team = '';
              if (posEl && posEl.parentElement) {
                const parentText = normalize(posEl.parentElement.textContent || '');
                const m = parentText.match(/^([A-Za-z]{2,4})\s*-\s*/);
                if (m) team = m[1];
              }
              return { rank, name, position, team };
            }).filter(r => r.name);
          });

          if (pageRows.length === 0) break;
          if (!prevFirstName) prevFirstName = pageRows[0].name;

          for (const row of pageRows) {
            if (results.length >= LIMIT) break;
            const posUpper = (row.position || '').toUpperCase();
            const nextPosRank = posUpper ? ((positionCounts[posUpper] || 0) + 1) : null;
            if (posUpper) positionCounts[posUpper] = nextPosRank;
            results.push({
              overall_rank: row.rank && /^\d+$/.test(row.rank) ? parseInt(row.rank, 10) : results.length + 1,
              full_name: row.name,
              Team: (row.team || '').toUpperCase(),
              Position: posUpper,
              position_rank: nextPosRank,
              platform_id: this.platformId,
            });
          }

          if (results.length >= LIMIT) break;

          // Next page
          const canGoNext = await page.evaluate(() => {
            const container = document.querySelector('#fantasy-stat-table');
            if (!container) return false;
            const btns = Array.from(container.querySelectorAll('button[role="presentation"]'))
              .filter(b => !b.disabled);
            const nextBtn = btns.find(b => b.querySelector('svg[data-icon="caret-right"]'))
              || document.querySelector('svg[data-icon="caret-right"]').closest('button');
            if (!nextBtn || nextBtn.disabled) return false;
            nextBtn.click();
            return true;
          });

          if (!canGoNext) break;

          // Wait for first name to change
          try {
            await page.waitForFunction((prev) => {
              const el = document.querySelector('#fantasy-stat-table [data-tst="player-name"]');
              return el && el.textContent && el.textContent.trim() !== prev;
            }, { timeout: 15000 }, prevFirstName);
          } catch {}

          try {
            prevFirstName = await page.$eval('#fantasy-stat-table [data-tst="player-name"]', el => el.textContent.trim());
          } catch {}

          await delay(400);
        }

        // Close the browser before returning
        await browser.close();
        browser = null;

        console.log(`✅ Collected ${results.length} players`);

        return {
          success: true,
          total_players: results.length,
          data: results,
          sample: results.slice(0, 5),
          source_url: url,
          scoring: this.scoring || 'half-ppr',
          platform_id: this.platformId,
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
        await delay(1500);
        attempt += 1;
      }
    }
  },
});


