/* Physical checkerboard geometry for ISCEV transient PERG 2024 and
   pattern-reversal VEP 2025. No CSS pixels, browser DPI or RGB luminance
   assumptions. widthPx × heightPx must map to the measured active surface. */
(function (root) {
  "use strict";

  const RAD = Math.PI / 180;
  const eps = 1e-10; // floating point noise at inclusive endpoints only
  const inRange = (v, lo, hi) => v >= lo - eps && v <= hi + eps;
  const positive = v => Number.isFinite(v) && v > 0;
  const ratio = (x, y) => Math.abs(x / y - 1) <= Number.EPSILON * 4 ? 1 : x / y;

  function plan({kind, checkDeg, fieldDeg, reversalRps, widthMm, heightMm,
                 widthPx, heightPx, distanceMm, checkRange} = {}) {
    if (kind !== "vep_pr" && kind !== "perg")
      throw new RangeError("패턴 반전 VEP 또는 일과성 PERG를 선택하세요.");
    if (![widthMm, heightMm, distanceMm].every(positive))
      throw new RangeError("실제 표시 영역의 가로·세로와 눈에서 화면 중앙까지의 거리를 mm 단위로 입력하세요.");
    // Bound the per-input search for a single display, including while a
    // resolution is being typed. This is a software limit, not an ISCEV one.
    if (![widthPx, heightPx].every(n => Number.isInteger(n) && n > 0 && n <= 65535))
      throw new RangeError("전체 표시 영역의 기본 해상도를 1~65,535 사이의 정수 픽셀로 입력하세요.");
    if (!Number.isFinite(fieldDeg) || fieldDeg < 12 || fieldDeg > 18)
      throw new RangeError("자극장 평균 시각은 12~18° 범위로 입력하세요.");

    const vep = kind === "vep_pr";
    const [slow, fast] = vep ? [1.8, 2.2] : [3, 5];
    if (!Number.isFinite(reversalRps) || reversalRps < slow || reversalRps > fast)
      throw new RangeError(`초당 반전 횟수는 ${slow}~${fast} rps 범위로 입력하세요.`);
    const [min, max] = vep ? (checkDeg < 0.5 ? [0.2, 0.3] : [0.8, 1.2]) : [0.6, 1];
    if (!Number.isFinite(checkDeg) || checkDeg < min || checkDeg > max)
      throw new RangeError(vep ? "VEP 체크 한 변은 0.2~0.3° 또는 0.8~1.2°로 입력하세요."
                               : "PERG 체크 한 변은 0.6~1.0°로 입력하세요.");
    if (checkRange !== undefined && (!Array.isArray(checkRange) ||
        checkRange.length !== 2 || checkRange[0] !== min || checkRange[1] !== max))
      throw new RangeError("선택한 검사 단계의 체크 크기 범위와 일치하지 않습니다.");

    // ISCEV calibration guidelines 2023, Appendix 3: atan(size / distance),
    // applied separately to both axes after integer quantisation.
    const angle = mm => Math.atan(mm / distanceMm) / RAD;
    const pitchX = widthMm / widthPx, pitchY = heightMm / heightPx;
    const minMm = distanceMm * Math.tan(min * RAD);
    const maxMm = distanceMm * Math.tan(max * RAD);
    const hMin = Math.max(1, Math.ceil(minMm / pitchY - eps));
    const hMax = Math.min(Math.floor(heightPx / 2), Math.floor(maxMm / pitchY + eps));
    if (![pitchX, pitchY, minMm, maxMm].every(positive))
      throw new RangeError("화면 치수와 검사 거리의 단위 및 입력 범위를 확인하세요.");
    // PERG allows ±5%. VEP specifies square checks without a numerical
    // tolerance. Limit pixel-rounding error to 1% as a local design guard.
    const squareTolerance = vep ? 0.01 : 0.05;

    // Prefer a square field. If the two physical pitches differ, one extra
    // pair of columns can keep W/H >= 1 without stretching the checks.
    for (const extra of [0, 2]) {
      let best = null, cost = Infinity;
      for (let ch = hMin; ch <= hMax; ch++) {
        const mmY = ch * pitchY, checkDegY = angle(mmY);
        const ideal = mmY / pitchX;
        for (const cw of new Set([Math.floor(ideal), Math.ceil(ideal)])) {
          if (cw < 1 || cw > widthPx / 2) continue;
          const mmX = cw * pitchX, checkDegX = angle(mmX);
          const checkAspect = ratio(mmX, mmY);
          if (!inRange(checkAspect, 1 - squareTolerance, 1 + squareTolerance) ||
              !inRange(checkDegX, min, max) || !inRange(checkDegY, min, max)) continue;
          for (let rows = 2; rows * ch <= heightPx; rows += 2) {
            const cols = rows + extra;
            const width = cols * cw, height = rows * ch;
            if (width > widthPx) break;
            const fieldDegX = angle(cols * mmX), fieldDegY = angle(rows * mmY);
            const mean = (fieldDegX + fieldDegY) / 2;
            if (mean > 18 + eps) break;
            const aspect = ratio(cols * mmX, rows * mmY);
            if (mean < 12 - eps || !inRange(aspect, 1, 4 / 3)) continue;
            // Minimise relative deviations from both requested angles, with
            // a preference for physically square checks within each grid.
            const score = ((checkDegX / checkDeg - 1) ** 2 + (checkDegY / checkDeg - 1) ** 2) / 2
                        + (mean / fieldDeg - 1) ** 2 + (checkAspect - 1) ** 2;
            if (score >= cost) continue;
            cost = score;
            const centerX = Math.floor(widthPx / 2), centerY = Math.floor(heightPx / 2);
            best = {
              kind, reversalRps, cols, rows, checkWidth: cw, checkHeight: ch,
              centerX, centerY, x: centerX - width / 2, y: centerY - height / 2,
              width, height, checkDegX, checkDegY, checkAspect, aspect,
              fieldDegX, fieldDegY, fieldDeg: mean,
              checkMmX: mmX, checkMmY: mmY, fieldMmX: cols * mmX, fieldMmY: rows * mmY
            };
          }
        }
      }
      if (best) return best;
    }
    throw new RangeError("현재 화면과 거리에서 규격에 맞는 온전한 짝수 체크판을 만들 수 없습니다. 표시 영역·기본 해상도·검사 거리를 확인하세요.");
  }

  // Inputs are measured photopic luminances in cd/m². These static checks
  // cannot establish absence of transients during a physical reversal.
  function photometry({kind, white, black, peripheralWhite, peripheralBlack} = {}) {
    const errors = [];
    const vep = kind === "vep_pr";
    if (!vep && kind !== "perg") errors.push("검사 종류를 선택하세요.");
    const validPair = (w, b) => positive(w) && Number.isFinite(b) && b >= 0 && w > b
                                && Number.isFinite(w + b);
    let mean = null, contrastPct = null, peripheralMean = null, variationPct = null;
    if (validPair(white, black)) {
      mean = (white + black) / 2;
      contrastPct = 100 * ((white - black) / (white + black));
      if (vep ? white < 80 : white <= 80)
        errors.push(`흰 칸 휘도는 80 cd/m² ${vep ? "이상" : "초과"}이어야 합니다.`);
      if (vep && (mean < 40 || mean > 60)) errors.push("VEP 평균 휘도는 40~60 cd/m²여야 합니다.");
      if (!vep && mean <= 40) errors.push("PERG 평균 휘도는 40 cd/m²를 초과해야 합니다.");
      if (contrastPct < 80) errors.push("미켈슨 대비는 80% 이상이어야 합니다.");
    } else {
      errors.push("중앙 흰 칸과 검은 칸의 휘도 실측값을 입력하세요. 흰 칸이 더 밝아야 합니다.");
    }
    if (validPair(peripheralWhite, peripheralBlack)) {
      peripheralMean = (peripheralWhite + peripheralBlack) / 2;
      if (mean !== null) {
        variationPct = 100 * (Math.abs(peripheralMean - mean) / mean);
        if (vep && variationPct >= 30) errors.push("VEP 중심 대비 주변 평균 휘도 차이는 30% 미만이어야 합니다.");
      }
    } else if (vep || peripheralWhite != null || peripheralBlack != null) {
      errors.push("주변 흰 칸과 검은 칸의 휘도 실측값을 입력하세요. 흰 칸이 더 밝아야 합니다.");
    }
    return {mean, contrastPct, peripheralMean, variationPct, ok: errors.length === 0, errors};
  }

  function reversalIndex(elapsedMs, reversalRps) {
    if (!Number.isFinite(elapsedMs) || elapsedMs < 0 || !positive(reversalRps))
      throw new RangeError("경과 시간과 초당 반전 횟수를 확인하세요.");
    // Evaluate from onset each frame. A late frame cannot shift subsequent
    // reversals. Allow for roundoff when rps is nonintegral (e.g. 2.2).
    const reversals = elapsedMs * reversalRps / 1000;
    return Math.floor(reversals + Number.EPSILON * reversals);
  }

  function isWhite(col, row, index) {
    return ((col + row + index) & 1) === 0;
  }

  const api = {plan, photometry, reversalIndex, isWhite};
  root.IscevPattern = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
