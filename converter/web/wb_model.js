// Recovered IslZWBCalc and LUMIX Lab 3.1.0 WB controls for S5M2.
// Calibration values mirror raw_developer/wb-calibration.json.
export const BLACKBODY_TABLE = [
    [0.0, 0.180046, 0.263577, -4.09562],
    [10.0, 0.180638, 0.265948, -3.9133],
    [20.0, 0.181309, 0.268506, -3.71055],
    [30.0, 0.182067, 0.271236, -3.49513],
    [40.0, 0.182919, 0.274118, -3.2742],
    [50.0, 0.183872, 0.277131, -3.05386],
    [60.0, 0.184932, 0.280251, -2.8389],
    [70.0, 0.186103, 0.283452, -2.63279],
    [80.0, 0.187389, 0.286709, -2.43778],
    [90.0, 0.188792, 0.289997, -2.25517],
    [100.0, 0.190312, 0.293293, -2.08544],
    [110.0, 0.191949, 0.296575, -1.92856],
    [120.0, 0.193701, 0.299825, -1.78409],
    [130.0, 0.195566, 0.303025, -1.65136],
    [140.0, 0.19754, 0.306162, -1.52956],
    [150.0, 0.199619, 0.309223, -1.41784],
    [160.0, 0.201799, 0.312199, -1.31534],
    [170.0, 0.204074, 0.315083, -1.22121],
    [180.0, 0.20644, 0.317868, -1.13468],
    [190.0, 0.208891, 0.32055, -1.05503],
    [200.0, 0.211423, 0.323126, -0.981592],
    [210.0, 0.21403, 0.325595, -0.913771],
    [220.0, 0.216706, 0.327956, -0.851035],
    [230.0, 0.219449, 0.330208, -0.792904],
    [240.0, 0.222251, 0.332354, -0.739154],
    [250.0, 0.22511, 0.334393, -0.688801],
    [260.0, 0.22802, 0.336329, -0.642113],
    [270.0, 0.230978, 0.338163, -0.598586],
    [280.0, 0.233979, 0.339897, -0.557953],
    [290.0, 0.23702, 0.341536, -0.519975],
    [300.0, 0.240097, 0.34308, -0.484439],
    [310.0, 0.243206, 0.344534, -0.451151],
    [320.0, 0.246345, 0.345901, -0.419941],
    [330.0, 0.249511, 0.347183, -0.390652],
    [340.0, 0.252699, 0.348384, -0.363145],
    [350.0, 0.255909, 0.349508, -0.337292],
    [360.0, 0.259136, 0.350557, -0.312978],
    [370.0, 0.262379, 0.351534, -0.290097],
    [380.0, 0.265635, 0.352443, -0.268554],
    [390.0, 0.268902, 0.353287, -0.248261],
    [400.0, 0.272179, 0.354069, -0.229137],
    [410.0, 0.275462, 0.354791, -0.211108],
    [420.0, 0.27875, 0.355457, -0.194104],
    [430.0, 0.282042, 0.35607, -0.178063],
    [440.0, 0.285335, 0.356631, -0.162926],
    [450.0, 0.288629, 0.357144, -0.148638],
    [460.0, 0.291922, 0.357611, -0.135149],
    [470.0, 0.295211, 0.358034, -0.122412],
    [480.0, 0.298497, 0.358417, -0.110382],
    [490.0, 0.301778, 0.35876, -0.099019],
    [500.0, 0.305053, 0.359066, -0.088284],
    [510.0, 0.308318, 0.359338, -0.078141],
    [520.0, 0.311578, 0.359577, -0.068557],
    [530.0, 0.314828, 0.359785, -0.059499],
    [540.0, 0.318068, 0.359964, -0.050939],
    [550.0, 0.321297, 0.360115, -0.042848],
    [560.0, 0.324514, 0.36024, -0.0352],
    [570.0, 0.327718, 0.360342, -0.02797],
    [580.0, 0.330909, 0.36042, -0.021135],
    [590.0, 0.334087, 0.360477, -0.014673],
    [600.0, 0.33725, 0.360513, -0.008564],
    [610.0, 0.340397, 0.360531, -0.002787],
    [620.0, 0.34353, 0.360531, 0.002674],
    [630.0, 0.346646, 0.360515, 0.007839],
    [640.0, 0.349746, 0.360483, 0.012722],
];
export const MIRED_STEP = 10.0;
export const SRGB_PRIMARIES = [[0.64, 0.33], [0.3, 0.6], [0.15, 0.06]];
export const SRGB_WHITE_POINT = [0.3127, 0.329];
export const S5M2_MATRIX = [[1.525752, -0.188719, -0.003695], [-0.23408, 1.677195, -0.447987], [-0.291672, -0.488476, 1.451683]];
export const S5M2_ANCHOR_TARGETS = {"9": [5350.0, 0.004], "10": [6300.0, 0.0], "11": [6700.0, 0.003], "3": [3300.0, 0.008]};
export const S5M2_DEFAULT_ANCHOR_LEVELS = {"9": [530, 256, 417], "10": [561, 256, 393], "11": [591, 256, 375], "3": [369, 256, 634]};

const ANCHOR_IDS = [9, 10, 11, 3];
export const DEFAULT_S5M2_ANCHORS = Object.freeze(Object.fromEntries(ANCHOR_IDS.map(id => {
    const [r, g, b] = S5M2_DEFAULT_ANCHOR_LEVELS[id];
    return [id, Object.freeze([r / g, b / g])];
})));
export const DEFAULT_S5M2_AS_SHOT_WB = DEFAULT_S5M2_ANCHORS[9];


function boundedNumber(name, value, lo, hi) {
    if (!Number.isFinite(value) || value < lo || value > hi) {
        throw new RangeError(`${name} must be a finite number within [${lo}, ${hi}]`);
    }
    return value;
}

function positive(value) {
    return Number.isFinite(value) && value > 0;
}

function packAnchors(anchors, defaultPacked) {
    if (Array.isArray(anchors) && anchors.length === 8 && anchors.every(positive)) return anchors;
    if (anchors && !Array.isArray(anchors)) {
        const pairs = ANCHOR_IDS.map(id => anchors[id]);
        if (pairs.every(pair => Array.isArray(pair) && pair.length === 2 && pair.every(positive))) {
            return pairs.flat();
        }
    }
    return defaultPacked;
}

function polylineEval(points, x) {
    let i = 0, end = points.length - 1;
    if (x >= points[end][0]) i = end - 1;
    else if (x > points[0][0]) {
        while (end - i > 1) {
            const mid = Math.floor((i + end) / 2);
            if (points[mid][0] <= x) i = mid;
            else end = mid;
        }
    }
    const [x0, y0] = points[i], [x1, y1] = points[i + 1];
    return x1 === x0 ? y0 : y0 + (x - x0) * (y1 - y0) / (x1 - x0);
}

function uvToXy(u, v) {
    const d = u - 4 * v + 2;
    if (Math.abs(d) <= 1e-10) throw new RangeError('Singular uv chromaticity');
    return [1.5 * u / d, v / d];
}

function xyToUv(x, y) {
    const d = -2 * x + 12 * y + 3;
    if (Math.abs(d) <= 1e-10) throw new RangeError('Singular xy chromaticity');
    return [4 * x / d, 6 * y / d];
}

function multiply(matrix, x, y, z) {
    return matrix.map(row => row[0] * x + row[1] * y + row[2] * z);
}

function inverse3(matrix) {
    const [[a, b, c], [d, e, f], [g, h, i]] = matrix;
    const inverse = [
        [e * i - f * h, c * h - b * i, b * f - c * e],
        [f * g - d * i, a * i - c * g, c * d - a * f],
        [d * h - e * g, b * g - a * h, a * e - b * d],
    ];
    const det = a * inverse[0][0] + b * inverse[1][0] + c * inverse[2][0];
    return inverse.map(row => row.map(value => value / det));
}

class RGBSpace {
    constructor(primaries, [x, y]) {
        this.matrix = [
            primaries.map(xy => xy[0]),
            primaries.map(xy => xy[1]),
            primaries.map(([a, b]) => 1 - a - b),
        ];
        this.inverse = inverse3(this.matrix);
        this.white = multiply(this.inverse, x, y, 1 - x - y);
        this.whiteScale = this.white.map(value => 3 * value);
    }

    rgbToXy([r, g, b]) {
        const [x, y, z] = multiply(this.matrix, r * this.white[0], g * this.white[1], b * this.white[2]);
        const total = x + y + z;
        if (!Number.isFinite(total) || total === 0) throw new RangeError('Invalid XYZ luminance');
        return [x / total, y / total];
    }

    xyToRgb(x, y) {
        const v = multiply(this.inverse, x, y, 1 - x - y);
        return v.map((value, i) => value / this.whiteScale[i]);
    }
}

function slider(base, value, lo, hi) {
    if (value === 0) return base;
    const span = value > 0 ? Math.max(base, hi) - base : base - Math.min(base, lo);
    const scaled = (base + span * value / 100) * 10000;
    return Math.sign(scaled) * Math.floor(Math.abs(scaled) + 0.5) / 10000;
}

const prepared = new WeakMap();

function prepare(calibration) {
    const table = calibration.blackbody_table;
    const targets = calibration.anchor_targets ?? calibration.s5m2_anchor_targets;
    const matrix = calibration.camera_matrix ?? calibration.s5m2_matrix;
    const levels = calibration.default_anchors ?? calibration.s5m2_default_anchors;
    const defaultPacked = ANCHOR_IDS.flatMap(id => {
        const [r, g, b] = levels[id];
        return [r / g, b / g];
    });
    const uPoly = table.map(([m, u]) => [m, u]);
    const vPoly = table.map(([m, , v]) => [m, v]);
    const normals = table.map(([, , , slope]) => {
        const inv = 1 / slope, length = Math.hypot(inv, 1);
        const sign = inv < 0 ? -1 : 1;
        return [sign / length, sign * inv / length];
    });
    const crossings = table.slice(0, -1).map(([, u, v], i) => {
        const [nx, ny] = normals[i], [nextX, nextY] = normals[i + 1];
        const [, u1, v1] = table[i + 1];
        const det = ny * nextX - nx * nextY;
        const t = (-nextY * (u - u1) + nextX * (v - v1)) / det;
        return [u - nx * t, v - ny * t];
    });

    function miredOrigin(mired) {
        if (!(mired >= 0 && mired <= 640)) throw new RangeError('Mired is outside the blackbody calibration');
        const u = polylineEval(uPoly, mired), v = polylineEval(vPoly, mired);
        const i = Math.min(crossings.length - 1, Math.floor(mired / calibration.mired_step + 1e-10));
        const [cx, cy] = crossings[i];
        const du = u - cx, dv = v - cy;
        return [u, v, du, dv, Math.hypot(du, dv)];
    }

    function uvToMired(u, v) {
        for (let i = 0; i < crossings.length; i++) {
            const [cx, cy] = crossings[i];
            const [m0, u0, v0] = table[i], [m1, u1, v1] = table[i + 1];
            const du = u - cx, dv = v - cy, length = Math.hypot(du, dv);
            const ru = length === 0 ? 0 : du / length, rv = length === 0 ? 0 : dv / length;
            const su = u0 - u1, sv = v0 - v1, sl = Math.hypot(su, sv);
            const sn = su / sl, tn = sv / sl;
            const flip = tn * ru - sn * rv < 0;
            const tu = flip ? -rv : rv, tv = flip ? ru : -ru;
            const denom = sn * tu + tn * tv;
            if (denom === 0) continue;
            const invd = 1 / denom, pu = u - u1, pv = v - v1;
            const t = (tu * invd) * pu + (tv * invd) * pv;
            if (t >= -1e-10 && t <= sl + sl * 1e-10) {
                return [(m1 * (sl - t) + m0 * t) / sl, (sn * invd) * pv - (tn * invd) * pu];
            }
        }
        throw new RangeError('WB chromaticity is outside the blackbody calibration');
    }

    function kelvinToXy(kelvin, dbb) {
        if (!(kelvin > 0)) throw new RangeError('Expected positive Kelvin');
        const [u, v, du, dv, length] = miredOrigin(1e6 / kelvin);
        return length === 0 ? uvToXy(u, v) : uvToXy(u + dbb * du / length, v + dbb * dv / length);
    }

    function xyToKelvin(x, y) {
        const [mired, dbb] = uvToMired(...xyToUv(x, y));
        if (mired <= 0) throw new RangeError('Expected positive mired');
        return [1e6 / mired, dbb];
    }

    const srgb = new RGBSpace(calibration.srgb_primaries, calibration.srgb_white_point);
    const cameraSpace = new RGBSpace(matrix.map(row => srgb.rgbToXy(row)), kelvinToXy(...targets[9]));

    return {defaultPacked, targets, cameraSpace, miredOrigin, xyToKelvin};
}

function calibrationTables(data) {
    if (!prepared.has(data)) prepared.set(data, prepare(data));
    return prepared.get(data);
}

export class LumixWBCalc {
    constructor(calibration, anchors) {
        this.cal = calibrationTables(calibration);
        const packed = packAnchors(anchors, this.cal.defaultPacked);
        this.refR = packed[0];
        this.refB = packed[1];
        this.camToInt = [[0, 0], [640, 640]];
        this.dbbOffset = [[0, 0], [640, 0]];
        for (const [i, id] of ANCHOR_IDS.entries()) {
            const [kCam, dbbCam] = this.cal.targets[id];
            const [kInt, dbbInt] = this.wbToInternal(packed[2 * i], packed[2 * i + 1]);
            const mCam = 1e6 / kCam;
            this.camToInt.push([mCam, 1e6 / kInt]);
            this.dbbOffset.push([mCam, dbbInt - dbbCam]);
        }
        const byX = (a, b) => a[0] - b[0];
        this.camToInt.sort(byX);
        this.dbbOffset.sort(byX);
        this.intToCam = this.camToInt.map(([x, y]) => [y, x]).sort(byX);
    }

    wbToInternal(r, b) {
        return this.cal.xyToKelvin(...this.cal.cameraSpace.rgbToXy([this.refR / r, 1, this.refB / b]));
    }

    wbToKelvin(r, b) {
        if (!positive(r) || !positive(b)) throw new RangeError('Expected finite positive as-shot WB ratios');
        if (this.lastWb?.r === r && this.lastWb.b === b) return this.lastWb.point;
        const [kInt, dbbInt] = this.wbToInternal(r, b);
        const mCam = polylineEval(this.intToCam, 1e6 / kInt);
        const point = [1e6 / mCam, dbbInt - polylineEval(this.dbbOffset, mCam)];
        this.lastWb = {r, b, point};
        return point;
    }

    targetAtKelvin(kelvin) {
        if (this.target?.kelvin === kelvin) return this.target;
        if (!(kelvin > 0)) throw new RangeError('Expected positive Kelvin');
        const mCam = 1e6 / kelvin, mInt = polylineEval(this.camToInt, mCam);
        if (mInt <= 0) throw new RangeError('Expected positive internal mired');
        const offset = polylineEval(this.dbbOffset, mCam);
        const [u, v, du, dv, length] = this.cal.miredOrigin(1e6 / (1e6 / mInt));
        return this.target = {kelvin, offset, u, v, du, dv, length};
    }

    targetWb(dbb, {offset, u, v, du, dv, length}) {
        const d = dbb + offset;
        const u1 = length === 0 ? u : u + d * du / length;
        const v1 = length === 0 ? v : v + d * dv / length;
        const divisor = u1 - 4 * v1 + 2;
        if (Math.abs(divisor) <= 1e-10) return null;
        const [r, g, b] = this.cal.cameraSpace.xyToRgb(1.5 * u1 / divisor, v1 / divisor);
        if (Math.abs(r) <= 1e-10 || Math.abs(b) <= 1e-10) return null;
        const wbR = this.refR * g / r, wbB = this.refB * g / b;
        return wbR >= 0 && wbR <= 99 && wbB >= 0 && wbB <= 99 ? [wbR, wbB] : null;
    }

    kelvinToWb(kelvin, dbb) {
        const wb = this.targetWb(dbb, this.targetAtKelvin(kelvin));
        if (!wb) throw new RangeError('Target WB is outside the calibration bounds');
        return wb;
    }

    dbbMinMax(kelvin, tol = 0.0001) {
        if (!positive(tol)) throw new RangeError('Expected positive DBB tolerance');
        const target = this.targetAtKelvin(kelvin);
        if (target.tol === tol) return target.bounds;
        const lo = -0.05, hi = 0.05, step = (hi - lo) / 10;
        const bound = (start, step) => {
            let good = start;
            while (good >= lo && good <= hi && !this.targetWb(good, target)) good += step;
            if (!(good >= lo && good <= hi)) throw new RangeError('No valid DBB for requested Kelvin');
            if (Math.abs(good - start) > Math.abs(start) * 1e-10) {
                let bad = good - step;
                while (Math.abs(bad - good) > tol) {
                    const mid = (bad + good) / 2;
                    if (mid === bad || mid === good) break;
                    if (this.targetWb(mid, target)) good = mid;
                    else bad = mid;
                }
            }
            return Math.max(lo, Math.min(hi, good));
        };
        target.bounds = [bound(lo, step), bound(hi, -step)];
        target.tol = tol;
        return target.bounds;
    }

    evaluate(asShotWb, {wbTemp = 0, wbTint = 0, wbKelvin = null, wbDbb = null} = {}) {
        validateControls(wbTemp, wbTint, wbKelvin, wbDbb);
        const [asShotR, asShotB] = asShotWb;
        const [asShotKelvin, asShotDbb] = this.wbToKelvin(asShotR, asShotB);
        const k0 = Math.fround(asShotKelvin), d0 = Math.fround(asShotDbb);
        const identity = wbTemp === 0 && wbTint === 0 && wbKelvin === null && wbDbb === null;
        const k = identity ? k0 : wbKelvin ?? Math.max(2000, Math.min(90000, slider(k0, wbTemp, 2000, 9000)));
        const d = identity ? d0 : wbDbb ?? slider(d0, wbTint, -0.05, 0.05);
        const [dbbMin, dbbMax] = this.dbbMinMax(k);
        const targetDbb = identity ? d : Math.max(dbbMin, Math.min(dbbMax, d));
        let wbR = 1, wbB = 1;
        if (!identity) {
            const [r, b] = this.kelvinToWb(k, targetDbb);
            wbR = Math.fround(r / asShotR);
            wbB = Math.fround(b / asShotB);
        }
        return {wbR, wbB, asShotKelvin, asShotDbb, targetKelvin: k, targetDbb, dbbMin, dbbMax};
    }
}

function validateControls(wbTemp, wbTint, wbKelvin, wbDbb) {
    boundedNumber('wb_temp', wbTemp, -100, 100);
    boundedNumber('wb_tint', wbTint, -100, 100);
    if (wbKelvin !== null) boundedNumber('wb_kelvin', wbKelvin, 2000, 90000);
    if (wbDbb !== null) boundedNumber('wb_dbb', wbDbb, -0.05, 0.05);
}

const s5m2Calibration = {
    blackbody_table: BLACKBODY_TABLE, mired_step: MIRED_STEP, srgb_primaries: SRGB_PRIMARIES,
    srgb_white_point: SRGB_WHITE_POINT, camera_matrix: S5M2_MATRIX, anchor_targets: S5M2_ANCHOR_TARGETS,
    default_anchors: S5M2_DEFAULT_ANCHOR_LEVELS,
};

export class S5M2WBCalc extends LumixWBCalc {
    constructor(anchors) { super(s5m2Calibration, anchors); }
}

const models = new Map();
export function registerModelCalibration(modelId, calibration) {
    const tables = calibrationTables(calibration);
    models.set(modelId, {calibration, tables, calculators: new Map(), asShot: tables.defaultPacked.slice(0, 2)});
}
registerModelCalibration('DC-S5M2', s5m2Calibration);

let defaultModel;
export function setDefaultWbModel(modelId) {
    model(modelId);
    defaultModel = modelId;
}
export function defaultWbModelId() { return defaultModel ?? models.keys().next().value; }

function model(modelId) {
    if (!models.has(modelId)) throw new RangeError('Unknown Lumix camera model: ' + modelId);
    return models.get(modelId);
}
export function defaultAsShotWbForModel(modelId) { return model(modelId).asShot; }
export function s5m2WbCalc(anchors) { return wbCalcForModel('DC-S5M2', anchors); }

export function wbCalcForModel(modelId, anchors) {
    const {calibration, tables, calculators} = model(modelId);
    const packed = packAnchors(anchors, tables.defaultPacked);
    const key = packed.join(',');
    let calc = calculators.get(key);
    if (calc) calculators.delete(key);
    else calc = new LumixWBCalc(calibration, packed);
    calculators.set(key, calc);
    if (calculators.size > 32) calculators.delete(calculators.keys().next().value);
    return calc;
}

export function adjustmentGains(exposureEv = 0, wbTemp = 0, wbTint = 0, baseInfo = {}) {
    const brightness = 2 ** boundedNumber('exposure_ev', exposureEv, -3, 3);
    const cameraModel = baseInfo.cameraModel || defaultWbModelId();
    const {asShotWb = defaultAsShotWbForModel(cameraModel), wbAnchors, wbKelvin = null, wbDbb = null} = baseInfo;
    if (wbTemp === 0 && wbTint === 0 && wbKelvin === null && wbDbb === null) {
        return {brightness, wbR: 1, wbB: 1};
    }
    const {wbR, wbB} = wbCalcForModel(cameraModel, wbAnchors).evaluate(asShotWb, {wbTemp, wbTint, wbKelvin, wbDbb});
    return {brightness, wbR, wbB};
}

export function evaluateWbDisplay(wbTemp = 0, wbTint = 0, baseInfo = {}) {
    const model = baseInfo.cameraModel || defaultWbModelId();
    const shot = baseInfo.asShotWb || defaultAsShotWbForModel(model);
    const {asShotKelvin,targetKelvin,asShotDbb,targetDbb} =
        wbCalcForModel(model,baseInfo.wbAnchors).evaluate(shot,{wbTemp,wbTint});
    return {asShotKelvin:Math.round(asShotKelvin), targetKelvin:Math.round(targetKelvin),
        asShotDbb,targetDbb,modified:wbTemp !== 0 || wbTint !== 0};
}

function inverseSlider(target, origin, low, high, tolerance) {
    if (Math.abs(target-origin) < tolerance) return 0;
    const span = target > origin ? Math.max(0,high-origin) : Math.max(0,origin-low);
    return span ? Math.round(Math.max(-100,Math.min(100,(target-origin)*100/span))) || 0 : 0;
}

export function solveNeutralWbSliders(rgbLinear, baseInfo = {}) {
    const [r,g,b] = rgbLinear;
    if (![r,g,b].every(Number.isFinite) || Math.min(r,g,b)<0.004 || Math.max(r,g,b)>0.96) return null;
    const model = baseInfo.cameraModel || defaultWbModelId();
    const shot = baseInfo.asShotWb || defaultAsShotWbForModel(model);
    const calc = wbCalcForModel(model,baseInfo.wbAnchors);
    try {
        const [k,d] = calc.wbToKelvin(g/r*shot[0],g/b*shot[1]);
        const [k0,d0] = calc.wbToKelvin(...shot);
        if (!Number.isFinite(k) || !Number.isFinite(d)) return null;
        return {wb_temp:inverseSlider(k,Math.fround(k0),2000,9000,1),
            wb_tint:inverseSlider(d,Math.fround(d0),-.05,.05,.0001),targetKelvin:Math.round(k)};
    } catch (error) {
        if (error instanceof RangeError) return null;
        throw error;
    }
}

export function decodeFloat16(bits) {
    const sign = bits & 0x8000 ? -1 : 1;
    const exponent = (bits >> 10) & 31, fraction = bits & 1023;
    if (!exponent) return sign * fraction * 2**-24;
    if (exponent === 31) return fraction ? NaN : sign * Infinity;
    return sign * (1 + fraction/1024) * 2**(exponent-15);
}
