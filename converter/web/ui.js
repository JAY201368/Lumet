export const $ = id => document.getElementById(id);
export function element(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text != null) el.textContent = text;
    return el;
}
const paths = {
    grip:'m7 6-4 4 4 4 M13 6l4 4-4 4',
    capture:'M3 7V3h4m6 0h4v4m0 6v4h-4m-6 0H3v-4 M7 10h6m-3-3v6',
    snapshot:'M2 4h16v12H2z M6.5 13l3.5-7 3.5 7 M8 11h4',
    swap:'M2 6h15l-3-3 M18 14H3l3 3',
    histogram:'M2 16h16 M4 13v-3m3 3V5m3 8V3m3 10V8m3 5v-3',
    zebra:'M2 4h16v12H2z M2 11l7-7m-5 12L16 4m-5 12 7-7',
    meter:'M16 10a6 6 0 1 1-12 0 6 6 0 0 1 12 0z M10 1v5m0 8v5M1 10h5m8 0h5',
    pipette:'m3 13 8-8 4 4-8 8H3z M10 4l6 6m-3-5 3-3 2 2-3 3',
    camera:'M2 6h4l1.5-2.5h5L14 6h4v10H2z M13 10.5a3 3 0 1 1-6 0 3 3 0 1 1 6 0z',
    single:'M2 4h16v12H2z M5 13l3-4 3 3 2-2 3 3',grid:'M2 3h6v6H2z M12 3h6v6h-6z M2 12h6v5H2z M12 12h6v5h-6z',
    import:'M10 2v9m-3-3 3 3 3-3 M3 10v6h14v-6',folder:'M2 5h6l2 2h8v9H2z',
    layers:'m2 7 8-4 8 4-8 4z M2 10l8 4 8-4 M2 13l8 4 8-4',
    compare:'M1.5 10s3-5.5 8.5-5.5 8.5 5.5 8.5 5.5-3 5.5-8.5 5.5S1.5 10 1.5 10z M12.5 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0z',
    split:'M2 4h16v12H2z M10 2v16',minus:'M4 10h12',plus:'M4 10h12 M10 4v12',
    info:'M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0z M10 9v5 M10 6v.2',chevron:'m5 12 5-5 5 5',
    aperture:'m10 2 7 4v8l-7 4-7-4V6z M10 2l5 9 M17 6H8 M17 14l-5-8 M10 18l-5-8 M3 14h9 M3 6l5 8',
    sliders:'M3 5h5m3 0h6 M3 10h9m3 0h2 M3 15h2m3 0h9 M8 3v4m4 1v4m-6 1v4',
    export:'M10 13V2m-4 4 4-4 4 4 M3 11v6h14v-6',external:'M10 3h7v7m0-7-9 9 M7 4H3v13h13v-4',
    back:'m9 4-6 6 6 6 M3 10h14',close:'m5 5 10 10 M15 5 5 15',
    star:'m10 2 2.3 5.1 5.7.6-4.2 3.9 1.2 5.7-5-2.8-5 2.8 1.2-5.7L2 7.7l5.7-.6z',
    edit:'m4 12 9-9 4 4-9 9-5 1z M11 5l4 4'
};
export function icon(name) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns,'svg'), path = document.createElementNS(ns,'path');
    svg.setAttribute('class','icon');
    svg.setAttribute('viewBox','0 0 20 20');
    svg.setAttribute('aria-hidden','true');
    path.setAttribute('d',paths[name]);
    svg.append(path);
    return svg;
}
export function button(label, action, symbol) {
    const b = element('button','',label);
    b.type = 'button';
    if (symbol) b.prepend(icon(symbol));
    b.onclick = action;
    return b;
}
export function segments(id, options, action) {
    $(id).replaceChildren(...Object.entries(options).map(([key,label]) => {
        const b = button(label,()=>action(key));
        b.dataset.value = key;
        return b;
    }));
}
export function pressed(id,value) {
    for (const b of $(id).children) b.setAttribute('aria-pressed',b.dataset.value === value);
}
export function optionList(select, values, selected) {
    const signature = JSON.stringify(values);
    if (signature !== select.dataset.options) {
        select.replaceChildren(...values.map(([v,label])=>new Option(label,v)));
        select.dataset.options = signature;
    }
    select.value = selected || '';
}
export function keyValues(pairs) {
    const dl = element('dl');
    for (const [label,value] of pairs) {
        if (value == null || value === '') continue;
        dl.append(element('dt','',label),element('dd','',value));
    }
    return dl;
}
let disarm;
export function cancelConfirm() { if (disarm) disarm(); }
export function confirmInline(b, label, action) {
    if (b.classList.contains('armed')) { cancelConfirm(); action(); return; }
    cancelConfirm();
    const before = b.textContent;
    b.textContent = label;
    b.classList.add('armed');
    const timer = setTimeout(cancelConfirm,3500);
    disarm = () => {
        clearTimeout(timer);
        b.removeEventListener('blur',cancelConfirm);
        b.classList.remove('armed');
        b.textContent = before;
        disarm = null;
    };
    b.addEventListener('blur',cancelConfirm);
}
let toastTimer;
export function notice(message) {
    const el = $('toast');
    (Array.from(document.querySelectorAll('dialog[open]')).at(-1) || document.body).append(el);
    el.textContent = message;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(()=>el.hidden=true,5000);
}
export const signed = n => (n>0?'+':'')+n;
export const frameNumber = n => String(n+1).padStart(2,'0');
export const clamp = (n,min,max) => Math.min(max,Math.max(min,n));
export function lutSelectionPatch(slotKey, lut, recipe, luts, bundle) {
    const patch = {[slotKey+'_id']: lut?.id ?? null};
    if (!bundle?.available || !lut) return patch;
    const styleFor = item => bundle.styles?.find(s => s.id === item?.default_style) || null;
    const newStyle = styleFor(lut);
    if (!newStyle) return patch;
    const otherSlot = slotKey === 'lut1' ? 'lut2' : 'lut1';
    const otherLut = recipe?.[otherSlot+'_enabled'] !== false
        ? luts?.find(item => item.id === recipe?.[otherSlot+'_id']) || null
        : null;
    const otherStyle = styleFor(otherLut);
    patch.photo_style = (otherStyle && otherStyle.id !== (bundle.default_photo_style ?? 'standard') ? otherStyle : newStyle).id;
    return patch;
}
