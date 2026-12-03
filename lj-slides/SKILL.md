---
name: lj-slides
description: >-
  Design, build, or audit step-by-step interactive 1280x720 single-file HTML/SVG teaching scenes
  and live courseware decks that bridge the expert blind spot for students. Use when building an
  interactive concept explainer, stepwise mechanism animation, visual calculation walkthrough, or
  HTML lecture deck. Not for: editable PowerPoint (.pptx via lj-pptx), print journal figures
  (lj-figure), or scrollable websites/portals/posters (lj-web).
---

# `lj-slides` — Interactive HTML Courseware & Scaffolded Concept Scenes (`v4.5`)

Follow [../_shared/honesty-constitution.md](../_shared/honesty-constitution.md) and [../_shared/note-output.md](../_shared/note-output.md) on every run: never fabricate scientific measurements, citations, or empirical accuracy metrics; label simplified pedagogical numbers `Illustrative`.

> **Cross-Model Portability**: Verified across **Google Antigravity**, **Claude Code**, **OpenAI Codex**, and **OpenCode** — passing automated browser QA (`5 / 5 = 100%`) across frontier and everyday domestic/open models alike (`Step-5`, `DeepSeek V4.1 Flash`, `MiniMax M3.1 Flash`, `Qwen 4`, `GLM-5.3`, `Claude`, `Gemini`, `GPT`). Outputs **one zero-dependency offline HTML5 file** (`1280 × 720` scaled stage).

Experts compress 5–8 mental steps into one jump (*expert blind spot*, Nathan & Petrosino 2003). Raw AI does the same: it dumps finished tables, 5-box flowcharts, and subscript formulas onto Step 0. `lj-slides` enforces **Three Teaching Gates + Automated Browser QA** on an idempotent state machine so each `→` click advances **one learner judgment shift**.

<execution_mode>
1. **Missing Inputs**: If the user has NOT supplied (a) the concept + **real numbers/units** (or permission for an `Illustrative` toy cohort) or (b) **where students stall**, ask 2–3 brief questions first.
2. **Interactive Planning** (user asks to plan first): Present a 6–8 row **Beat Contract Table** and pause for approval.
3. **Direct Build** (user supplies concept + data and asks for HTML):
   - **Never stop after a chat table!** Put a 1-line `<!-- BEAT CONTRACT: ... -->` comment at line 2 of the `.html` file and write the **complete single-file HTML (`<= 280` lines for a single scene)** in one pass.
   - **Keep DOM lean (`<= 20 KB` per scene)**: Generate dot cohorts (`N = 1,000`) or grid cells via a 4-line JS `for` loop — **NEVER** hardcode hundreds of static `<circle>` or `<div>` tags.
   - **Multi-Module Decks**: Inline sub-modules via `iframe.srcdoc` + deduplicated `window.__B64_POOL__` so delivery remains a **single offline `.html` file**.
   - **Local Verification**: Run `python scripts/verify_scene.py <file.html>` when Playwright is installed; otherwise execute `window.SCENE.selfAudit()`.
</execution_mode>

---

## Gate 1 · Whole-System Map (`Zoom In → Mechanism → Zoom Out`)
- **Anchor on One Illustrated Panorama**: Never teach isolated slides or text-box flowcharts. Place the complete physical/logical system on **one recurring illustrated map**, draw a dashed focus frame around one link, zoom smoothly in for the mechanism, and zoom back out so learners always see how today's detail fits the whole system.
- **Animate ONLY Real Change**: Reserve motion for physical propagation, spatial tallying, or a 90° denominator pivot. Where nothing changes, clean static juxtaposition wins (Ploetzner et al. 2021).

## Gate 2 · Process Before Formula (`Build in Human Thought Order; Name It Last`)
- **Thin Generative Steps (`6–8` beats)**: `concrete origin → physical/logical boundary → step-by-step tally/calculation → Role 1 → prediction pause → Role 2 → AI-era stakes & unscaffolded transfer`.
- **Respect Physical & Logical Boundaries**: Never morph distinct objects into each other — light physically **stops** at silicon and becomes an integer; each spatial check point lands `+1` on or off the diagonal to build the table before any division happens.
- **Numbers First, Jargon Last**: Build arithmetic in human thought order (`operands → operator → "=" → result → .term-badge`). **Step 0 MUST NOT show final percentages (`= XX%`) or `.term-badge`.**
- **Word-for-Word Cross-View Headers + Open Reticles**: Match left-panel and right-table headers **word-for-word** (`OUR MAP ↓` ↔ `OUR MAP ↓`, `GROUND TRUTH →` ↔ `GROUND TRUTH →`) via zero-crossing orthogonal `H/V` dashed bridges. Use `SCENE.hollowReticleSVG(x,y)` (`fill="none"`) **ONLY on spatial maps/cohorts — NEVER over numbers inside a matrix cell**.

## Gate 3 · Lock the Invariant (`Pin What Stays True; Vary One Knob Live`)
- **Pin Invariant vs. One Live Knob** (Marton Variation Theory):
  - Badge invariants `LOCKED` (`10,154` locked while stretching screen contrast or sliding Sun angle; `43` locked in a neutral `#EAE1D0` keystone while pivoting 90° between vertical column sum `57` and horizontal row sum `50`).
  - Lock semantic colors across **every** beat:
    - **Role 1 (Maker / Ground Truth column)** → Forest Green (`#2F6A3D`, `#EDF3E8` tint)
    - **Role 2 (User / Claimed Row / Display)** → Warm Rust (`#94501F`, `#F3E2D3` tint)
    - **Stored Invariant** → Cobalt (`#1D5A88`, `#E3EDF5` tint) · **Error / Miss** → Dashed Coral (`#A8241A`, `#F7E6E3` tint)
- **Clicker-Safe Interactive Controls**: Attach `stopPropagation()` on both `pointerdown` and `click` for sliders, pills, and map pins, plus `el.blur()` on `pointerup`/`change` so presentation clickers (`→` / `Space`) never get trapped.
- **Prediction Pause & Unscaffolded Transfer**: Include `>= 1` prediction button (`[data-pred]`) before revealing the twist, and strip colored cues on the final beat for an unassisted transfer check.

## Browser QA Gate · Motion & Zero-Collision Stage (`1280 × 720`)
- **Open Warm Paper (`#FBF7F0`), Zero `#FFFFFF` Cards**: Max `0–2` callout boxes per beat; zero duplicate summary bars.
- **Two-Speed GPU Motion** ([references/motion-and-visual-craft.md](references/motion-and-visual-craft.md)): UI pills `140ms cubic-bezier(0.23,1,0.32,1)` + `:active{transform:scale(0.97)}`; stage beats `540ms cubic-bezier(0.22,0.7,0.2,1)`. Animate `transform`, `opacity`, or `<path class="draw-path" pathLength="1">` ONLY (**never** `transition: all`, `scale(0)`, or `ease-in`). Honor `prefers-reduced-motion: reduce`.
- **Non-Overlapping Coordinate Zones** (**EVERY visible stage font-size — including eyebrows, headers, totals, and badges — MUST be `>= 17.5px`, NEVER `12–16px`!** `<= 28` words/beat; plain-spoken bilingual EN + ZH script in `BEATS[k].en/.zh` via `N` key):
  - **Header (`y: 30..144`)**: `#kick`, `#title`, `#sub` ONLY.
  - **Left Column (`#leftCol`: `x: 64..580, y: 164..584`)**: Normal Flexbox flow (`data-steps="..."`) — **never** stack `position: absolute` cards on top of each other.
  - **Right Column (`#rightCol`: `x: 636..1216, y: 164..584`)**: Persistent system diagram or matrix (`>= 140 × 80 px` cells). **NEVER place SVG `<text>` callouts over `#rightCol` (`x > 620, y: 160..480`)**.
  - **Footer (`y: 600..706`)**: `#take` (`y: 602..656`) and `#hud` (`y: 678..706`).

<canonical_starter>
Start from `assets/scene-starter.html` if present in `./assets/`, or this exact shell (derive ALL DOM/SVG state idempotently inside `renderScene(step, state)` so `←` back to Step 0 matches initial state 100%):

```html
<!doctype html>
<!-- BEAT CONTRACT: 0 Origin | 1 Tally | 2 Role 1 Green | 3 Predict | 4 Role 2 Rust | 5 Stakes & Transfer -->
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Interactive Teaching Scene · lj-slides</title>
<style>
:root{--paper:#FBF7F0;--paper-2:#F2EADD;--border:#CFC2AE;--ink:#3A2E27;--ink-2:#55473C;--ink-3:#6B5B4F;--keystone:#EAE1D0;--green:#2F6A3D;--green-bg:#EDF3E8;--rust:#94501F;--rust-bg:#F3E2D3;--cobalt:#1D5A88;--cobalt-bg:#E3EDF5;--coral:#A8241A;--coral-bg:#F7E6E3;--serif:Georgia,"Noto Serif SC",serif;--sans:system-ui,-apple-system,"Segoe UI","PingFang SC",sans-serif;--mono:ui-monospace,Consolas,monospace;--ease-ui:cubic-bezier(0.23,1,0.32,1);--ease-stage:cubic-bezier(0.22,0.7,0.2,1)}
*{box-sizing:border-box;font-synthesis:none} html,body{margin:0;width:100%;height:100%;overflow:hidden;background:var(--paper);color:var(--ink);font:400 20px/1.4 var(--sans);font-variant-numeric:tabular-nums}
#stage{position:absolute;left:0;top:0;width:1280px;height:720px;transform-origin:0 0;overflow:hidden;background:var(--paper);user-select:none}
.kick{position:absolute;left:64px;top:32px;margin:0;font:600 17.5px/1 var(--mono);letter-spacing:.08em;text-transform:uppercase;color:var(--ink-3)} .kick b{color:var(--rust)}
h1.h{position:absolute;left:64px;right:64px;top:58px;margin:0;font:500 36px/1.15 var(--serif)} h1.h em{font-style:italic;color:var(--rust)}
.sub{position:absolute;left:64px;right:64px;top:108px;margin:0;font:400 18.5px/1.35 var(--sans);color:var(--ink-2)}
@keyframes stepIn{from{opacity:0;transform:translateY(6px) scale(0.98)}to{opacity:1;transform:none}}
.step-layer:not(.on),[data-step-vis="0"]{display:none!important;opacity:0;visibility:hidden;pointer-events:none}
.step-layer.on,[data-step-vis="1"]{opacity:1;visibility:visible;pointer-events:auto;animation:stepIn 480ms var(--ease-stage) both}
#leftCol{position:absolute;left:64px;top:164px;width:516px;max-height:424px;display:flex;flex-direction:column;gap:14px;pointer-events:auto}
#rightCol{position:absolute;left:636px;top:164px;width:580px;height:424px;pointer-events:auto}
.draw-path{stroke-dasharray:1;stroke-dashoffset:1;opacity:0;transition:stroke-dashoffset 680ms var(--ease-stage),opacity 240ms var(--ease-stage)} .draw-path.on{stroke-dashoffset:0;opacity:1}
.pill{appearance:none;border:1.5px solid var(--border);background:var(--paper-2);border-radius:999px;padding:8px 20px;font:500 18px/1.15 var(--sans);color:var(--ink);cursor:pointer;transition:transform 140ms var(--ease-ui),background-color 150ms var(--ease-ui),border-color 150ms var(--ease-ui)}
.pill:active{transform:scale(0.97)} .pill.on{background:var(--rust-bg);border-color:var(--rust);color:var(--rust);font-weight:600}
@media (hover:hover) and (pointer:fine){.pill:hover{border-color:var(--rust)}}
.term-badge{display:inline-flex;flex-direction:column;gap:2px;padding:8px 16px;border-radius:8px;border:2px solid} .term-badge b{font:600 24px/1.12 var(--serif)} .term-badge span{font:500 17.5px/1.2 var(--mono);color:var(--ink-2)}
.take{position:absolute;left:64px;right:64px;top:604px;display:flex;align-items:baseline;gap:14px;padding:10px 18px;border-radius:8px;background:var(--paper-2);border-left:4px solid var(--rust);font:400 18.5px/1.35 var(--sans)} .take b{font:700 17.5px/1 var(--mono);text-transform:uppercase;color:var(--rust);white-space:nowrap}
#hud{position:absolute;left:64px;right:64px;bottom:14px;display:flex;align-items:center;justify-content:space-between;font:500 17.5px/1 var(--mono);color:var(--ink-3)}
.nav-btn{appearance:none;border:1px solid var(--border);background:var(--paper-2);border-radius:6px;padding:2px 10px;font:600 17.5px/1 var(--mono);color:var(--ink);cursor:pointer}
#notes{position:fixed;left:24px;right:24px;bottom:48px;background:#251F1A;color:#F7F1E8;padding:16px 22px;border-radius:10px;border-left:4px solid #E08B55;font:400 18px/1.55 var(--sans);display:none;z-index:30} #notes.open{display:block} #notes p{margin:4px 0} #notes .zh{color:#D8CBB8}
@media (prefers-reduced-motion:reduce){.step-layer,.draw-path,.pill{transition:none!important;animation:none!important;transform:none!important}}
html.qa .step-layer,html.qa .draw-path,html.qa .pill{transition:none!important;animation:none!important}
</style></head><body>
<div id="stage">
  <p class="kick" id="kick"></p><h1 class="h" id="title"></h1><p class="sub" id="sub"></p>
  <svg id="sceneSvg" viewBox="0 0 1280 720" width="1280" height="720" overflow="visible" style="position:absolute;inset:0;pointer-events:none"></svg>
  <div id="sceneUi" style="position:absolute;inset:0;pointer-events:none"><div id="leftCol"></div><div id="rightCol"></div></div>
  <div class="take step-layer" id="take"><b>Take-home</b><span id="takeTxt"></span></div>
  <div id="hud" data-chrome><span><button class="nav-btn" id="btnPrev" type="button">‹</button> <button class="nav-btn" id="btnNext" type="button">›</button> &nbsp;<span id="prog"></span></span><span>← / → step · N script · R reset</span></div>
</div>
<aside id="notes" data-chrome><p id="noteEn"></p><p class="zh" id="noteZh"></p></aside>
<script>
(function(){
  'use strict';
  const params=new URLSearchParams(location.search); if(params.has('qa'))document.documentElement.classList.add('qa');
  function hollowReticleSVG(x,y,c='#1D5A88',r=11){const a=r+1,b=r+6;return `<g transform="translate(${x},${y})"><circle r="${r}" fill="none" stroke="#FBF7F0" stroke-width="3"/><circle r="${r}" fill="none" stroke="${c}" stroke-width="1.8"/><path d="M-${b},0H-${a}M${a},0H${b}M0,-${b}V-${a}M0,${a}V${b}" stroke="${c}" stroke-width="1.6" stroke-linecap="round"/></g>`;}
  function setStepVis(s,on){const e=typeof s==='string'?document.querySelector(s):s;if(!e)return;e.classList.toggle('on',!!on);e.dataset.stepVis=on?'1':'0';if('inert' in e)e.inert=!on;e.setAttribute('aria-hidden',on?'false':'true');}
  const BEATS=[/* { kick, title, sub, take, en, zh } */];
  const state={step:0,prediction:null};
  function renderScene(step,state){/* Pure idempotent update from (step, state); explicitly reset all attributes when stepping back! */}
  function fit(){const s=document.getElementById('stage'),k=Math.min(innerWidth/1280,innerHeight/720);s.style.transform=`translate(${((innerWidth-1280*k)/2).toFixed(1)}px,${((innerHeight-720*k)/2).toFixed(1)}px) scale(${k.toFixed(4)})`;}
  function render(){const b=BEATS[state.step]||{};document.getElementById('kick').innerHTML=b.kick||'';document.getElementById('title').innerHTML=b.title||'';document.getElementById('sub').innerHTML=b.sub||'';document.getElementById('prog').textContent=`Step ${state.step+1} / ${BEATS.length}`;document.getElementById('noteEn').textContent=b.en||'';document.getElementById('noteZh').textContent=b.zh||'';document.getElementById('takeTxt').innerHTML=b.take||'';setStepVis('#take',!!b.take);document.querySelectorAll('[data-steps]').forEach(el=>setStepVis(el,el.dataset.steps.split(',').some(r=>r.includes('-')?(state.step>=+r.split('-')[0]&&state.step<=+r.split('-')[1]):+r===state.step)));renderScene(state.step,state);}
  function go(n){state.step=Math.max(0,Math.min(BEATS.length-1,Math.trunc(n)));render();}
  addEventListener('resize',fit);fit(); if(params.has('step')){const q=Math.trunc(+params.get('step'));if(Number.isFinite(q))state.step=Math.max(0,Math.min(BEATS.length-1,q));}
  document.getElementById('btnPrev').onclick=e=>{e.stopPropagation();go(state.step-1)}; document.getElementById('btnNext').onclick=e=>{e.stopPropagation();go(state.step+1)};
  document.addEventListener('click',e=>{const p=e.target.closest('[data-pred]');if(p){e.stopPropagation();state.prediction=p.dataset.pred;render();return;}if(e.target.closest('button,input,a,[data-interactive],#notes'))return;go(state.step+1);});
  addEventListener('keydown',e=>{if(e.key===' '&&e.target?.closest('button,input,a'))return;if(['ArrowRight',' ','PageDown'].includes(e.key)){e.preventDefault();go(state.step+1);}else if(['ArrowLeft','PageUp'].includes(e.key)){e.preventDefault();go(state.step-1);}else if(e.key==='r'||e.key==='R'){state.prediction=null;go(0);}else if(e.key==='n'||e.key==='N')document.getElementById('notes').classList.toggle('open');});
  function selfAudit(){document.documentElement.classList.add('qa');const sv=state.step,iss=[];go(0);const s0=document.getElementById('stage').innerText;for(let i=0;i<BEATS.length;i++){go(i);if(!BEATS[i].en)iss.push('no-note-'+i);}go(0);if(document.getElementById('stage').innerText!==s0)iss.push('back-mismatch');go(sv);return{ok:!iss.length,steps:BEATS.length,issues:iss};}
  window.SCENE={get step(){return state.step},get count(){return BEATS.length},state,go,hollowReticleSVG,setStepVis,selfAudit,currentNote:()=>BEATS[state.step]?.en||''}; render();
})();
</script></body></html>
```
</canonical_starter>
