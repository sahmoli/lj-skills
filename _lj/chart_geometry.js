// Runs in the local browser on the rendered SVG tree (also on vector PDF projections).
({rootSelector = "", pdfGlyphs = null} = {}) => {
  const root = rootSelector ? document.querySelector(rootSelector) : document;
  const report = {status: "not-detected", pointCount: 0, framePointCounts: [], frameClearance: [],
    labelsChecked: 0, ticksChecked: 0, findings: [], gaps: [], limitations: []};
  const gap = reason => { if (!report.gaps.includes(reason)) report.gaps.push(reason); };
  const hit = (code, svg, shape, detail = {}) => {
    if (report.findings.length < 60) report.findings.push({code, svg, shape, ...detail});
  };
  const pos = (m, x, y) => new DOMPoint(x, y).matrixTransform(m);
  const matrix = m => new DOMMatrix([m.a,m.b,m.c,m.d,m.e,m.f]);
  const localTransform = el => {
    const transform = getComputedStyle(el).transform;
    return transform === "none" ? new DOMMatrix() : new DOMMatrix(transform);
  };
  const box = (x, y, w, h) => ({x, y, w, h, r: x + w, b: y + h});
  const project = (b, m) => {
    const corners = [pos(m,b.x,b.y), pos(m,b.r,b.y), pos(m,b.x,b.b), pos(m,b.r,b.b)];
    const xs = corners.map(p => p.x), ys = corners.map(p => p.y);
    const x = Math.min(...xs), y = Math.min(...ys);
    return box(x,y,Math.max(...xs)-x,Math.max(...ys)-y);
  };
  const rawBox = el => { const b = el.getBBox(); return box(b.x,b.y,b.width,b.height); };
  const near = (b, p, pad = 0) =>
    p.x >= b.x-pad && p.x <= b.r+pad && p.y >= b.y-pad && p.y <= b.b+pad;
  const crosses = (a,b,pad=0) => a.x < b.r+pad && a.r > b.x-pad && a.y < b.b+pad && a.b > b.y-pad;
  const middle = b => ({x:(b.x+b.r)/2,y:(b.y+b.b)/2});
  const distance = (b,p) => Math.hypot(Math.max(b.x-p.x,p.x-b.r,0),Math.max(b.y-p.y,p.y-b.b,0));
  const isAxisAligned = m => (Math.abs(m.b)+Math.abs(m.c) < 1e-6) || (Math.abs(m.a)+Math.abs(m.d) < 1e-6);
  const numeric = /^[+\-−]?(?:\d[\d,.]*|\.\d+)(?:\s?[%kKmMbB]|[eE][+\-−]?\d+)?$/;
  const percent = /\d\s?%/;
  const canvas = document.createElement("canvas").getContext("2d");
  const maskJobs = [], checks = [];
  let atlas, batch = [], nextMask = 0;
  let candidates = 0;
  const glyphPositions = new Map();
  for (const [key, char, transform, paint, width] of pdfGlyphs?.positions || []) {
    const x = Math.round(transform[4]*10), y = Math.round(transform[5]*10);
    const position = `${char},${x},${y}`;
    if (!glyphPositions.has(position)) glyphPositions.set(position, []);
    glyphPositions.get(position).push({key, transform:new DOMMatrix(transform), paint, width});
  }
  const color = value => {
    canvas.fillStyle = "#000";
    canvas.fillStyle = value;
    return canvas.fillStyle;
  };

  // Render isolated text in the live document so Chromium uses the loaded fonts,
  // original text shaping and positioned tspans. Paint and transforms are
  // applied separately by the original SVG's geometry and visibility tests.
  const ns = "http://www.w3.org/2000/svg";
  const textStyles = ("font-family font-size font-size-adjust font-style font-weight font-stretch font-kerning " +
    "font-feature-settings font-variation-settings font-variant font-optical-sizing letter-spacing " +
    "word-spacing text-anchor text-transform white-space direction unicode-bidi writing-mode " +
    "dominant-baseline alignment-baseline baseline-shift text-rendering").split(" ");
  function queueMask(label, bounds, strokeOnly = false) {
    const source = label.node;
    const nodes = [source,...source.querySelectorAll("*")];
    if (nodes.some(node => {
      const s = getComputedStyle(node);
      const paint = strokeOnly ? s.stroke : s.fill;
      return !["text","tspan","a"].includes(node.localName) || paint.startsWith("url(") ||
        node !== source && ["transform","clip-path","mask-image","filter","mix-blend-mode"].some(
          name => !["none","normal"].includes(s.getPropertyValue(name)));
    })) {
      gap("label has unsupported text layout, paint or compositing near a stroke");
      return null;
    }
    function copy(original) {
      const node = document.createElementNS(ns,original.localName);
      const s = getComputedStyle(original);
      for (const name of ["x","y","dx","dy","rotate","textLength","lengthAdjust","lang"]) {
        if (!original.hasAttribute(name)) continue;
        const lengths = ["x","y","dx","dy"].includes(name) && original[name]?.baseVal;
        node.setAttribute(name,lengths ? Array.from(lengths,len => len.value).join(" ") : original.getAttribute(name));
      }
      // Keep the original coordinate attributes, including per-character
      // positions, rotations, textLength and explicit baseline offsets.
      for (const name of textStyles) node.style.setProperty(name,s.getPropertyValue(name));
      node.style.display = s.display;
      node.style.visibility = s.visibility;
      node.style.opacity = original === source ? "1" : s.opacity;
      node.style.fill = !strokeOnly && alpha(s.fill)*Number(s.fillOpacity) > .15 ? "black" : "none";
      node.style.stroke = strokeOnly && alpha(s.stroke)*Number(s.strokeOpacity) >= .85 &&
        color(s.stroke) !== color(s.fill) ? "black" : "none";
      for (const name of ["stroke-width","stroke-linecap","stroke-linejoin","stroke-miterlimit",
        "stroke-dasharray","stroke-dashoffset"]) node.style.setProperty(name,s.getPropertyValue(name));
      for (const child of original.childNodes) {
        if (child.nodeType === Node.ELEMENT_NODE) node.appendChild(copy(child));
        if (child.nodeType === Node.TEXT_NODE) node.append(child.data);
      }
      return node;
    }
    const job = {clone:copy(source), bounds};
    maskJobs.push(job);
    return job;
  }

  function prepareMasks() {
    if (nextMask >= maskJobs.length) return null;
    const width = document.documentElement.clientWidth;
    const height = document.documentElement.clientHeight;
    atlas = document.createElement("div");
    atlas.setAttribute("popover","manual");
    atlas.setAttribute("aria-hidden","true");
    atlas.style.cssText = "all:initial;position:fixed;inset:0 auto auto 0;margin:0;padding:0;border:0;background:white;pointer-events:none";
    const shadow = atlas.attachShadow({mode:"closed"});
    const svg = document.createElementNS(ns,"svg");
    shadow.appendChild(svg);
    batch = [];
    let x = 0, y = 0, row = 0, usedWidth = 0;
    while (nextMask < maskJobs.length) {
      const job = maskJobs[nextMask], b = job.bounds;
      const scale = Math.min(80/b.h,(width-2)/b.w,(height-2)/b.h);
      if (!Number.isFinite(scale) || scale <= 0 || scale*b.h < 8) {
        gap("label is too wide to sample glyph ink");
        nextMask++;
        continue;
      }
      const w = Math.ceil(b.w*scale)+2, h = Math.ceil(b.h*scale)+2;
      if (x+w > width) { x=0; y+=row; row=0; }
      if (y+h > height) break;
      const tile = document.createElementNS(ns,"svg");
      tile.setAttribute("x",x+1);
      tile.setAttribute("y",y+1);
      tile.setAttribute("width",w-2);
      tile.setAttribute("height",h-2);
      tile.setAttribute("viewBox",`${b.x} ${b.y} ${(w-2)/scale} ${(h-2)/scale}`);
      tile.appendChild(job.clone);
      svg.appendChild(tile);
      batch.push({job,x,y,w,h,scale});
      nextMask++;
      x += w;
      usedWidth = Math.max(usedWidth,x);
      row = Math.max(row,h);
    }
    if (!batch.length) return null;
    const reference = document.createElementNS(ns,"rect");
    reference.setAttribute("width","1");
    reference.setAttribute("height","1");
    svg.appendChild(reference);
    svg.setAttribute("width",usedWidth);
    svg.setAttribute("height",y+row);
    svg.style.display = "block";
    document.documentElement.appendChild(atlas);
    atlas.showPopover();
    return {x:window.scrollX,y:window.scrollY,width:usedWidth,height:y+row};
  }

  async function readMasks(png) {
    const bytes = Uint8Array.from(atob(png),c => c.charCodeAt(0));
    const image = await createImageBitmap(new Blob([bytes],{type:"image/png"}));
    const context = document.createElement("canvas").getContext("2d");
    context.canvas.width = image.width;
    context.canvas.height = image.height;
    context.drawImage(image,0,0);
    image.close();
    if (context.getImageData(0,0,1,1).data[0] > 40) {
      gap("browser did not capture the isolated glyph mask");
      atlas.remove();
      atlas = null;
      return;
    }
    for (const {job,x,y,w,h,scale} of batch) {
      const pixels = context.getImageData(x,y,w,h).data;
      job.has = p => {
        const i = Math.floor((p.x-job.bounds.x)*scale+1);
        const j = Math.floor((p.y-job.bounds.y)*scale+1);
        return i >= 0 && i < w && j >= 0 && j < h && pixels[(j*w+i)*4] < 160;
      };
    }
    atlas.remove();
    atlas = null;
  }
  const svgs = root ? [...root.querySelectorAll("svg")] : [];
  if (root?.matches?.("svg")) svgs.unshift(root);

  for (const [svgIndex, svg] of svgs.entries()) {
    const ctm = svg.getScreenCTM();
    if (!ctm || !svg.getClientRects().length) continue;
    const absolute = matrix(ctm);
    const base = absolute.inverse();
    const rel = node => base.multiply(matrix(node.getScreenCTM()));
    const styles = new Map();
    const styling = node => {
      if (!styles.has(node)) styles.set(node, getComputedStyle(node));
      return styles.get(node);
    };
    // Do not treat a scrollable panorama's offscreen content as missing ink.
    function effects(node) {
      let opacity = 1, unsupported = false;
      const clips = [];
      for (let el = node; el; el = el.parentElement) {
        const s = styling(el);
        opacity *= Number(s.opacity);
        if (s.display === "none" || s.contentVisibility === "hidden") opacity = 0;
        if (s.maskImage !== "none" || s.filter !== "none" || s.mixBlendMode !== "normal") unsupported = true;
        if (s.clipPath !== "none") {
          const match = /^url\(["']?([^"')]+)["']?\)$/.exec(s.clipPath);
          const id = match?.[1].split("#").pop();
          const clip = id && document.getElementById(id);
          if (!clip || !el.getScreenCTM || clip.localName !== "clipPath" || clip.getAttribute("clipPathUnits") === "objectBoundingBox" ||
              svg.getRootNode() !== clip.getRootNode()) {
            unsupported = true;
          } else {
            const inverse = rel(el).multiply(localTransform(clip)).inverse();
            const parts = [...clip.children];
            if (parts.some(p => !p.isPointInFill || styling(p).clipPath !== "none")) unsupported = true;
            else {
              const tests = parts.map(part => [part,localTransform(part).inverse().multiply(inverse)]);
              clips.push(p => tests.some(([part,inv]) => part.isPointInFill(pos(inv,p.x,p.y))));
            }
          }
        }
        if (el.localName === "svg" && ["hidden","clip","scroll","auto"].includes(s.overflow)) {
          const viewport = el.getBoundingClientRect();
          clips.push(p => {
            const screen = pos(absolute,p.x,p.y);
            return screen.x >= viewport.left && screen.x <= viewport.right &&
                   screen.y >= viewport.top && screen.y <= viewport.bottom;
          });
        }
      }
      return {opacity, unsupported, visibleAt: p => clips.every(test => test(p))};
    }
    function alpha(paint) {
      if (paint === "none" || paint === "transparent") return 0;
      if (paint.startsWith("rgba(")) return Number(paint.slice(5,-1).split(",").at(-1));
      return 1;
    }
    const defs = "defs, clipPath, mask, marker, pattern, symbol";
    const shapes = [...svg.querySelectorAll("path,rect,line,polyline,polygon,circle,ellipse,text,use,image,foreignObject")]
      .filter(node => node.closest("svg") === svg && !node.closest(defs))
      .flatMap((node,index) => {
        const s = styling(node);
        if (!node.getScreenCTM() || s.visibility !== "visible") return [];
        const fx = effects(node);
        if (!fx.opacity) return [];
        const m = rel(node), inv = m.inverse(), b = rawBox(node), bounds = project(b,m);
        if (!Number.isFinite(inv.a) || !(bounds.w || bounds.h)) return [];
        const line = parseFloat(s.strokeWidth) || 0;
        const fill = fx.opacity * alpha(s.fill) * Number(s.fillOpacity);
        const stroke = line ? fx.opacity * alpha(s.stroke) * Number(s.strokeOpacity) : 0;
        const kind = node.localName;
        // The browser measures the actual paint, including rounded corners, dashes and joins.
        const paint = (p, type) => fx.visibleAt(p) && node[type]?.(pos(inv,p.x,p.y));
        return [{node, index, kind, fx, m, inv, b, bounds, fill, stroke, line, paint,
          text: kind === "text" ? node.textContent.trim() : "",
          nonScaling: s.vectorEffect === "non-scaling-stroke"}];
      });
    if (shapes.some(s => ["use","image","foreignObject"].includes(s.kind))) {
      report.limitations = ["referenced, raster or embedded artwork needs separate inspection"];
    }
    const outline = o => {
      if (!o.outline) {
        const length = o.node.getTotalLength();
        o.outline = Array.from({length: 33}, (_,i) => o.node.getPointAtLength(length*i/32));
      }
      return o.outline;
    };
    const round = o => {
      const {b,kind} = o;
      if (kind === "circle" || kind === "ellipse") return true;
      if (kind !== "path" || !b.w || !b.h || Math.max(b.w,b.h)/Math.min(b.w,b.h) > 3) return false;
      const d = o.node.getAttribute("d") || "";
      if (!/[cCqQaA]/.test(d) || (d.match(/[mM]/g)||[]).length !== 1) return false;
      const c = middle(b);
      return outline(o).every(p => Math.abs(Math.hypot(2*(p.x-c.x)/b.w,2*(p.y-c.y)/b.h)-1) < .025);
    };
    const rect = o => {
      if (o.kind === "rect") return !parseFloat(styling(o.node).rx) && !parseFloat(styling(o.node).ry);
      if (o.kind !== "path") return false;
      const d = o.node.getAttribute("d") || "";
      if (!/z\s*$/i.test(d) || /[cCsSqQtTaA]/.test(d) || (d.match(/[mM]/g)||[]).length !== 1) return false;
      const {b} = o;
      const tol = .001 * Math.min(b.w,b.h);
      const ps = outline(o);
      return ps.every(p => Math.min(Math.abs(p.x-b.x),Math.abs(p.x-b.r),
        Math.abs(p.y-b.y),Math.abs(p.y-b.b)) <= tol) &&
        [box(b.x,b.y,0,0),box(b.r,b.y,0,0),box(b.x,b.b,0,0),box(b.r,b.b,0,0)]
          .every(c => ps.some(p => distance(c,p) < o.node.getTotalLength()/32));
    };
    const frames = shapes.filter(s => s.bounds.w > 16 && s.bounds.h > 16 && s.stroke > .15 && rect(s));
    const points = shapes.filter(s => (s.fill > .12 || s.stroke > .12) && round(s));
    const halfStroke = (o,m) => {
      if (!o.stroke) return [0,0];
      const matrix = o.nonScaling ? m.multiply(o.inv).multiply(base) : m;
      return [Math.hypot(matrix.a,matrix.c)*o.line/2,Math.hypot(matrix.b,matrix.d)*o.line/2];
    };
    const assigned = new Map(frames.map(f => [f,[]]));
    for (const point of points) {
      const center = middle(point.bounds);
      const possible = frames.filter(f => {
        const c = pos(f.inv,center.x,center.y);
        const m = f.inv.multiply(point.m);
        const rx = Math.hypot(m.a*point.b.w,m.c*point.b.h)/2;
        const ry = Math.hypot(m.b*point.b.w,m.d*point.b.h)/2;
        const pad = Math.max(Math.max(rx,ry)*5, Math.min(f.b.w,f.b.h)*.12);
        return f.b.w >= 6*rx && f.b.h >= 6*ry && near(f.b,c,pad);
      });
      possible.sort((a,b) => distance(a.bounds,center)-distance(b.bounds,center) ||
        a.bounds.w*a.bounds.h-b.bounds.w*b.bounds.h);
      const frame = possible[0];
      if (frame) assigned.get(frame).push(point);
      else if (point.node.hasAttribute("data-lj-point")) gap("declared scatter point has no identifiable frame");
    }
    const labels = shapes.filter(s => s.text && s.fill > .15);
    const glyphPaths = new Map();
    function pdfInk(l) {
      if (l.ink !== undefined) return l.ink;
      const glyphs = [], origins = [], keys = [];
      const text = [...l.node.textContent];
      for (let i=0;i<text.length && i<l.node.getNumberOfChars();i++) {
        const char = text[i];
        if (!char.trim()) continue;
        const origin = l.node.getStartPositionOfChar(i);
        const p = pos(l.m,origin.x,origin.y);
        const x = Math.round(p.x*10), y = Math.round(p.y*10);
        const paint = color(styling(l.node).fill);
        let glyph;
        for (const dx of [0,-1,1]) for (const dy of [0,-1,1]) {
          glyph ||= glyphPositions.get(`${char},${x+dx},${y+dy}`)?.find(g => color(g.paint) === paint);
        }
        if (!glyph || !pdfGlyphs.outlines[glyph.key]) { l.ink = null; return null; }
        origins.push([glyph.transform.e,glyph.transform.f]);
        keys.push(glyph.key);
        if (!glyphPaths.has(glyph.key)) {
          const paths = pdfGlyphs.outlines[glyph.key].map(([d, transform]) => {
            const path = document.createElementNS(svg.namespaceURI,"path");
            path.setAttribute("d",d);
            path.setAttribute("visibility","hidden");
            svg.appendChild(path);
            return [path, new Path2D(d), transform ? new DOMMatrix(transform) : new DOMMatrix()];
          });
          glyphPaths.set(glyph.key,paths);
        }
        for (const [path,outline,transform] of glyphPaths.get(glyph.key)) {
          const map = l.inv.multiply(glyph.transform).multiply(transform);
          glyphs.push({path,outline,width:glyph.width,inverse:map.inverse(),bounds:project(rawBox(path),map)});
        }
      }
      if (!glyphs.length) { l.ink = null; return null; }
      const x = Math.min(...glyphs.map(g => g.bounds.x)), y = Math.min(...glyphs.map(g => g.bounds.y));
      l.ink = {origins,keys,stroked:glyphs.every(g => g.width > 0),
        bounds:box(x,y,Math.max(...glyphs.map(g => g.bounds.r))-x,
        Math.max(...glyphs.map(g => g.bounds.b))-y),
        has: p => glyphs.some(g => {
          const q = pos(g.inverse,p.x,p.y);
          if (!g.width) return near(g.bounds,p) && g.path.isPointInFill(q);
          canvas.lineWidth = g.width;
          return canvas.isPointInStroke(g.outline,q.x,q.y);
        })};
      return l.ink;
    }
    const fills = shapes.filter(s => s.fill >= .55 && s.node.isPointInFill && s.bounds.w > 0 && s.bounds.h > 0);
    // A PDF may outline a dashed or wide fitting stroke as a filled path.
    // Inspect compact backing ink, leaving line/point overlays to the label screen.
    const backings = fills.filter(o => {
      if (points.includes(o)) return false;
      if (o.kind === "rect") return true;
      if (o.kind === "path" && ((o.node.getAttribute("d") || "").match(/[mM]/g) || []).length > 1) return false;
      let filled = 0;
      for (let row=0;row<9;row++) for (let col=0;col<9;col++) {
        if (o.node.isPointInFill(new DOMPoint(o.b.x+(col+.5)*o.b.w/9,o.b.y+(row+.5)*o.b.h/9))) filled++;
      }
      return filled >= 40;
    });
    for (const [frame,marks] of assigned) {
      if (marks.length < 4 && !frame.node.hasAttribute("data-lj-plot")) continue;
      // A boxed cluster of same-scale circular marks is a scatter candidate.
      // Frames with a wide mix of icon sizes stay outside the heuristic.
      const sizes = marks.map(p => Math.max(p.bounds.w,p.bounds.h)).sort((a,b)=>a-b);
      const median = sizes[Math.floor(sizes.length/2)] || 0;
      const clustered = marks.filter(p => Math.max(p.bounds.w,p.bounds.h) <= median*1.65 &&
        Math.max(p.bounds.w,p.bounds.h) >= median*.55);
      if (!frame.node.hasAttribute("data-lj-plot") && clustered.length < 4) continue;
      const active = marks.filter(p => clustered.includes(p) || p.node.hasAttribute("data-lj-point"));
      if (!active.length) { gap("declared plot has no measurable circular marks"); continue; }
      const index = report.framePointCounts.length;
      report.framePointCounts.push(active.length);
      report.pointCount += active.length;
      let frameClearance = Infinity;
      if (frame.fx.unsupported) gap("plot frame has unsupported clipping or compositing");
      for (const p of active) {
        if (p.fx.unsupported) { gap("scatter point has unsupported clipping or compositing"); continue; }
        const c = middle(p.b), map = frame.inv.multiply(p.m), t = pos(map,c.x,c.y);
        const [sx,sy] = halfStroke(p,map);
        const [fx,fy] = halfStroke(frame,new DOMMatrix());
        const rx = Math.hypot(map.a*p.b.w,map.c*p.b.h)/2+sx;
        const ry = Math.hypot(map.b*p.b.w,map.d*p.b.h)/2+sy;
        const b = frame.b;
        const clearance = Math.min(t.x-rx-b.x-fx,t.y-ry-b.y-fy,b.r-t.x-rx-fx,b.b-t.y-ry-fy);
        frameClearance = Math.min(frameClearance,clearance);
        const cropped = !near(b,t);
        if (clearance < -.015 * Math.min(rx,ry) && !frame.node.hasAttribute("data-lj-allow-edge")) {
          hit(cropped ? "point-center-outside" : "point-ink-crosses-frame",svgIndex,p.index,{frame:index});
        }
        const [px,py] = halfStroke(p,new DOMMatrix());
        const samples = [pos(p.m,c.x,c.y)];
        for (const fraction of [.35,.66,.88,.97]) {
          for (let n=0;n<32;n++) {
            const a = n*Math.PI/16;
            const q = pos(p.m,c.x+Math.cos(a)*(p.b.w/2+(p.nonScaling?0:p.line/2))*fraction,
              c.y+Math.sin(a)*(p.b.h/2+(p.nonScaling?0:p.line/2))*fraction);
            if (p.nonScaling) { q.x += Math.cos(a)*px*fraction; q.y += Math.sin(a)*py*fraction; }
            if (p.node.isPointInFill(pos(p.inv,q.x,q.y)) && p.fill > .12 ||
                p.node.isPointInStroke(pos(p.inv,q.x,q.y)) && p.stroke > .12) samples.push(q);
          }
        }
        if (!p.node.hasAttribute("data-lj-allow-edge") && samples.filter(q => !p.fx.visibleAt(q)).length >= 2) {
          hit("point-clipped",svgIndex,p.index,{frame:index});
        }
        for (const cover of backings) {
          if (cover.index <= p.index || cover === frame ||
              cover.node.hasAttribute("data-lj-allow-overlap") ||
              !crosses(p.bounds,cover.bounds,Math.max(px,py))) continue;
          if (cover.fx.unsupported) { gap("possible scatter occluder has unsupported compositing"); continue; }
          const covered = samples.filter(q => p.fx.visibleAt(q) && cover.paint(q,"isPointInFill")).length;
          if (covered >= 2) {
            hit("point-occluded-by-fill",svgIndex,p.index,{frame:index,cover:cover.index});
            break;
          }
        }
      }
      report.frameClearance.push(Number.isFinite(frameClearance) ? +frameClearance.toFixed(3) : null);
      // Measure outside numeric ticks near a frame, in the frame's own axes.
      for (const l of labels.filter(l => numeric.test(l.text))) {
        const m = frame.inv.multiply(l.m);
        if (!isAxisAligned(m)) continue;
        const ink = textInk(l);
        const t = project(ink,m), b = frame.b;
        const c = middle(t), h = t.h;
        if (!h || !l.fx.visibleAt(middle(l.bounds))) continue;
        const [fx,fy] = halfStroke(frame,new DOMMatrix());
        const horizontal = c.x >= b.x-h && c.x <= b.r+h;
        const vertical = c.y >= b.y-h && c.y <= b.b+h;
        const gaps = [];
        if (horizontal && c.y > b.b) gaps.push(t.y-b.b-fy);
        if (horizontal && c.y < b.y) gaps.push(b.y-t.b-fy);
        if (vertical && c.x < b.x) gaps.push(b.x-t.r-fx);
        if (vertical && c.x > b.r) gaps.push(t.x-b.r-fx);
        if (gaps.length && Math.min(...gaps) < h*1.5) {
          report.ticksChecked++;
          if (Math.min(...gaps) < h*.12 && !l.node.hasAttribute("data-lj-allow-overlap")) {
            hit("tick-clearance",svgIndex,l.index,{frame:index});
          }
        }
      }
    }

    function textInk(l) {
      const node = l.node, s = styling(node), b = l.b;
      if (pdfGlyphs) return pdfInk(l)?.bounds || b;
      canvas.font = [s.fontStyle,s.fontWeight,s.fontSize,s.fontFamily].join(" ");
      const metrics = canvas.measureText(l.text);
      const y = node.getStartPositionOfChar(0).y;
      const top = y-metrics.actualBoundingBoxAscent, bottom = y+metrics.actualBoundingBoxDescent;
      return bottom > top ? box(b.x,top,b.w,bottom-top) : b;
    }
    const traces = shapes.filter(o => {
      if (o.stroke < .34 || o.fill > .1) return false;
      if (!["path","line","polyline"].includes(o.kind)) return false;
      return o.kind !== "path" || !/[zZ]/.test(o.node.getAttribute("d") || "");
    });
    const dataLabels = labels.filter(l => percent.test(l.text) || numeric.test(l.text) ||
      l.node.hasAttribute("data-lj-data-label"));
    // PDF exporters can encode the white outline as an expanded glyph in a
    // separate Type3 font. Associate it with the immediately following fill
    // only when its actual outline surrounds the matching foreground label.
    const pdfHalos = new Map();
    if (pdfGlyphs) for (const [i, label] of dataLabels.entries()) {
      for (const back of [dataLabels[i-1],dataLabels[i+1]]) {
        if (!back || Math.abs(label.index-back.index) !== 1 || back.text !== label.text ||
            back.fill < .85 || back.fx.unsupported ||
            color(styling(back.node).fill) === color(styling(label.node).fill)) continue;
        const foreground = pdfInk(label), backing = pdfInk(back);
        if (!foreground || !backing || foreground.stroked || foreground.origins.length !== backing.origins.length ||
            !foreground.origins.every(([x,y],i) =>
              Math.hypot(x-backing.origins[i][0],y-backing.origins[i][1]) < .15)) continue;
        if (backing.stroked && foreground.keys.every((key,i) => key === backing.keys[i])) {
          pdfHalos.set(label,back);
          break;
        }
        if (back.index > label.index || !back.node.getAttribute("font-family")?.startsWith("Type3 ")) continue;
        const b = project(backing.bounds,label.inv.multiply(back.m)), f = foreground.bounds;
        const pad = f.h*.025;
        if (b.x < f.x-pad && b.y < f.y-pad && b.r > f.r+pad && b.b > f.b+pad &&
            b.w < f.w+f.h && b.h < f.h*2 && distance(f,middle(b)) === 0) {
          pdfHalos.set(label,back);
          (report.pdfHaloPairs ||= []).push([label.text,
            [back.node.getAttribute("font-family"),...backing.origins[0]],
            [label.node.getAttribute("font-family"),...foreground.origins[0]]]);
          break;
        }
      }
    }
    const haloLayers = new Set(pdfHalos.values());
    for (const l of dataLabels) {
      if (haloLayers.has(l)) continue;
      if (l.node.hasAttribute("data-lj-allow-overlap")) continue;
      const exact = pdfGlyphs && pdfInk(l);
      const ink = pdfGlyphs ? exact?.bounds || l.b : l.b;
      if (!ink.w || !ink.h) continue;
      const labelHeight = pdfGlyphs ? ink.h : textInk(l).h;
      let glyph, halo;
      let reported = false;
      const back = pdfHalos.get(l);
      for (const trace of traces) {
        const map = l.inv.multiply(trace.m);
        const span = project(trace.b,map);
        if (Math.max(span.w,span.h) < labelHeight*2.2) continue;
        const [x,y] = halfStroke(trace,map);
        if (!crosses(ink,span,Math.max(x,y)*1.5)) continue;
        if (pdfGlyphs && !exact) { gap("PDF label outline unavailable near a stroke"); continue; }
        if (trace.fx.unsupported || l.fx.unsupported || styling(trace.node).stroke.startsWith("url(")) {
          gap("label or stroke has unsupported paint or compositing");
          continue;
        }
        candidates++;
        if (glyph === undefined) {
          glyph = exact || queueMask(l,ink);
          const stroke = styling(l.node).stroke;
          if (!pdfGlyphs && l.stroke >= .85 && !l.nonScaling &&
              stroke !== styling(l.node).fill) {
            halo = queueMask(l,box(ink.x-l.line,ink.y-l.line,ink.w+2*l.line,ink.h+2*l.line),true);
          }
        }
        if (!glyph) continue;
        const pad = Math.max(x,y)*1.5;
        const left = Math.max(ink.x,span.x-pad), right = Math.min(ink.r,span.r+pad);
        const top = Math.max(ink.y,span.y-pad), bottom = Math.min(ink.b,span.b+pad);
        checks.push(() => {
          if (reported || !glyph.has) return;
          const step = ink.h/80;
          const cols = Math.min(1600,Math.ceil((right-left)/step));
          const rows = Math.ceil((bottom-top)/step);
          for (let j=0; j<rows; j++) for (let i=0; i<cols; i++) {
            const local = new DOMPoint(left+(i+.5)*(right-left)/cols,top+(j+.5)*(bottom-top)/rows);
            if (!glyph.has(local)) continue;
            const p = pos(l.m,local.x,local.y);
            if (!l.fx.visibleAt(p) || !trace.paint(p,"isPointInStroke")) continue;
            if (trace.index < l.index) {
              if (halo?.has?.(local)) continue;
              if (backings.some(back => back.index > trace.index && back.index < l.index &&
                  !back.fx.unsupported && back.fill >= .85 && near(back.bounds,p) &&
                  back.paint(p,"isPointInFill"))) continue;
            }
            if (back && trace.index < back.index && back.fx.visibleAt(p) &&
                pdfInk(back).has(pos(back.inv,p.x,p.y))) continue;
            hit("stroke-through-label",svgIndex,l.index,{stroke:trace.index});
            reported = true;
            return;
          }
        });
      }
      report.labelsChecked++;
    }
  }
  if (root?.querySelector("canvas")) report.limitations.push("canvas chart geometry cannot be recovered");
  return {prepareMasks,readMasks,dispose: () => atlas?.remove(),finish() {
    for (const check of checks) check();
    report.labelStrokePairs = candidates;
    report.status = report.findings.length ? "fail" :
      report.pointCount || report.labelsChecked ? "screened" : "not-detected";
    if (report.gaps.length && report.status !== "fail") report.status = "partial";
    return report;
  }};
}
