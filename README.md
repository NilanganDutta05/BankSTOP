# BankSTOP

Exam-prep question banks as a static website: unit-wise questions, full model answers, marks and difficulty labels, search and filters, and "Studied" progress saved in the browser.

Live site: `https://nilangandutta05.github.io/BankSTOP/`

## What's inside

```
content/                  One JSON file per subject (the only thing you edit)
  cloud-computing.json    118 questions · 5 units · 584 marks
  multimedia-systems.json 97 questions · 5 units · 527 marks (OEC-CS701B)
  cyber-security.json     296 questions · 5 chapters · 1975 marks (PEC-CS702E)
  project-management-entrepreneurship.json  110 questions · 12 units · 576 marks (HSMC 701)
assets/
  style.css               Shared styles (light + dark, mobile-first)
  app.js                  Theme, progress, search/filters, answer helpers
  favicon.svg
  diagrams/               Block diagrams cropped from the Multimedia PDF
scripts/
  import-sample.mjs       Converts a single-subject HTML question bank into content/<slug>.json
  import-pdf-bank.py      Converts the Multimedia / Cyber Security question-bank PDFs (authoring only)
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
- `marks` is a number (`1`, `2`, `5`, `10`, `15` get the coloured pills; other values still work).
- `question` and `answer` are raw HTML. Keep the helper markup the sample uses: `<table>`, `<div class="scroll">…</div>`, `<pre class="code"><code>…</code></pre>`, `<strong>`, `<em>`, lists. Everything else gets styled by `assets/style.css`.
- Optional helper markup used by the imported banks: `<p class="ans-h">` for a sub-heading inside an answer, `<figure class="fig"><img …><figcaption>…</figcaption></figure>` for a diagram, and `<p class="alias"><em>Also asked as: …</em></p>` for alternative wording of a question.
- Image and sub-page links inside JSON are relative to `subjects/<slug>/index.html`, so a diagram in `assets/diagrams/` is referenced as `../../assets/diagrams/name.png`.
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

### Importing the question-bank PDFs

`scripts/import-pdf-bank.py` is an offline authoring helper (the site itself has no dependencies). It reads `Multimedia_Answer_Bank.pdf` directly (text spans, ruled tables and vector diagrams) and converts it, together with `CYBER_SECURITY_Question_Bank.pdf`, into their JSON files, converts the HSMC 701 Project Management and Entrepreneurship PDF into its JSON file, and crops the Multimedia vector diagrams into `assets/diagrams/`.

```powershell
pip install pymupdf pymupdf4llm
python scripts/import-pdf-bank.py `
  --multimedia "C:\path\to\Multimedia_Answer_Bank.pdf" `
  --cyber "C:\path\to\CYBER_SECURITY_Question_Bank.pdf" `
  --project-management "C:\path\to\Project Management and Entrepreneurship (HSMC 701).pdf" `
  --cache-dir "$env:TEMP\bankstop-pdf-cache"
node build.mjs
```

Use `--only multimedia`, `--only cyber` or `--only project-management` to import a single bank.

- **Multimedia Systems (OEC-CS701B)** — 97 questions across 5 units. Marks follow the answer type: VSAQ 1, SAQ 5, LAQ 15; difficulty  Easy / Moderate / Hard.
- **Cyber Security (PEC-CS702E)** — 296 questions across 5 chapters; the PDF restarts numbering at Q1 in every chapter, so ids are `ch<chapter>-q<n>`. Marks follow the answer type: short 2, medium 5, long 10; difficulty Easy / Moderate / Hard.
- **Project Management and Entrepreneurship (HSMC 701)** — 110 questions across 12 taught modules, numbered Q1.. within each module. Marks follow the answer type: short answer 2, medium answer 5, long answer 15. Module 13 (MS-Project case studies) has no questions in the source PDF and is omitted.
- `sem720.pdf` is the Semester VII syllabus collection only; it supplied course codes and titles, not questions.
- The script is idempotent: re-running it on the same PDFs rewrites the same JSON and PNG files. Edit the JSON by hand afterwards if you want to tweak wording, marks or colours.

## Features

- **Home page** — all subjects with question counts, marks, easy/moderate/hard mix and per-subject progress.
- **Subject page** — unit overview cards, jump chips, live search across questions and answers, filters for marks / difficulty / studied, "Open all answers", and an empty state with a clear-filters button.
- **Progress** — each question has a "Studied" tick. Ticks, theme and filter state keys live in `localStorage` under `bankstop.progress.v1` and `bankstop.theme`; nothing is uploaded and there are no accounts.
- **Answers** — collapsible `<details>` panels with styled tables (stacked into labelled rows on phones), code/diagram blocks with a Copy button, nested lists and highlighted key terms.
- **Theme** — follows the system by default; the top-right button toggles light/dark and remembers the choice.
- **Accessibility** — skip link, labelled controls, visible focus rings, `aria-live` result count, reduced-motion support.

## Deploying on GitHub Pages

The generated site is plain static files, served by GitHub Pages at `https://nilangandutta05.github.io/BankSTOP/`.

Deployment uses the workflow in `.github/workflows/static.yml`:

1. On GitHub open **Settings → Pages** and set **Source** to **GitHub Actions**.
2. In **Actions**, make sure **Deploy static content to Pages** is enabled.
3. Push to `main` (or run the workflow manually). It uploads the repository root as a Pages artifact and deploys it; the site updates after a minute or two.

`.nojekyll` is included so Pages serves files as-is without running Jekyll. Keep the repo public (or have GitHub Pages available on your plan) for the site to be publicly readable. Do not switch Pages back to **Deploy from a branch**, or pushes will stop updating the live site.

After changing content: run `node build.mjs`, then commit both the JSON and the regenerated `index.html` / `subjects/` files and push.
