const test = require("node:test");
const assert = require("node:assert/strict");
const mf = require("../static/js/iscev-mf.js");

const options = {
  count: 61, fieldDeg: 50, distanceMm: 350,
  width: 2560, height: 1440, mmPerPx: 597.7 / 2560,
};
const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-8, `${a} != ${b}`);

for (const count of [61, 103]) {
  test(`${count} contiguous hexagons share exact edges and grow towards the periphery`, () => {
    const { cells, width, height, fixationRadius } = mf.layout({ ...options, count });
    assert.equal(cells.length, count);
    const edges = new Map();
    const sizes = cells.map(({ vertices }, index) => {
      assert.equal(vertices.length, 6);
      let area = 0, x = 0, y = 0;
      vertices.forEach((v, i) => {
        const w = vertices[(i + 1) % 6];
        const opposite = cells[count - 1 - index].vertices[(i + 3) % 6];
        near(v.x + opposite.x, width);
        near(v.y + opposite.y, height);
        area += (v.x * w.y - v.y * w.x) / 2;
        x += v.x / 6;
        y += v.y / 6;
        const key = [JSON.stringify(v), JSON.stringify(w)].sort().join("/");
        edges.set(key, (edges.get(key) || 0) + 1);
      });
      return { area, radius: Math.hypot(x - width / 2, y - height / 2) };
    }).sort((a, b) => a.radius - b.radius);
    const uses = [...edges.values()];
    assert.ok(uses.every(n => n === 1 || n === 2));
    assert.equal(uses.filter(n => n === 2).length, count === 61 ? 156 : 272);
    near(sizes[0].radius, 0);
    assert.ok(fixationRadius > 0 && Math.PI * fixationRadius ** 2 < sizes[0].area * 0.05);
    for (let i = 1; i < count; i++) {
      if (sizes[i].radius - sizes[i - 1].radius > 1e-8) {
        assert.ok(sizes[i].area > sizes[i - 1].area);
      }
    }
  });

  test(`${count} horizontal span matches eye distance and pixel pitch at both field limits`, () => {
    for (const fieldDeg of [40, 50]) {
      const view = mf.layout({ ...options, count, fieldDeg });
      const x = view.cells.flatMap(c => c.vertices.map(p => p.x));
      const widthMm = (Math.max(...x) - Math.min(...x)) * options.mmPerPx;
      near(2 * Math.atan(widthMm / (2 * options.distanceMm)) * 180 / Math.PI, fieldDeg);
      assert.equal(view.fits, true);
      assert.equal(view.scale, 1);
    }
  });

  test(`${count} flags a reduced preview and reports the limiting viewing distance`, () => {
    for (const width of [600, 2560]) {
      const input = { ...options, count, width, distanceMm: 1000 };
      const view = mf.layout(input);
      assert.equal(view.fits, false);
      assert.ok(view.scale > 0 && view.scale < 1);
      near(view.scale * input.distanceMm, view.maxDistanceMm);
      for (const { x, y } of view.cells.flatMap(c => c.vertices)) {
        assert.ok(x >= -1e-8 && x <= width + 1e-8);
        assert.ok(y >= -1e-8 && y <= input.height + 1e-8);
      }
      const fit = mf.layout({ ...input, distanceMm: view.maxDistanceMm });
      assert.equal(fit.fits, true);
      near(fit.widthPx, view.scale * view.widthPx);
      near(fit.heightPx, view.scale * view.heightPx);
    }
  });
}

test("measured vertical pitch keeps the physical dimensions unchanged", () => {
  const same = mf.layout(options);
  const taller = mf.layout({ ...options, mmPerPxY: options.mmPerPx * 1.25 });
  near(taller.widthPx, same.widthPx);
  near(taller.heightPx * 1.25, same.heightPx);
  near(taller.maxDistanceMm, same.maxDistanceMm * 1.25);
});

test("bad element counts, angular ranges and invalid calibration are rejected", () => {
  for (const [key, values] of Object.entries({
    count: [37, 91, "61", 127], fieldDeg: [39.99, 50.01, NaN, undefined],
    width: [0, -1, NaN], height: [0, Infinity], distanceMm: [0, -1, "350"],
    mmPerPx: [0, -1, null, NaN, Number.MIN_VALUE], mmPerPxY: [0, -1, NaN],
  })) {
    for (const value of values) {
      assert.throws(() => mf.layout({ ...options, [key]: value }), RangeError);
    }
  }
});
