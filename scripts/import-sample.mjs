// Imports a single-subject HTML question bank (the self-contained format with
// <article class="card"> items) into content/<slug>.json.
//
// Usage: node scripts/import-sample.mjs <input.html> <slug>

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const [, , inputPath, slug] = process.argv;
if (!inputPath || !slug) {
  console.error('Usage: node scripts/import-sample.mjs <input.html> <slug>');
  process.exit(1);
}

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const html = fs.readFileSync(inputPath, 'utf8');

const decode = (s) =>
  s
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<[^>]+>/g, '')
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&middot;/g, '·')
    .replace(/\s+/g, ' ')
    .trim();

const hero = html.match(/<header class="hero">([\s\S]*?)<\/header>/)?.[1] ?? '';
const tag = decode(hero.match(/<span class="tag">([\s\S]*?)<\/span>/)?.[1] ?? '');
const [code = '', audience = '', term = ''] = tag.split('·').map((s) => s.trim());
const fullTitle = decode(hero.match(/<h1>([\s\S]*?)<\/h1>/)?.[1] ?? slug);
const tagline = decode(hero.match(/<p>([\s\S]*?)<\/p>/)?.[1] ?? '');

const footer = html.match(/<footer>([\s\S]*?)<\/footer>/)?.[1] ?? '';
const footerParas = [...footer.matchAll(/<p[^>]*>([\s\S]*?)<\/p>/g)].map((m) => decode(m[1]));
const notes = footerParas.slice(2).filter(Boolean);

const unitMatches = [...html.matchAll(/<section class="unit" id="unit-(\d+)"[^>]*?style="--u:(#[0-9a-fA-F]{3,8})">([\s\S]*?)<\/section>/g)];

if (!unitMatches.length) {
  console.error('No <section class="unit"> blocks found in the input file.');
  process.exit(1);
}

const units = unitMatches.map(([, id, color, body]) => {
  const title = decode(body.match(/<h2>([\s\S]*?)<\/h2>/)?.[1] ?? `Unit ${id}`);
  const cards = [...body.matchAll(/<article class="card"([^>]*)>([\s\S]*?)<\/article>/g)];

  const questions = cards.map(([, attrs, card]) => {
    const attr = (name) => attrs.match(new RegExp(`${name}="([^"]*)"`))?.[1] ?? '';
    const qid = attr('id');
    const marks = Number(attr('data-m'));
    const difficulty = attr('data-d');
    const type = decode(card.match(/<span class="tn">([\s\S]*?)<\/span>/)?.[1] ?? '');

    const qtStart = card.indexOf('<div class="qt">');
    const detailsStart = card.indexOf('<details>');
    const question = card.slice(qtStart + '<div class="qt">'.length, detailsStart).replace(/<\/div>\s*$/, '').trim();

    const ansStart = card.indexOf('<div class="ans">');
    let answer = card.slice(ansStart + '<div class="ans">'.length);
    answer = answer.replace(/<\/div><\/details>\s*$/, '').replace(/<\/details>\s*$/, '').trim();

    return { id: qid, marks, difficulty, type, question, answer };
  });

  return { id: Number(id), title, color, questions };
});

const totalQuestions = units.reduce((n, u) => n + u.questions.length, 0);
const totalMarks = units.reduce((n, u) => n + u.questions.reduce((m, q) => m + q.marks, 0), 0);

const subject = {
  slug,
  title: fullTitle.replace(/\s+question bank$/i, '').trim(),
  code,
  audience,
  term,
  tagline,
  notes,
  units,
};

const outDir = path.join(root, 'content');
fs.mkdirSync(outDir, { recursive: true });
const outFile = path.join(outDir, `${slug}.json`);
fs.writeFileSync(outFile, JSON.stringify(subject, null, 2) + '\n', 'utf8');

console.log(`Wrote ${path.relative(root, outFile)}`);
console.log(`${units.length} units · ${totalQuestions} questions · ${totalMarks} marks`);
units.forEach((u) => console.log(`  Unit ${u.id}: ${u.questions.length} questions — ${u.title}`));
