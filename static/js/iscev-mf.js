/* Static geometry preview only. No stimulus sequence, photometric calibration
   or response equalisation. ISCEV mfERG 2021, Fig. 1 and "Stimulus pattern":
   https://doi.org/10.1007/s10633-020-09812-w */
(function () {
  "use strict";

  const rows = {
    61: [5, 6, 7, 8, 9, 8, 7, 6, 5],
    103: [6, 9, 10, 11, 10, 11, 10, 11, 10, 9, 6],
  };
  // Integer lattice coordinates make adjacent cells use identical corners.
  const offsets = [[0, -2], [1, -1], [1, 1], [0, 2], [-1, 1], [-1, -1]];

  function vertex(i, j) {
    const x = i / 2, y = j / (2 * Math.sqrt(3));
    // Illustrative radial expansion, not a scaling law specified by ISCEV.
    // Warp the shared corners, not the individual centres or radii.
    const factor = 1 + 0.16 * Math.hypot(x, y);
    return { x: x * factor, y: y * factor };
  }

  // Pitches and drawing dimensions must refer to the same pixel grid.
  // widthPx/heightPx describe the requested field, even for a reduced preview.
  function layout({ count, fieldDeg, distanceMm, mmPerPx, mmPerPxY = mmPerPx, width, height } = {}) {
    if (count !== 61 && count !== 103) {
      throw new RangeError("mfERG 배열은 61개 또는 103개를 선택하세요.");
    }
    if (!Number.isFinite(fieldDeg) || fieldDeg < 40 || fieldDeg > 50) {
      throw new RangeError("mfERG 가로 시야각은 40°에서 50° 사이로 설정하세요.");
    }
    const positive = v => Number.isFinite(v) && v > 0;
    if (![distanceMm, mmPerPx, mmPerPxY, width, height].every(positive)) {
      throw new RangeError("검사 거리와 화면 크기, 픽셀당 길이를 확인하세요.");
    }

    const lengths = rows[count];
    const cells = [];
    let halfW = 0, halfH = 0;
    lengths.forEach((n, row) => {
      const j = 3 * (row - (lengths.length - 1) / 2);
      for (let col = 0; col < n; col++) {
        const i = 2 * col - (n - 1);
        const vertices = offsets.map(([dx, dy]) => vertex(i + dx, j + dy));
        for (const p of vertices) {
          halfW = Math.max(halfW, Math.abs(p.x));
          halfH = Math.max(halfH, Math.abs(p.y));
        }
        cells.push({ vertices, light: (row + col) % 2 === 0 });
      }
    });

    // 2021 mfERG "Size": 20–25° from central fixation to each side.
    const aspect = halfH / halfW * (mmPerPx / mmPerPxY);
    const diameterPerMm = 2 * Math.tan(fieldDeg * Math.PI / 360) / mmPerPx;
    const widthPx = distanceMm * diameterPerMm, heightPx = widthPx * aspect;
    const maxDistanceMm = Math.min(width, height / aspect) / diameterPerMm;
    if (![widthPx, heightPx, maxDistanceMm].every(positive)) {
      throw new RangeError("표시할 수 없는 화면 치수입니다.");
    }
    const scale = Math.min(1, maxDistanceMm / distanceMm);
    const unitX = scale * widthPx / (2 * halfW);
    const unitY = scale * heightPx / (2 * halfH);
    for (const cell of cells) {
      for (const p of cell.vertices) {
        p.x = width / 2 + unitX * p.x;
        p.y = height / 2 + unitY * p.y;
      }
    }
    return {
      count, fieldDeg, width, height, widthPx, heightPx, maxDistanceMm,
      fits: scale === 1, scale, cells, fixationRadius: Math.min(unitX, unitY) * 0.08,
    };
  }

  function draw(ctx, view) {
    const { width, height, cells, fixationRadius } = view;
    ctx.save();
    ctx.fillStyle = "#808080"; // illustrative surround, not measured mean luminance
    ctx.fillRect(0, 0, width, height);
    ctx.strokeStyle = "#777";
    ctx.lineWidth = Math.min(1, fixationRadius / 2);
    for (const { vertices, light } of cells) {
      ctx.beginPath();
      ctx.moveTo(vertices[0].x, vertices[0].y);
      for (let i = 1; i < vertices.length; i++) ctx.lineTo(vertices[i].x, vertices[i].y);
      ctx.closePath();
      ctx.fillStyle = light ? "#fff" : "#000";
      ctx.fill();
      ctx.stroke(); // make the boundaries between like-coloured cells visible
    }
    ctx.beginPath();
    ctx.arc(width / 2, height / 2, fixationRadius, 0, 2 * Math.PI);
    ctx.fillStyle = "#ed183e";
    ctx.fill();
    ctx.restore();
  }

  globalThis.IscevMf = { layout, draw };
  if (typeof module !== "undefined" && module.exports) module.exports = globalThis.IscevMf;
})();
