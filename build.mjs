// BankSTOP static site generator.
// Reads content/*.json and writes index.html plus subjects/<slug>/index.html.
// Zero dependencies — run with: node build.mjs

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.dirname(fileURLToPath(import.meta.url));
const CONTENT_DIR = path.join(ROOT, 'content');
const SUBJECTS_DIR = path.join(ROOT, 'subjects');

const PALETTE = ['#1689f5', '#00a99d', '#f0553a', '#c98300', '#7c4dff', '#d6336c', '#2f9e44', '#0b7285', '#7048e8', '#e8590c'];
const DIFFICULTIES = ['Easy', 'Moderate', 'Hard'];
const DIFF_CLASS = { Easy: 'd-e', Moderate: 'd-m', Hard: 'd-h' };

/* ------------------------------------------------------------ utilities */

const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (ch) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[ch]));

const joinMeta = (...parts) => parts.filter(Boolean).join(' · ');
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/* --------------------------------------------------------------- assets */

const FONTS = `  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Outfit:wght@500;600;700;800&family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet">`;

const CLOUD_ICON = `<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M6.6 19.5h10.9a4.6 4.6 0 0 0 .65-9.15A6.6 6.6 0 0 0 5.42 9.3 5.1 5.1 0 0 0 6.6 19.5Z"/></svg>`;
const SUN_ICON = `<svg class="icon-sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41"/></svg>`;
const MOON_ICON = `<svg class="icon-moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z"/></svg>`;
const ARROW_ICON = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>`;

const THEME_BUTTON = `<button class="theme-btn" type="button" data-theme-toggle aria-label="Toggle colour theme">${SUN_ICON}${MOON_ICON}</button>`;

const HERO_ART = `<svg viewBox="0 0 520 380" role="img" aria-label="A cloud holding the SaaS, PaaS and IaaS layers, connected to a laptop, a phone and a server">
  <g fill="#fff"><circle cx="175" cy="118" r="70"/><circle cx="262" cy="88" r="84"/><circle cx="350" cy="118" r="70"/><circle cx="118" cy="160" r="52"/><circle cx="404" cy="160" r="52"/><rect x="118" y="140" width="286" height="72" rx="10"/></g>
  <g font-family="Outfit, sans-serif" font-size="17" font-weight="700" fill="#fff" text-anchor="middle">
    <rect x="166" y="96" width="192" height="30" rx="8" fill="#ff6b4a"/><text x="262" y="117">SaaS · apps</text>
    <rect x="166" y="132" width="192" height="30" rx="8" fill="#00a99d"/><text x="262" y="153">PaaS · platform</text>
    <rect x="166" y="168" width="192" height="30" rx="8" fill="#0c63b8"/><text x="262" y="189">IaaS · servers</text>
  </g>
  <g stroke="#fff" stroke-width="3" stroke-dasharray="6 7" fill="none"><path d="M170 212L96 266M262 212V258M354 212L424 254"/></g>
  <g fill="none" stroke="#fff" stroke-width="4" stroke-linejoin="round"><rect x="52" y="270" width="88" height="56" rx="5"/><path d="M38 336h116l-10-10H48z"/><rect x="245" y="262" width="34" height="66" rx="7"/><rect x="396" y="256" width="60" height="80" rx="6"/></g>
  <g fill="#fff"><circle cx="262" cy="320" r="3"/><rect x="406" y="268" width="40" height="8" rx="2"/><rect x="406" y="288" width="40" height="8" rx="2"/><rect x="406" y="308" width="40" height="8" rx="2"/></g>
  <g font-family="Outfit, sans-serif" font-size="15" fill="#fff" text-anchor="middle"><text x="96" y="360">laptop</text><text x="262" y="352">phone</text><text x="426" y="360">server</text></g>
</svg>`;

/* --------------------------------------------------------------- helpers */

function head({ title, description, prefix, themeColor }) {
  return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>${esc(title)}</title>
  <meta name="description" content="${esc(description)}">
  <meta name="theme-color" content="${esc(themeColor)}">
  <link rel="icon" type="image/svg+xml" href="${prefix}assets/favicon.svg">
${FONTS}
  <script>try{var t=localStorage.getItem('bankstop.theme');if(t==='light'||t==='dark')document.documentElement.dataset.theme=t}catch(e){}</script>
  <link rel="stylesheet" href="${prefix}assets/style.css">
</head>`;
}

function mixBar(questions) {
  const counts = { Easy: 0, Moderate: 0, Hard: 0 };
  questions.forEach((q) => { if (counts[q.difficulty] != null) counts[q.difficulty] += 1; });
  const n = questions.length || 1;
  const seg = (cls, key) => (counts[key]
    ? `<i class="${cls}" style="width:${((counts[key] / n) * 100).toFixed(1)}%" title="${key}: ${counts[key]}"></i>`
    : '');
  return {
    counts,
    html: `<span class="mix" aria-hidden="true">${seg('seg-e', 'Easy')}${seg('seg-m', 'Moderate')}${seg('seg-h', 'Hard')}</span>`,
  };
}

function legendHtml(counts) {
  return `<div class="legend"><span><i class="lg-e"></i>Easy ${counts.Easy}</span><span><i class="lg-m"></i>Moderate ${counts.Moderate}</span><span><i class="lg-h"></i>Hard ${counts.Hard}</span></div>`;
}

function marksClass(marks) {
  return [1, 2, 5, 10, 15].includes(Number(marks)) ? `m${marks}` : 'm-other';
}

/* -------------------------------------------------------------- content */

function loadSubjects() {
  if (!fs.existsSync(CONTENT_DIR)) return [];
  const files = fs.readdirSync(CONTENT_DIR).filter((f) => f.endsWith('.json')).sort();

  return files.map((file) => {
    const data = JSON.parse(fs.readFileSync(path.join(CONTENT_DIR, file), 'utf8'));
    const slug = String(data.slug || path.basename(file, '.json')).trim();

    if (!/^[a-z0-9-]+$/.test(slug)) throw new Error(`${file}: slug must use lowercase letters, digits and hyphens`);
    if (!data.title) throw new Error(`${file}: missing "title"`);
    if (!Array.isArray(data.units) || !data.units.length) throw new Error(`${file}: missing "units"`);

    const usedIds = new Set();
    let number = 0;

    const units = data.units.map((unit, ui) => {
      const id = Number.isFinite(Number(unit.id)) ? Number(unit.id) : ui + 1;
      const color = unit.color || PALETTE[ui % PALETTE.length];
      const title = unit.title || `Unit ${id}`;

      const questions = (unit.questions || []).map((q, qi) => {
        number += 1;
        let qid = String(q.id || `q${number}`).trim();
        if (usedIds.has(qid)) qid = `${qid}-${number}`;
        usedIds.add(qid);

        const marks = Number(q.marks) || 1;
        const difficulty = DIFFICULTIES.includes(q.difficulty) ? q.difficulty : 'Moderate';
        return {
          id: qid,
          number,
          marks,
          difficulty,
          type: q.type || '',
          question: q.question || '',
          answer: q.answer || '',
          unitId: String(id),
        };
      });

      return {
        id,
        title,
        color,
        questions,
        marks: questions.reduce((sum, q) => sum + q.marks, 0),
      };
    });

    const allQuestions = units.flatMap((u) => u.questions);

    return {
      slug,
      title: data.title,
      code: data.code || '',
      audience: data.audience || '',
      term: data.term || '',
      tagline: data.tagline || '',
      notes: Array.isArray(data.notes) ? data.notes : [],
      units,
      allQuestions,
      totalQuestions: allQuestions.length,
      totalMarks: allQuestions.reduce((sum, q) => sum + q.marks, 0),
      accent: data.color || units[0].color,
    };
  });
}

/* ------------------------------------------------------------- home page */

function renderHome(subjects) {
  const totalQuestions = subjects.reduce((sum, s) => sum + s.totalQuestions, 0);
  const totalMarks = subjects.reduce((sum, s) => sum + s.totalMarks, 0);

  const cards = subjects.map((s) => {
    const mix = mixBar(s.allQuestions);
    const meta = joinMeta(s.audience, s.term);
    return `<a class="subject-card" href="subjects/${s.slug}/index.html" style="--u:${s.accent}" data-subject-card data-subject="${esc(s.slug)}" data-total="${s.totalQuestions}">
        <div class="sc-top">${s.code ? `<span class="sc-code">${esc(s.code)}</span>` : ''}${meta ? `<span>${esc(meta)}</span>` : ''}</div>
        <h3>${esc(s.title)}</h3>
        <p class="sc-desc">${esc(s.tagline)}</p>
        <div class="sc-facts"><span><b>${s.totalQuestions}</b>questions</span><span><b>${s.units.length}</b>${s.units.length === 1 ? 'unit' : 'units'}</span><span><b>${s.totalMarks}</b>marks</span></div>
        ${mix.html}
        ${legendHtml(mix.counts)}
        <div class="sc-progress"><span class="bar"><i data-progress-bar></i></span><span class="pt" data-progress-text>Not started yet</span></div>
        <span class="sc-cta">Open question bank ${ARROW_ICON}</span>
      </a>`;
  }).join('\n      ');

  const body = `${head({
    title: 'BankSTOP · Exam question banks with model answers',
    description: 'Unit-wise exam question banks with full model answers, marks and difficulty labels. Search, filter, reveal the answer and tick it off — progress stays in your browser.',
    prefix: '',
    themeColor: '#1689f5',
  })}
<body data-page="home">
  <a class="skip-link" href="#main">Skip to content</a>

  <header class="topbar">
    <div class="wrap topbar-in">
      <a class="brand" href="index.html" aria-label="BankSTOP home">${CLOUD_ICON}<span>BankSTOP</span></a>
      <span class="topbar-note">Question banks for exam prep</span>
      ${THEME_BUTTON}
    </div>
  </header>

  <section class="home-hero">
    <div class="wrap hero-grid">
      <div>
        <span class="hero-tag">Exam prep · Question banks</span>
        <h1>Every subject.<br>One calm place to revise.</h1>
        <p class="lead">Unit-wise question banks with full model answers, marks and difficulty labels. Search, filter, reveal, tick it off — your progress stays in your browser.</p>
        <div class="stats">
          <div class="stat"><b>${subjects.length}</b><span>${subjects.length === 1 ? 'subject' : 'subjects'}</span></div>
          <div class="stat"><b>${totalQuestions}</b><span>questions</span></div>
          <div class="stat"><b>${totalMarks}</b><span>marks covered</span></div>
          <div class="stat"><b id="home-studied">0</b><span>you've studied</span></div>
        </div>
      </div>
      <div class="hero-art">${HERO_ART}</div>
    </div>
  </section>

  <main id="main" class="wrap">
    <section class="section" id="subjects" aria-labelledby="subjects-title">
      <div class="section-head">
        <h2 id="subjects-title">Pick a subject</h2>
        <p>Open a question bank to search, filter by marks or difficulty, and track what you've studied.</p>
      </div>
      <div class="subjects-grid">
      ${cards || '<p class="empty">No subjects have been added yet.</p>'}
      </div>
    </section>

    <section class="section" aria-labelledby="how-title">
      <div class="section-head">
        <h2 id="how-title">How to use it</h2>
        <p>A simple loop that works for almost every theory paper.</p>
      </div>
      <ol class="steps">
        <li class="step"><span class="num">1</span><div><h3>Pick a subject</h3><p>Every question is organised by unit and labelled with marks, difficulty and answer length.</p></div></li>
        <li class="step"><span class="num">2</span><div><h3>Try before you peek</h3><p>Answer it in your head or on paper first, then open the model answer and compare.</p></div></li>
        <li class="step"><span class="num">3</span><div><h3>Tick it off</h3><p>Mark a question as studied when you can answer it without looking. Progress is saved in this browser.</p></div></li>
      </ol>
    </section>
  </main>

  <footer class="site-footer">
    <div class="wrap">
      <p class="foot-title">Study tip</p>
      <p>Try each question yourself first, then open the answer and compare. Tick “Studied” when you can answer it without looking.</p>
      <p class="foot-small">BankSTOP · Static site, no accounts, nothing uploaded. Your ticks live in this browser only.</p>
    </div>
  </footer>

  <script src="assets/app.js" defer></script>
</body>
</html>
`;
  return body;
}

/* ---------------------------------------------------------- subject page */

function renderCard(q) {
  const marksLabel = q.marks === 1 ? '1 mark' : `${q.marks} marks`;
  const qid = esc(q.id);
  return `<article class="card" id="${qid}" data-id="${qid}" data-m="${q.marks}" data-d="${esc(q.difficulty)}" data-u="${esc(q.unitId)}">
        <header class="card-head">
          <span class="qn">Q${q.number}</span>
          <span class="pill ${marksClass(q.marks)}">${marksLabel}</span>
          <span class="pill ${DIFF_CLASS[q.difficulty]}">${esc(q.difficulty)}</span>
          ${q.type ? `<span class="tn">${esc(q.type)}</span>` : ''}
          <label class="done"><input type="checkbox" data-qid="${qid}"><span>Studied</span></label>
        </header>
        <div class="qt">${q.question}</div>
        <details>
          <summary><span class="show">Show answer</span><span class="hide">Hide answer</span></summary>
          <div class="ans">${q.answer}</div>
        </details>
      </article>`;
}

function renderUnitCard(unit) {
  const mix = mixBar(unit.questions);
  return `<a class="ucard" href="#unit-${unit.id}" style="--u:${unit.color}" data-unit-card="${unit.id}">
          <span class="un">Unit ${unit.id}</span>
          <b>${esc(unit.title)}</b>
          <span class="um">${plural(unit.questions.length, 'question')} · ${unit.marks} marks</span>
          ${mix.html}
          <span class="prog"><i data-unit-bar="${unit.id}"></i></span>
          <span class="pt" data-unit-text="${unit.id}">0 of ${unit.questions.length} studied</span>
        </a>`;
}

function renderUnitSection(unit) {
  return `<section class="unit" id="unit-${unit.id}" data-unit="${unit.id}" style="--u:${unit.color}">
      <div class="uhead">
        <a href="#units-title" class="u-back" aria-label="Back to units at a glance">↟ Units</a>
        <span class="ubadge">Unit ${unit.id}</span>
        <h2>${esc(unit.title)}</h2>
        <span class="ucount">${plural(unit.questions.length, 'question')} · ${unit.marks} marks</span>
      </div>
      ${unit.questions.map(renderCard).join('\n      ')}
    </section>`;
}

function renderSubject(subject) {
  const { slug, title, units } = subject;
  const prefix = '../../';
  const meta = joinMeta(subject.audience, subject.term);

  const chips = units.map((u) => `<a href="#unit-${u.id}" style="--u:${u.color}">Unit ${u.id}</a>`).join('');

  const distinctMarks = [...new Set(subject.allQuestions.map((q) => q.marks))].sort((a, b) => b - a);
  const marksOptions = distinctMarks
    .map((m) => `<option value="${m}">${m === 1 ? '1 mark' : `${m} marks`}</option>`)
    .join('');

  const presentDiffs = DIFFICULTIES.filter((d) => subject.allQuestions.some((q) => q.difficulty === d));
  const diffOptions = presentDiffs.map((d) => `<option>${d}</option>`).join('');

  const unitCards = units.map(renderUnitCard).join('\n        ');
  const unitSections = units.map(renderUnitSection).join('\n    ');

  const notes = subject.notes.filter(Boolean).map((n) => `<p class="foot-small">${n}</p>`).join('\n      ');

  const body = `${head({
    title: `${title} · Question bank · BankSTOP`,
    description: subject.tagline || `${subject.totalQuestions} exam questions for ${title}, with model answers.`,
    prefix,
    themeColor: subject.accent,
  })}
<body data-page="subject" data-subject="${esc(slug)}">
  <a class="skip-link" href="#main">Skip to content</a>

  <header class="sticky">
    <div class="topbar">
      <div class="wrap topbar-in">
        <a class="brand" href="../../index.html" aria-label="BankSTOP home">${CLOUD_ICON}<span>BankSTOP</span></a>
        <nav class="crumbs" aria-label="Breadcrumb"><span class="sep">/</span><span class="current">${esc(title)}</span></nav>
        ${THEME_BUTTON}
      </div>
    </div>
    <div class="filterbar">
      <div class="wrap filterbar-in">
        <div class="chips" aria-label="Jump to unit">${chips}</div>
        <input type="search" id="q" placeholder="Search questions…" title="Search questions and answers" aria-label="Search questions and answers" autocomplete="off">
        <select id="fm" aria-label="Filter by marks"><option value="">All marks</option>${marksOptions}</select>
        <select id="fd" aria-label="Filter by difficulty"><option value="">All levels</option>${diffOptions}</select>
        <select id="fs" aria-label="Filter by studied status"><option value="">All questions</option><option value="todo">Not studied yet</option><option value="done">Studied</option></select>
        <button type="button" id="openall" aria-pressed="false">Open all answers</button>
        <span class="shown" id="shown" role="status" aria-live="polite">Showing ${subject.totalQuestions} of ${subject.totalQuestions}</span>
      </div>
    </div>
  </header>

  <section class="subject-hero" style="--subj:${subject.accent}">
    <div class="wrap">
      ${joinMeta(subject.code, meta) ? `<span class="hero-tag">${esc(joinMeta(subject.code, meta))}</span>` : ''}
      <h1>${esc(title)} <span class="hero-sub">question bank</span></h1>
      ${subject.tagline ? `<p class="lead">${esc(subject.tagline)}</p>` : ''}
      <div class="stats">
        <div class="stat"><b>${subject.totalQuestions}</b><span>questions</span></div>
        <div class="stat"><b>${subject.totalMarks}</b><span>marks covered</span></div>
        <div class="stat"><b>${units.length}</b><span>${units.length === 1 ? 'unit' : 'units'}</span></div>
        <div class="stat"><b id="subject-studied">0</b><span>you've studied</span></div>
      </div>
      <div class="hero-progress" aria-hidden="true"><span class="bar"><i id="subject-bar"></i></span><span id="subject-progress-text">0 of ${subject.totalQuestions} studied</span></div>
    </div>
  </section>

  <main id="main" class="wrap">
    <section class="units-block" aria-labelledby="units-title">
      <div class="section-head">
        <h2 id="units-title">Units at a glance</h2>
        <p>Each card shows the question mix and how much of the unit you've ticked off.</p>
      </div>
      <div class="ugrid">
        ${unitCards}
      </div>
      <div class="legend"><span><i class="lg-e"></i>Easy</span><span><i class="lg-m"></i>Moderate</span><span><i class="lg-h"></i>Hard</span></div>
    </section>

    <div id="list">
    ${unitSections}
    </div>

    <div class="empty" id="empty" hidden>
      <strong>No questions match these filters.</strong>
      <span>Try a different search or clear the filters to see every question again.</span><br>
      <button type="button" class="btn" id="clear-filters">Clear filters</button>
    </div>
  </main>

  <footer class="site-footer">
    <div class="wrap">
      <p class="foot-title">Study tip</p>
      <p>Try each question yourself first, then open the answer and compare. Tick “Studied” when you can answer it without looking. Your ticks stay in this browser.</p>
      ${notes}
      <p class="foot-small">BankSTOP · ${esc(title)} · ${subject.totalQuestions} questions across ${plural(units.length, 'unit')}.</p>
    </div>
  </footer>

  <script src="../../assets/app.js" defer></script>
</body>
</html>
`;
  return body;
}

/* ---------------------------------------------------------------- build */

function build() {
  const subjects = loadSubjects();

  fs.rmSync(SUBJECTS_DIR, { recursive: true, force: true });
  fs.mkdirSync(SUBJECTS_DIR, { recursive: true });

  fs.writeFileSync(path.join(ROOT, 'index.html'), renderHome(subjects), 'utf8');
  console.log('Wrote index.html');

  for (const subject of subjects) {
    const dir = path.join(SUBJECTS_DIR, subject.slug);
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, 'index.html'), renderSubject(subject), 'utf8');

    const byDiff = DIFFICULTIES.map((d) => `${d} ${subject.allQuestions.filter((q) => q.difficulty === d).length}`).join(', ');
    console.log(`Wrote subjects/${subject.slug}/index.html — ${plural(subject.totalQuestions, 'question')}, ${subject.totalMarks} marks, ${plural(subject.units.length, 'unit')} (${byDiff})`);
  }

  if (!subjects.length) console.log('No subject JSON files found in content/. The home page will show an empty state.');
}

build();
