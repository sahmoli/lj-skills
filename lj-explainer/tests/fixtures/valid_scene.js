window.__EX_COMPUTE_STATE__ = (u, curParams) => {
  const idx = ExStage.clamp(Math.floor(u), 0, Math.max(0, (manifest.beats || []).length - 1));
  const p = ExStage.clamp01(u - idx);
  return { beatIndex: idx, p, u, threshold: Number(curParams.threshold ?? 1.8) };
};

window.__EX_RENDER_STAGE__ = (state, lr, stage) => {
  Object.values(lr).forEach((n) => { n.textContent = ""; });
  const beat = (manifest.beats || [])[state.beatIndex] || { title: "" };
  const t = stage.el("text", { x: 80, y: 72, "font-size": 34, fill: "#1F1D1A", "data-beat-owner": state.beatIndex }, lr.titles);
  t.textContent = beat.title;

  const axis = stage.domainAxisStage(lr.entities, {
    x: 150, y: 160, w: 860, h: 520,
    xDomain: [0, 4], yDomain: [0, 50],
    xLabel: "Resource supply (mg/L)", yLabel: "Individuals per tank",
    entityId: "axis-stage"
  });

  const prog = state.beatIndex === 0 ? stage.phase(state.p, 0.12, 0.78) : 1;
  stage.dataSeries(lr.entities, axis, {
    entityId: "response-series",
    points: [[0.8, 12], [1.4, 18], [1.8, 28], [2.6, 38], [3.6, 44]],
    progress: prog,
    color: "#0072B2"
  });

  const tx = axis.sx(state.threshold);
  stage.el("line", { x1: tx, y1: 160, x2: tx, y2: 680, stroke: "#D55E00", "stroke-width": 2.5, "stroke-dasharray": "8 6" }, lr.entities);

  const cohortVal = state.beatIndex === 0 ? 4.4 : stage.lerp(4.4, 1.8, stage.phase(state.p, 0.15, 0.75));
  stage.dotCohort(lr.entities, {
    x: 1090, y: 260, value: cohortVal, cols: 5, size: 38, gap: 12,
    color: "#009E73", entityId: "unit-cohort", label: "Cohort (×10)"
  });

  axis.attachAnnotationToDomain(lr.annotations, state.threshold, 28, "Threshold", {
    entityId: "threshold-note", dx: -36, dy: -64, color: "#9E4A24"
  });
};
