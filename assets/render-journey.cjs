#!/usr/bin/env node
'use strict';

const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const SHA = '9599f12fd42fc0bce1cd50b47a0c022e108d7aa64dd0d1bb0ed44f3282d900b4';
const P = '#F7F4EC';
const P2 = '#F1EBDC';
const INK = '#14181F';
const NAVY = '#1B2A4A';
const MUTED = '#575E6B';
const RULE = '#D9CFB6';
const GOLD = '#B08D2E';
const FF = "'Pretendard Variable',sans-serif";

function die(msg) {
  console.error(msg);
  process.exit(1);
}

function tx(x, y, size, fill, w, s) {
  return `<text x="${x}" y="${y}" fill="${fill}" font-size="${size}" font-weight="${w}" font-family="${FF}" dominant-baseline="middle">${s}</text>`;
}

function node(cy, label) {
  return `<circle cx="48" cy="${cy}" r="12" fill="${P}" stroke="${NAVY}" stroke-width="1"/>${tx(80, cy, 32, INK, 600, label)}`;
}

function strip(y, label) {
  return `<rect x="80" y="${y}" width="520" height="48" fill="${P2}"/>` +
    `<rect x="80" y="${y}" width="4" height="48" fill="${GOLD}"/>` +
    tx(100, y + 24, 24, NAVY, 600, label);
}

function panel(id, h, title, desc, inner) {
  return `<svg id="${id}" xmlns="http://www.w3.org/2000/svg" width="640" height="${h}" viewBox="0 0 640 ${h}" role="img" aria-labelledby="${id}-t ${id}-d">
<title id="${id}-t">${title}</title>
<desc id="${id}-d">${desc}</desc>
<defs>
<pattern id="${id}-dots" width="22" height="22" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" r="0.9" fill="${INK}" fill-opacity="0.10"/></pattern>
<marker id="${id}-arr" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto"><polygon points="0 0,8 3,0 6" fill="${MUTED}"/></marker>
</defs>
<rect width="640" height="${h}" fill="${P}"/>
<rect width="640" height="${h}" fill="url(#${id}-dots)" opacity="0.55"/>
${inner}
</svg>`;
}

const planNodes = [
  [112, '01 PICO 구조화'],
  [184, '02 문헌 조사'],
  [256, '03 근거표'],
  [328, '04 변수 정의'],
  [400, '05 프로토콜'],
  [472, '06 분석계획 SAP'],
  [544, '07 표·그림 틀'],
  [616, '08 합성 데이터 모의 분석'],
];
const plan = panel(
  'plan',
  704,
  '계획 모드 · 01–08',
  '실제 환자 데이터 없이 설계·연습. ' + planNodes.map((n) => n[1]).join(', ') + '.',
  tx(40, 40, 32, NAVY, 600, '계획 모드 · 01–08') +
    `\n<line x1="48" y1="112" x2="48" y2="616" stroke="${MUTED}" stroke-width="1" marker-end="url(#plan-arr)"/>\n` +
    planNodes.map((n) => node(n[0], n[1])).join('\n') +
    '\n' + tx(40, 672, 24, MUTED, 400, '실제 환자 데이터 없이 설계·연습')
);

const real = panel(
  'real',
  576,
  '실데이터 모드 · 09–13',
  '시작 전: 타당성·프로토콜 승인. 09 데이터 준비·QC. QC 승인 후 실제 분석. 10 실제 분석, 11 원고 작성, 12 제출 패키지, 13 리뷰 대응. 환자 데이터는 로컬에서만 처리.',
  tx(40, 40, 32, NAVY, 600, '실데이터 모드 · 09–13') +
    '\n' + strip(72, '시작 전: 타당성·프로토콜 승인') +
    `\n<line x1="48" y1="152" x2="48" y2="480" stroke="${MUTED}" stroke-width="1" marker-end="url(#real-arr)"/>\n` +
    node(152, '09 데이터 준비·QC') + '\n' +
    strip(184, 'QC 승인 후 실제 분석') + '\n' +
    node(264, '10 실제 분석') + '\n' +
    node(336, '11 원고 작성') + '\n' +
    node(408, '12 제출 패키지') + '\n' +
    node(480, '13 리뷰 대응') + '\n' +
    tx(40, 544, 24, MUTED, 400, '환자 데이터는 로컬에서만 처리')
);

const outDir = path.resolve(process.env.JOURNEY_OUT || __dirname);
const fontPath = process.env.JOURNEY_FONT ||
  path.join(__dirname, '..', '..', 'web', 'assets', 'fonts', 'pretendard', 'PretendardVariable.woff2');
const licPath = process.env.JOURNEY_LICENSE || path.join(path.dirname(fontPath), 'LICENSE');
const pwMod = process.env.PLAYWRIGHT_MODULE;
if (!pwMod) die('Missing PLAYWRIGHT_MODULE (absolute Playwright module path)');
if (!fs.existsSync(fontPath)) die('Missing font file: ' + fontPath);
if (!fs.existsSync(licPath)) die('Missing license file: ' + licPath);

let chromium;
try {
  ({ chromium } = require(pwMod));
} catch (err) {
  die('Cannot load Playwright module: ' + pwMod);
}

const fontBuf = fs.readFileSync(fontPath);
const hash = crypto.createHash('sha256').update(fontBuf).digest('hex');
if (hash !== SHA) die('Font SHA256 mismatch; expected Pretendard Variable unchanged binary');
const license = fs.readFileSync(licPath, 'utf8').replace(/--+/g, '—').replace(/[\t ]+$/gm, '');
const html = `<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light">
<title>후향 연구 13단계</title>
<!--
Pretendard Variable, unchanged binary. Reserved Font Name: Pretendard.
OFL 1.1 permits bundled embedding; font is not sold by itself.
${license.trim()}
-->
<style>
@font-face{font-family:"Pretendard Variable";src:url(data:font/woff2;base64,${fontBuf.toString('base64')}) format("woff2");font-weight:45 930;font-style:normal;font-display:block}
:root{--paper:${P};--paper2:${P2};--ink:${INK};--navy:${NAVY};--muted:${MUTED};--rule:${RULE};--accent:${GOLD}}
*{box-sizing:border-box;margin:0;padding:0}
html,body{background:var(--paper);color:var(--ink);font-family:"Pretendard Variable",sans-serif}
body{max-width:640px;margin:0 auto}
svg{width:100%;height:auto;display:block}
svg+svg{margin-top:16px}
</style>
</head>
<body>
${plan}
${real}
</body>
</html>
`;

fs.mkdirSync(outDir, { recursive: true });
const htmlPath = path.join(outDir, 'journey.html');
fs.writeFileSync(htmlPath, html, 'utf8');

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 640, height: 1600 }, deviceScaleFactor: 2 });
    await page.goto('file://' + htmlPath, { waitUntil: 'load' });
    const ok = await page.evaluate(async () => {
      await document.fonts.ready;
      return document.fonts.check('32px "Pretendard Variable"');
    });
    if (!ok) throw new Error('Pretendard Variable failed document.fonts.check');
    await page.locator('#plan').screenshot({ path: path.join(outDir, 'journey-plan.png') });
    await page.locator('#real').screenshot({ path: path.join(outDir, 'journey-real.png') });
  } finally {
    await browser.close();
  }
})().catch((err) => die(err && err.message ? err.message : String(err)));
