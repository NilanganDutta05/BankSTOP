/* BankSTOP — theme, progress tracking, search/filters and answer helpers.
   No dependencies; runs on both the home page and every subject page. */
(() => {
  'use strict';

  const THEME_KEY = 'bankstop.theme';
  const PROGRESS_KEY = 'bankstop.progress.v1';
  const root = document.documentElement;

  /* ------------------------------------------------------------- storage */

  const storage = {
    getRaw(key) { try { return localStorage.getItem(key); } catch { return null; } },
    setRaw(key, value) { try { localStorage.setItem(key, value); } catch { /* storage blocked */ } },
    getJSON(key, fallback) {
      try {
        const raw = localStorage.getItem(key);
        return raw == null ? fallback : JSON.parse(raw);
      } catch { return fallback; }
    },
    setJSON(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* storage blocked */ } },
  };

  function loadProgress() {
    const p = storage.getJSON(PROGRESS_KEY, {});
    return p && typeof p === 'object' && !Array.isArray(p) ? p : {};
  }

  function subjectDone(store, slug) {
    const sub = store[slug];
    return sub && typeof sub === 'object' && !Array.isArray(sub) ? sub : {};
  }

  /* --------------------------------------------------------------- theme */

  function currentTheme() {
    if (root.dataset.theme === 'light' || root.dataset.theme === 'dark') return root.dataset.theme;
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  }

  function applyTheme(theme, persist) {
    if (theme === 'light' || theme === 'dark') root.dataset.theme = theme;
    else delete root.dataset.theme;
    if (persist) storage.setRaw(THEME_KEY, theme);
    const label = currentTheme() === 'dark' ? 'Switch to light theme' : 'Switch to dark theme';
    document.querySelectorAll('[data-theme-toggle]').forEach((btn) => {
      btn.setAttribute('aria-label', label);
      btn.title = label;
    });
  }

  function initTheme() {
    applyTheme(storage.getRaw(THEME_KEY), false);
    document.querySelectorAll('[data-theme-toggle]').forEach((btn) => {
      btn.addEventListener('click', () => {
        applyTheme(currentTheme() === 'dark' ? 'light' : 'dark', true);
      });
    });
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    if (mq.addEventListener) {
      mq.addEventListener('change', () => {
        if (!root.dataset.theme || (root.dataset.theme !== 'light' && root.dataset.theme !== 'dark')) applyTheme(null, false);
      });
    }
  }

  /* -------------------------------------------------------- answer helpers */

  // Copy the header text of each column onto the body cells so narrow screens
  // can show tables as stacked cards with labels instead of a wide grid.
  function labelTables() {
    document.querySelectorAll('table').forEach((tbl) => {
      const headRow = tbl.tHead && tbl.tHead.rows[0];
      if (!headRow) return;
      tbl.classList.add('stack');
      tbl.querySelectorAll('tbody tr').forEach((tr) => {
        let col = 0;
        Array.from(tr.cells).forEach((cell) => {
          const label = headRow.cells[col] ? headRow.cells[col].textContent.trim() : '';
          cell.dataset.l = label;
          col += cell.colSpan || 1;
        });
      });
    });
  }

  function addCopyButtons() {
    document.querySelectorAll('.ans pre.code').forEach((pre) => {
      if (pre.querySelector('.copy')) return;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'copy';
      btn.textContent = 'Copy';
      btn.setAttribute('aria-label', 'Copy code block');
      btn.addEventListener('click', async () => {
        const code = pre.querySelector('code');
        const text = code ? code.innerText : pre.innerText;
        try {
          await navigator.clipboard.writeText(text);
          btn.textContent = 'Copied';
        } catch {
          btn.textContent = 'Select & copy';
        }
        setTimeout(() => { btn.textContent = 'Copy'; }, 1400);
      });
      pre.appendChild(btn);
    });
  }

  /* ----------------------------------------------------------- home page */

  function initHome() {
    const store = loadProgress();
    let studiedTotal = 0;

    document.querySelectorAll('[data-subject-card]').forEach((card) => {
      const slug = card.dataset.subject;
      const total = Number(card.dataset.total) || 0;
      const count = Math.min(Object.keys(subjectDone(store, slug)).length, total);
      studiedTotal += count;

      const txt = card.querySelector('[data-progress-text]');
      const bar = card.querySelector('[data-progress-bar]');
      if (txt) {
        txt.textContent = count === 0
          ? 'Not started yet'
          : count === total
            ? `All ${total} studied — nice`
            : `${count} of ${total} studied`;
      }
      if (bar) bar.style.width = total ? `${(count / total) * 100}%` : '0%';
      card.classList.toggle('is-started', count > 0);
    });

    const el = document.getElementById('home-studied');
    if (el) el.textContent = String(studiedTotal);
  }

  /* -------------------------------------------------------- subject page */

  function initSubject() {
    const slug = document.body.dataset.subject;
    const list = document.getElementById('list');
    if (!slug || !list) return;

    const cards = Array.from(list.querySelectorAll('.card'));
    const total = cards.length;
    const units = Array.from(list.querySelectorAll('.unit'));

    const store = loadProgress();
    const doneMap = { ...subjectDone(store, slug) };
    const commit = () => { store[slug] = doneMap; storage.setJSON(PROGRESS_KEY, store); };

    const searchText = new Map(cards.map((card) => [
      card,
      `${card.querySelector('.qt')?.textContent || ''} ${card.querySelector('.ans')?.textContent || ''}`.toLowerCase(),
    ]));

    const q = document.getElementById('q');
    const fm = document.getElementById('fm');
    const fd = document.getElementById('fd');
    const fs = document.getElementById('fs');
    const shown = document.getElementById('shown');
    const empty = document.getElementById('empty');
    const openAllBtn = document.getElementById('openall');
    const clearBtn = document.getElementById('clear-filters');

    const unitTotals = new Map(units.map((sec) => [sec.dataset.unit, sec.querySelectorAll('.card').length]));

    function updateProgressUI() {
      let allDone = 0;
      unitTotals.forEach((uTotal, unitId) => {
        const count = cards.filter((c) => c.dataset.u === unitId && doneMap[c.dataset.id]).length;
        allDone += count;

        const bar = document.querySelector(`[data-unit-bar="${unitId}"]`);
        const txt = document.querySelector(`[data-unit-text="${unitId}"]`);
        const card = document.querySelector(`[data-unit-card="${unitId}"]`);
        if (bar) bar.style.width = uTotal ? `${(count / uTotal) * 100}%` : '0%';
        if (txt) txt.textContent = `${count} of ${uTotal} studied`;
        if (card) card.classList.toggle('is-complete', uTotal > 0 && count === uTotal);
      });

      const stat = document.getElementById('subject-studied');
      if (stat) stat.textContent = String(allDone);

      const heroBar = document.getElementById('subject-bar');
      if (heroBar) heroBar.style.width = total ? `${(allDone / total) * 100}%` : '0%';

      const heroText = document.getElementById('subject-progress-text');
      if (heroText) heroText.textContent = allDone === 0
        ? `0 of ${total} studied`
        : allDone === total
          ? `All ${total} studied`
          : `${allDone} of ${total} studied`;
    }

    function applyFilters() {
      const term = q ? q.value.trim().toLowerCase() : '';
      const marks = fm ? fm.value : '';
      const diff = fd ? fd.value : '';
      const status = fs ? fs.value : '';
      let visible = 0;

      cards.forEach((card) => {
        const ok = (!term || searchText.get(card).includes(term))
          && (!marks || card.dataset.m === marks)
          && (!diff || card.dataset.d === diff)
          && (!status || (status === 'done') === Boolean(doneMap[card.dataset.id]));
        card.hidden = !ok;
        if (ok) visible += 1;
      });

      units.forEach((sec) => {
        sec.hidden = !sec.querySelector('.card:not([hidden])');
      });

      if (shown) shown.textContent = `Showing ${visible} of ${total}`;
      if (empty) empty.hidden = visible !== 0;
    }

    // Restore ticks and wire the checkboxes.
    cards.forEach((card) => {
      const box = card.querySelector('.done input');
      if (!box) return;
      const id = card.dataset.id;

      const syncCard = () => {
        box.checked = Boolean(doneMap[id]);
        card.classList.toggle('is-done', box.checked);
      };
      syncCard();

      box.addEventListener('change', () => {
        if (box.checked) doneMap[id] = 1;
        else delete doneMap[id];
        commit();
        syncCard();
        updateProgressUI();
        if (fs && fs.value) applyFilters();
      });
    });

    [q, fm, fd, fs].forEach((el) => {
      if (!el) return;
      el.addEventListener('input', applyFilters);
      el.addEventListener('change', applyFilters);
    });

    if (clearBtn) {
      clearBtn.addEventListener('click', () => {
        if (q) q.value = '';
        if (fm) fm.value = '';
        if (fd) fd.value = '';
        if (fs) fs.value = '';
        applyFilters();
        if (q) q.focus();
      });
    }

    if (openAllBtn) {
      let open = false;
      openAllBtn.setAttribute('aria-pressed', 'false');
      openAllBtn.addEventListener('click', () => {
        open = !open;
        cards.forEach((card) => {
          const det = card.querySelector('details');
          if (det) det.open = open;
        });
        openAllBtn.textContent = open ? 'Close all answers' : 'Open all answers';
        openAllBtn.classList.toggle('on', open);
        openAllBtn.setAttribute('aria-pressed', String(open));
      });
    }

    updateProgressUI();
    applyFilters();
  }

  /* ------------------------------------------------------- back to units */

  // The header is sticky and its height changes as the filters wrap, so a
  // fixed scroll offset cannot keep the units panel clear of it. Handle the
  // in-page jumps ourselves; plain anchors still work without JavaScript.
  function initBackLinks() {
    const header = document.querySelector('.sticky');
    document.querySelectorAll('a.u-back[href^="#"]').forEach((link) => {
      link.addEventListener('click', (event) => {
        const id = link.getAttribute('href').slice(1);
        const target = document.getElementById(id);
        if (!target) return;
        event.preventDefault();
        let offset = 18;
        if (header && getComputedStyle(header).position !== 'static') {
          offset = header.getBoundingClientRect().bottom + 14;
        }
        const top = target.getBoundingClientRect().top + window.scrollY - offset;
        window.scrollTo({ top: Math.max(0, top), behavior: 'smooth' });
        if (location.hash !== `#${id}`) history.pushState(null, '', `#${id}`);
      });
    });
  }

  /* ------------------------------------------------------------------ go */

  initTheme();
  labelTables();
  addCopyButtons();
  initBackLinks();

  if (document.body.dataset.page === 'subject') initSubject();
  else initHome();
})();
