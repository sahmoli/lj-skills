// Deliberately violates anti-slop rules for regression testing
const styleHack = "text-shadow: 0 0 4px #fff; backdrop-filter: blur(8px);";
const fakeUrl = "https://cdn.example.com/script.js";
const badWave = Math.sin(1.2);
window.__EX_COMPUTE_STATE__ = (u) => ({ beatIndex: Math.floor(u), p: u - Math.floor(u), u });
window.__EX_RENDER_STAGE__ = (state, lr, stage) => {
  Object.values(lr).forEach((n) => { n.textContent = ""; });
  const id = state.beatIndex === 0 ? "card-1" : "card-2";
  stage.el("rect", { x: 200, y: 200, width: 300, height: 150, fill: "#FFFFFF", "data-entity": id }, lr.entities);
  const t = stage.el("text", { x: 220, y: 260, "font-size": 14, fill: "#E5E5E5", "data-beat-owner": state.beatIndex }, lr.titles);
  t.textContent = "44 · 86";
};
