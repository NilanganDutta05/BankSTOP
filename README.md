# BankSTOP

Exam-prep question banks as a static website: unit-wise questions, full model answers, marks and difficulty labels, search and filters, and "Studied" progress saved in the browser.

Live site (after enabling GitHub Pages, see below): `https://nilangandutta05.github.io/BankSTOP/`

## What's inside

```
content/                  One JSON file per subject (the only thing you edit)
  cloud-computing.json    118 questions · 5 units · 584 marks
assets/
  style.css               Shared styles (light + dark, mobile-first)
  app.js                  Theme, progress, search/filters, answer helpers
  favicon.svg
scripts/
  import-sample.mjs       Converts a single-subject HTML question bank into content/<slug>.json
build.mjs                 Generates index.html and subjects/<slug>/index.html
index.html                Generated home page (all subjects)
subjects/<slug>/index.html Generated subject pages
```

No frameworks, no dependencies, no backend. `node build.mjs` uses only Node built-ins.

## Build and preview

```powershell
node build.mjs                # or: npm run build
python -m http.server 8765    # then open http://127.0.0.1:8765/
```

Opening `index.html` directly from disk also works for browsing, but a local server is closer to the deployed site.

## Adding a subject

Create `content/<slug>.json` (`slug` = lowercase letters, digits and hyphens, e.g. `operating-systems.json`) with this shape:

```json
{
  "slug": "operating-systems",
  "title": "Operating Systems",
  "code": "Paper 7541",
  "audience": "B.Tech CSE",
  "term": "2026-27 odd semester",
  "tagline": "One-line description shown under the title on the home page.",
  "notes": ["Optional footnote shown in the page footer."],
  "units": [
    {
      "id": 1,
      "title": "Processes and threads",
      "color": "#1689f5",
      "questions": [
        {
          "id": "q1",
          "marks": 15,
          "difficulty": "Hard",
          "type": "Long answer",
          "question": "<p>Question HTML goes here.</p>",
          "answer": "<p>Model answer HTML goes here. Tables, lists and <pre class=\"code\"><code>…</code></pre> blocks are styled automatically.</p>"
        }
      ]
    }
  ]
}
```

Rules the build relies on:

- `difficulty` is `Easy`, `Moderate` or `Hard`.
- `marks` is a number (`1`, `5`, `15` get the coloured pills; other values still work).
- `question` and `answer` are raw HTML. Keep the helper markup the sample uses: `<table>`, `<div class="scroll">…</div>`, `<pre class="code"><code>…</code></pre>`, `<strong>`, `<em>`, lists. Everything else gets styled by `assets/style.css`.
- Question ids must be unique within a subject; they are the keys used for saved progress, so don't rename them after students start ticking boxes.
- Unit `color` is optional; a palette is used if omitted. The first unit's colour (or top-level `"color"`) becomes the subject's accent.
- Numbers (question count, marks, difficulty mix, study progress) are computed at build time or in the browser — never write them by hand.

Then run `node build.mjs` and commit the regenerated pages.

### Importing an existing sample-format HTML file

If you have another self-contained question bank page like the Cloud Computing one (with `<section class="unit">` and `<article class="card">` blocks):

```powershell
node scripts/import-sample.mjs path\to\file.html operating-systems
node build.mjs
```

It extracts the hero metadata, footer notes, units and all questions into `content/operating-systems.json`. Review the output for anything stylised differently.

## Features

- **Home page** — all subjects with question counts, marks, easy/moderate/hard mix and per-subject progress.
- **Subject page** — unit overview cards, jump chips, live search across questions and answers, filters for marks / difficulty / studied, "Open all answers", and an empty state with a clear-filters button.
- **Progress** — each question has a "Studied" tick. Ticks, theme and filter state keys live in `localStorage` under `bankstop.progress.v1` and `bankstop.theme`; nothing is uploaded and there are no accounts.
- **Answers** — collapsible `<details>` panels with styled tables (stacked into labelled rows on phones), code/diagram blocks with a Copy button, nested lists and highlighted key terms.
- **Theme** — follows the system by default; the top-right button toggles light/dark and remembers the choice.
- **Accessibility** — skip link, labelled controls, visible focus rings, `aria-live` result count, reduced-motion support.

## Deploying on GitHub Pages

The generated site is plain static files, so GitHub Pages can serve it directly:

1. Push this repository to `https://github.com/NilanganDutta05/BankSTOP`.
2. On GitHub open **Settings → Pages**.
3. Under **Build and deployment** choose **Deploy from a branch**, branch **main**, folder **/ (root)**, then **Save**.
4. The site appears at `https://nilangandutta05.github.io/BankSTOP/` after a minute or two.

`.nojekyll` is included so Pages serves files as-is without running Jekyll. Keep the repo public (or have GitHub Pages available on your plan) for the site to be publicly readable.

After changing content: run `node build.mjs`, then commit both the JSON and the regenerated `index.html` / `subjects/` files and push.
