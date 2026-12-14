// node --test tests/test_iscev_pattern.js
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const {plan, reversalIndex, photometry, isWhite} = require("../static/js/iscev-pattern.js");

// A measured active area approximately 27 inches across, viewed from 1 m.
const screen = {widthMm: 596, heightMm: 335.25, widthPx: 2560, heightPx: 1440, distanceMm: 1000};
const vep = {...screen, kind: "vep_pr", checkDeg: 1, fieldDeg: 15, reversalRps: 2};
const perg = {...screen, kind: "perg", checkDeg: 0.8, fieldDeg: 15, reversalRps: 4};
const angle = (mm, distance) => Math.atan(mm / distance) * 180 / Math.PI;
const close = (actual, expected, tolerance = 1e-9) =>
  assert.ok(Math.abs(actual - expected) < tolerance, `${actual} vs ${expected}`);

function checkGrid(p, s) {
  const {widthPx, heightPx, widthMm, heightMm, distanceMm} = s;
  for (const key of ["cols", "rows", "checkWidth", "checkHeight", "x", "y", "width", "height"])
    assert.ok(Number.isInteger(p[key]), key);
  assert.equal(p.cols % 2, 0);
  assert.equal(p.rows % 2, 0);
  assert.equal(p.width, p.cols * p.checkWidth);
  assert.equal(p.height, p.rows * p.checkHeight);
  assert.ok(p.x >= 0 && p.y >= 0 && p.x + p.width <= widthPx && p.y + p.height <= heightPx);
  assert.equal(p.centerX, p.x + p.cols / 2 * p.checkWidth);
  assert.equal(p.centerY, p.y + p.rows / 2 * p.checkHeight);
  close(p.centerX, widthPx / 2, 0.51);
  close(p.centerY, heightPx / 2, 0.51);
  close(p.checkDegX, angle(widthMm * p.checkWidth / widthPx, distanceMm));
  close(p.checkDegY, angle(heightMm * p.checkHeight / heightPx, distanceMm));
  close(p.fieldDegX, angle(widthMm * p.width / widthPx, distanceMm));
  close(p.fieldDegY, angle(heightMm * p.height / heightPx, distanceMm));
  close(p.fieldDeg, (p.fieldDegX + p.fieldDegY) / 2);
  assert.ok(p.fieldDeg >= 12 && p.fieldDeg <= 18);
  assert.ok(p.aspect >= 1 - 1e-10 && p.aspect <= 4 / 3);
  assert.ok(Math.abs(p.checkAspect - 1) <= (s.kind === "perg" ? 0.05 : 0.01));
}

test("nominal VEP and PERG targets fit a 27-inch QHD display with exact square checks", () => {
  for (const settings of [vep, {...vep, checkDeg: 0.25}, perg]) {
    const p = plan(settings);
    checkGrid(p, settings);
    assert.equal(p.checkWidth, p.checkHeight);
    assert.equal(p.cols, p.rows);
    close(p.checkDegX, settings.checkDeg, 0.03);
    close(p.fieldDeg, 15, 0.4);
  }
});

test("four corners at fixation, equal colours in each row and exactly inverted next phase", () => {
  const p = plan(vep);
  for (let r = 0; r < p.rows; r++) {
    let white = 0;
    for (let c = 0; c < p.cols; c++) {
      white += isWhite(c, r, 0);
      assert.notEqual(isWhite(c, r, 0), isWhite(c, r, 1));
      assert.notEqual(isWhite(c, r, 0), isWhite(c + 1, r, 0));
      assert.notEqual(isWhite(c, r, 0), isWhite(c, r + 1, 0));
    }
    assert.equal(white, p.cols / 2);
  }
});

test("borderline check, field and reversal settings stay inside the selected protocol", () => {
  for (const [base, checkRange, rates] of [
    [vep, [0.8, 1.2], [1.8, 2.2]], [vep, [0.2, 0.3], [1.8, 2.2]], [perg, [0.6, 1], [3, 5]]
  ]) {
    for (const checkDeg of checkRange) {
      for (const fieldDeg of [12, 18]) {
        const settings = {...base, checkDeg, fieldDeg, checkRange, reversalRps: rates[+(fieldDeg === 18)]};
        const p = plan(settings);
        checkGrid(p, settings);
        assert.ok(p.checkDegX >= checkRange[0] && p.checkDegX <= checkRange[1]);
        close(p.fieldDeg, fieldDeg, 1.6);
      }
    }
  }
});

test("independent pixel pitches, odd screen edges and physically measured angles", () => {
  const settings = {...vep, widthMm: 598, heightMm: 336, widthPx: 1921, heightPx: 1201};
  const p = plan(settings);
  checkGrid(p, settings);
  assert.notEqual(p.checkWidth, p.checkHeight);
  const narrowPitch = {...vep, widthMm: 597, heightMm: 336, checkDeg: 0.25};
  const q = plan(narrowPitch);
  checkGrid(q, narrowPitch);
  assert.equal(q.cols, q.rows + 2);
  assert.ok(plan({...vep, distanceMm: 650}).width < plan(vep).width);
});

test("invalid or physically impossible targets do not produce a fallback pattern", () => {
  for (const override of [
    {kind: "vep_flash"}, {widthMm: ""}, {widthPx: 100.1}, {heightPx: 0},
    {distanceMm: 0}, {distanceMm: Infinity}, {heightMm: NaN}, {checkDeg: 0.31},
    {checkDeg: 0.25, checkRange: [0.8, 1.2]}, {checkDeg: null}, {checkDeg: 1.21},
    {fieldDeg: 11.99}, {fieldDeg: 18.01}, {reversalRps: 2.21}, {reversalRps: "2"},
    {distanceMm: 3000}, {widthPx: 20, heightPx: 20}, {...perg, reversalRps: 2},
    {...perg, checkDeg: 0.59}, {...perg, checkDeg: 1.01}
  ]) assert.throws(() => plan({...vep, ...override}), RangeError);
});

const measured = {kind: "vep_pr", white: 99, black: 1, peripheralWhite: 95, peripheralBlack: 1};
test("measured Michelson contrast and variation use centre and peripheral means", () => {
  assert.deepEqual(photometry(measured), {
    mean: 50, contrastPct: 98, peripheralMean: 48, variationPct: 4, ok: true, errors: []
  });
  assert.ok(photometry({...measured, white: 90, black: 10}).ok);
  assert.ok(photometry({...measured, white: 80, black: 0}).ok);
  assert.ok(photometry({...measured, white: 120, black: 0}).ok);
  for (const override of [
    {white: 79.9}, {white: 120}, {white: 89, black: 11}, {white: undefined},
    {white: NaN}, {black: ""}, {black: -1}, {black: null}, {peripheralBlack: null},
    {peripheralWhite: 69}, {peripheralWhite: 129}
  ]) assert.equal(photometry({...measured, ...override}).ok, false);
  assert.equal(photometry({kind: "vep_pr"}).mean, null);
  assert.equal(photometry({kind: "vep_pr", white: 90, black: 10}).ok, false);
});

test("PERG requires white strictly greater than 80 and does not impose the VEP upper bound", () => {
  assert.equal(photometry({kind: "perg", white: 80, black: 0}).ok, false);
  assert.ok(photometry({kind: "perg", white: 80.1, black: 0}).ok);
  assert.ok(photometry({kind: "perg", white: 150, black: 5}).ok);
});

test("rps counts reversals from onset even after delayed frames", () => {
  assert.equal(reversalIndex(499.99, 2), 0);
  assert.equal(reversalIndex(500, 2), 1);
  assert.equal(reversalIndex(1000, 2), 2);
  assert.equal(reversalIndex(1761, 4), 7);
  assert.equal(reversalIndex(2000, 4), 8);
  for (const rate of [1.8, 2.2, 3, 4, 5]) {
    for (let k = 0; k < 100; k++) assert.equal(reversalIndex(k * 1000 / rate, rate), k);
  }
  assert.throws(() => reversalIndex(-1, 2), RangeError);
  assert.throws(() => reversalIndex(1, NaN), RangeError);
});
