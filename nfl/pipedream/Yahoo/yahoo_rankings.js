// Minimal Puppeteer scraper to capture the first 5 players from Yahoo Draft Analysis (Half-PPR)
// and write them to a CSV in this directory.
// Target: https://football.fantasysports.yahoo.com/f1/draftanalysis?type=half-ppr

const fs = require('fs');
const path = require('path');
const puppeteer = require('puppeteer');

function formatTimestamp(date = new Date()) {
  const pad = (n) => String(n).padStart(2, '0');
  const yyyy = date.getFullYear();
  const mm = pad(date.getMonth() + 1);
  const dd = pad(date.getDate());
  const HH = pad(date.getHours());
  const MM = pad(date.getMinutes());
  const SS = pad(date.getSeconds());
  return `${yyyy}${mm}${dd}_${HH}${MM}${SS}`;
}

function toCsvLine(values) {
  return values
    .map((v) => {
      if (v === null || v === undefined) return '';
      const s = String(v);
      if (/[",\n]/.test(s)) {
        return '"' + s.replace(/"/g, '""') + '"';
      }
      return s;
    })
    .join(',');
}

 async function scrapeYahooDraftAnalysis(limit = 300) {
  const url = 'https://football.fantasysports.yahoo.com/f1/draftanalysis?type=standard';
  const headlessEnv = process.env.HEADLESS;
  const headless = headlessEnv ? !(headlessEnv.toLowerCase() === 'false') : false; // default: show browser
  const slowMo = Number(process.env.SLOWMO || '0');
  const delay = (ms) => new Promise((r) => setTimeout(r, ms));

  console.log(`Launching browser (headless=${headless}, slowMo=${slowMo})...`);
  const browser = await puppeteer.launch({ headless, slowMo, args: ['--no-sandbox','--disable-setuid-sandbox'] });
  const page = await browser.newPage();

  // Pipe page console logs to Node console for debugging
  page.on('console', (msg) => {
    try {
      console.log('[PAGE]', msg.type().toUpperCase(), msg.text());
    } catch {}
  });

  // Let all resources load to avoid dynamic-table failures
  let abortedImages = 0;
  try {
    await page.setRequestInterception(false);
  } catch {}

  // Be a bit more human
  await page.setViewport({ width: 1366, height: 900 });
  await page.setUserAgent(
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36'
  );

  console.log(`Navigating to: ${url}`);
  await page.goto(url, { waitUntil: 'networkidle2', timeout: 120000 });
  console.log('Page loaded. Checking key selectors...');
  console.log(`Aborted image/media requests: ${abortedImages}`);

  // Capture JSON/XHR responses for debugging the data feed
  const jsonDumps = [];
  page.on('response', async (res) => {
    try {
      const req = res.request();
      const url = req.url();
      const type = req.resourceType();
      const ct = res.headers()['content-type'] || '';
      if ((type === 'xhr' || type === 'fetch' || ct.includes('application/json')) && url.includes('yahoo')) {
        const text = await res.text();
        if (text && text.length > 200) {
          jsonDumps.push({ url, text: text.slice(0, 5000) });
        }
      }
    } catch {}
  });

  // Quick visibility checks
  const checks = [
    '#fantasy-stat-table',
    'table[data-ts="half-ppr"]',
    'tbody tr[data-ts^="table-row-"]',
    'table',
  ];
  for (const sel of checks) {
    const count = await page.$$eval(sel, (els) => els.length).catch(() => 0);
    console.log(`Selector "${sel}" -> count: ${count}`);
  }

  // Handle potential consent popups if present
  try {
    // Common Yahoo consent selectors (best-effort)
    const consentSelectors = [
      'button[name="agree"]',
      'button#agree',
      'button[aria-label*="Accept"]',
      'button:has-text("Accept")',
    ];
    for (const sel of consentSelectors) {
      const el = await page.$(sel);
      if (el) {
        await el.click();
        await delay(1500);
        break;
      }
    }
  } catch {}

  // Wait for the fantasy table to render (JS-driven). Prefer precise selector.
  try {
    await page.waitForFunction(() => !!document.querySelector('#fantasy-stat-table table'), {
      timeout: 60000,
      polling: 'raf',
    });
    console.log('Detected table inside #fantasy-stat-table');
  } catch (e) {
    console.log('Initial wait for table timed out, attempting scroll to trigger rendering...');
    await page.evaluate(async () => {
      for (let i = 0; i < 5; i++) {
        window.scrollBy(0, window.innerHeight);
        await new Promise((r) => setTimeout(r, 500));
      }
      window.scrollTo(0, 0);
    });
    await delay(1000);
  }

  // Fallback generic wait for any table
  await page.waitForSelector('table', { timeout: 60000 }).catch(() => {});

  // Some content loads inside iframes. Attempt to access same-origin frames to find the table
  const framesInfo = await page.evaluate(() => {
    const infos = [];
    const iframes = Array.from(document.querySelectorAll('iframe'));
    infos.push({ totalIframes: iframes.length });
    return infos;
  });
  console.log('Frame info:', framesInfo);

  // Capture a screenshot for debugging
  try {
    const shot1 = path.join(__dirname, `yahoo_debug_${formatTimestamp()}_loaded.png`);
    await page.screenshot({ path: shot1, fullPage: true });
    console.log('Saved screenshot:', shot1);
  } catch (e) {
    console.log('Screenshot failed:', e?.message || e);
  }

  // Ensure table is sorted by Rank ascending (explicitly click the Rank button)
  try {
    let attempts = 0;
    let sorted = false;
    const getFirstRank = async () => {
      try {
        const val = await page.$eval('#fantasy-stat-table tbody tr td, #fantasy-stat-table tr td', el => (el.textContent || '').trim());
        const n = parseInt(val, 10);
        return isNaN(n) ? null : n;
      } catch { return null; }
    };
    while (attempts < 3 && !sorted) {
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
      if (after === 1 || (before !== null && after !== null && after <= before)) {
        sorted = true;
        break;
      }
      attempts += 1;
    }
    console.log('Sorted by rank asc (best-effort):', attempts, 'attempts');
  } catch (e) {
    console.log('Sort by rank step failed:', e?.message || e);
  }

  // Paginate to collect up to `limit` players capturing rank and name per row
  const collected = [];
  let pageIndex = 0;
  let prevFirst = '';

  while (collected.length < limit) {
    try {
      await page.waitForSelector('#fantasy-stat-table [data-tst="player-name"]', { timeout: 20000 });
    } catch {
      console.log('Timed out waiting for player rows');
      break;
    }

    const rows = await page.evaluate(() => {
      const normalize = (t) => (t || '').replace(/\s+/g, ' ').trim();
      const trs = Array.from(document.querySelectorAll('#fantasy-stat-table tbody tr, #fantasy-stat-table tr'))
        .filter(tr => tr.querySelector('[data-tst="player-name"]'));
      return trs.map(tr => {
        const nameEl = tr.querySelector('[data-tst="player-name"]');
        const name = normalize(nameEl ? nameEl.textContent : '');
        let rank = '';
        const firstTd = tr.querySelector('td');
        if (firstTd) {
          const txt = normalize(firstTd.textContent || '');
          if (/^\d+$/.test(txt)) rank = txt;
        }
        return { rank, name };
      });
    });
    const pageItems = rows.filter(r => r.name);
    console.log(`Page ${pageIndex + 1}: found ${pageItems.length} players`);
    if (pageItems.length === 0) break;

    if (!prevFirst) prevFirst = pageItems[0].name;
    for (const item of pageItems) {
      if (collected.length < limit) collected.push(item);
    }
    if (collected.length >= limit) break;

    // Click next pagination button
    const clicked = await page.evaluate(() => {
      const container = document.querySelector('#fantasy-stat-table');
      if (!container) return { ok: false, reason: 'no-container' };
      const btns = Array.from(container.querySelectorAll('button[role="presentation"]'))
        .filter(b => !b.disabled);
      const nextBtn = btns.find(b => b.querySelector('svg[data-icon="caret-right"]'))
        || document.querySelector('svg[data-icon="caret-right"]')?.closest('button');
      if (!nextBtn || nextBtn.disabled) return { ok: false, reason: 'no-next' };
      nextBtn.click();
      return { ok: true };
    });
    if (!clicked.ok) {
      console.log('Pagination stopped:', clicked.reason);
      break;
    }

    // Wait for first name to change to detect new page
    try {
      await page.waitForFunction((prev) => {
        const el = document.querySelector('#fantasy-stat-table [data-tst="player-name"]');
        return el && el.textContent.trim() !== prev;
      }, { timeout: 15000 }, prevFirst);
    } catch {
      console.log('Pagination wait timeout; continuing');
    }
    try {
      prevFirst = await page.$eval('#fantasy-stat-table [data-tst="player-name"]', el => el.textContent.trim());
    } catch {}
    await delay(500);
    pageIndex++;
  }

  // If rank cells were empty or unsorted, fallback to sequential ranks
  let players = collected.map((item, idx) => ({
    rank: item.rank && /^\d+$/.test(item.rank) ? item.rank : String(idx + 1),
    name: item.name,
  }));

  if (players.length === 0) {
    console.log('No players parsed. Saving page HTML for debugging...');
    try {
      const htmlPath = path.join(__dirname, `yahoo_debug_${formatTimestamp()}_page.html`);
      const html = await page.content();
      fs.writeFileSync(htmlPath, html, 'utf8');
      console.log('Saved page HTML:', htmlPath);
    } catch (e) {
      console.log('Saving page HTML failed:', e?.message || e);
    }
  }

  await browser.close();

  return players;
}

async function main() {
  try {
    const maxPlayers = parseInt(process.env.LIMIT || '300', 10);
    console.log(`Scraping first ${maxPlayers} players from Yahoo Draft Analysis (Half-PPR)...`);
    const players = await scrapeYahooDraftAnalysis(maxPlayers);

    if (!players || players.length === 0) {
      console.error('No players extracted. The page structure may have changed or requires login.');
      process.exit(1);
    }

    const timestamp = formatTimestamp();
    const outName = `yahoo_rankings_top${players.length}_${timestamp}.csv`;
    const outPath = path.join(__dirname, outName);

    const header = ['rank', 'name'];
    const lines = [toCsvLine(header)];
    for (const p of players) {
      lines.push(toCsvLine([p.rank, p.name]));
    }

    fs.writeFileSync(outPath, lines.join('\n'), 'utf8');

    console.log('Saved CSV:', outPath);
    console.log('Sample rows:');
    console.table(players);
  } catch (err) {
    console.error('Scrape failed:', err?.message || err);
    process.exit(1);
  }
}

if (require.main === module) {
  main();
}


