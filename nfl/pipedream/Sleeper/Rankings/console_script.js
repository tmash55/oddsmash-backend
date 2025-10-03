//use this script in the console in the draft room so that we can get the top 300 players from rankings.


(async () => {
    const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  
    // ---------- SETTINGS ----------
    const TARGET_FIRST_N = 300;
    const ROW_SELECTOR   = '.player-rank-item2';
    const RANK_SELECTOR  = '.rank';
    const NAME_WRAPPER   = '.name-wrapper';
    const POSITION_SEL   = '.position';
    const TEAM_SEL       = '.team';
  
    // If the list uses a scroll container, put its selector here (else null to use window)
    const SCROLLER = null; // e.g. '.virtual-list', '.table-scroll'
  
    // ---------- FIND SCROLLER (auto if possible) ----------
    let scroller = SCROLLER ? document.querySelector(SCROLLER) : null;
    if (!scroller) {
      // Try to auto-detect a scrollable ancestor of the first row
      const firstRow = document.querySelector(ROW_SELECTOR);
      const isScrollable = el => el && el.scrollHeight > el.clientHeight;
      let el = firstRow ? firstRow.parentElement : null;
      while (el && !isScrollable(el) && el !== document.body) el = el.parentElement;
      if (isScrollable(el)) scroller = el;
    }
  
    const scrollToTop = () => {
      if (scroller) scroller.scrollTop = 0;
      else window.scrollTo(0, 0);
    };
    const scrollToBottom = () => {
      if (scroller) scroller.scrollTop = scroller.scrollHeight;
      else window.scrollTo(0, document.documentElement.scrollHeight);
    };
  
    const getRows = () => [...document.querySelectorAll(ROW_SELECTOR)];
  
    function parseRow(row) {
      const rkTxt = row.querySelector(RANK_SELECTOR)?.textContent?.trim();
      const rank = rkTxt ? Number(rkTxt.replace(/[^\d]/g, '')) : NaN;
  
      const nameWrap = row.querySelector(NAME_WRAPPER);
      let name = '';
      if (nameWrap) {
        const tn = [...nameWrap.childNodes].find(n => n.nodeType === Node.TEXT_NODE && n.textContent.trim());
        name = (tn?.textContent || '').trim();
      }
  
      const posEl = row.querySelector(POSITION_SEL);
      const team  = posEl?.querySelector(TEAM_SEL)?.textContent?.trim() || '';
      let position = '';
      if (posEl) {
        const raw = posEl.textContent || '';
        position = raw.replace(team, '').replace(/\s+/g, ' ').trim();
      }
      return { rank, name, team, position };
    }
  
    // ---------- START FROM TOP ----------
    scrollToTop();
    await sleep(200);
  
    // Collect exactly first N by rank
    const byRank = new Map();
    let stagnant = 0;
  
    while (byRank.size < TARGET_FIRST_N && stagnant < 50) {
      // Read visible rows and store any ranks within 1..N
      const rows = getRows();
      let addedThisPass = 0;
  
      for (const row of rows) {
        const item = parseRow(row);
        if (!Number.isFinite(item.rank)) continue;
        if (item.rank >= 1 && item.rank <= TARGET_FIRST_N && item.name) {
          if (!byRank.has(item.rank)) {
            byRank.set(item.rank, item);
            addedThisPass++;
          }
        }
      }
  
      if (addedThisPass === 0) {
        stagnant++;
      } else {
        stagnant = 0;
      }
  
      // Scroll a little more to trigger the next batch
      if (rows.length) {
        rows[rows.length - 1].scrollIntoView({ block: 'end' });
      }
      scrollToBottom();
      await sleep(150);
    }
  
    // Make an ordered list of 1..N (only those we actually captured)
    const items = [...byRank.entries()]
      .sort((a,b) => a[0] - b[0])
      .map(([_, v]) => v);
  
    // ---------- SAVE TXT ----------
    const txt = items.map(i => `${i.rank}. ${i.name} (${i.team}) - ${i.position}`).join('\n');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([txt], { type: 'text/plain' }));
    a.download = `sleeper_rankings_top_${items.length}.txt`;
    a.click();
  
    // ---------- SAVE CSV ----------
    const csvHeader = 'rank,name,team,position\n';
    const csvBody = items
      .map(i => `${i.rank},"${i.name.replace(/"/g,'""')}",${i.team},${i.position}`)
      .join('\n');
    const b = document.createElement('a');
    b.href = URL.createObjectURL(new Blob([csvHeader + csvBody], { type: 'text/csv' }));
    b.download = `sleeper_rankings_top_${items.length}.csv`;
    b.click();
  
    console.log(`Captured ${items.length} / ${TARGET_FIRST_N}. If short, set SCROLLER to the exact scroll container and rerun.`);
  })();
  