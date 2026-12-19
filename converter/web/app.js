import {evaluateWbDisplay,registerModelCalibration,setDefaultWbModel,defaultWbModelId} from './wb_model.js';
import {Preview,createReferenceBase} from './preview.js';
import {$,element,icon,button,segments,pressed,optionList,keyValues,cancelConfirm,confirmInline,notice,signed,frameNumber,clamp,lutSelectionPatch} from './ui.js';

const token = document.querySelector('meta[name="studio-token"]').content;
async function request(path, method='GET', data, signal) {
    const headers = {'X-Studio-Token':token};
    if (data !== undefined) headers['Content-Type'] = 'application/json';
    const res = await fetch('/api/'+path,{method,headers,signal,body:JSON.stringify(data)});
    if (!res.ok) throw Error((await res.json()).error || res.statusText);
    return res;
}
const api = async (...args)=>(await request(...args)).json();
const defaults = {profile:'auto',photo_style:'standard',lut1_id:null,lut1_enabled:true,lut1_strength:1,
    lut2_id:null,lut2_enabled:true,lut2_strength:1,exposure_ev:0,wb_temp:0,wb_tint:0,sharpness:50,noise_reduction:50};
const modes = {jpg_only:'仅 JPG',rw2_and_jpg:'RW2 + JPG',rw2_only:'仅 RW2'};
const profiles = {auto:'自动',daylight:'日光',lowlight:'暖光'};
const statuses = {pending:'待导出',running:'导出中',success:'成功',failed:'失败',stopped:'已停止',skipped:'已跳过'};
const state = {capabilities:null,queue:[],luts:[],export_state:{},batch_report:null,settings:{},bundle:{available:false,styles:[]}};
let activeId,anchor,view='single',group='standard',gridFilter='all',libraryFilter='all';
let selected = new Set(), pathKind, native = window.pywebview?.api;
let lastPresentedBatchId = null;
const snapshots = new Map();
const meta = new Map(), metaLoading = new Set(), previewErrors = new Set();
const active = ()=>state.queue.find(p=>p.id===activeId);
function activeModelId(photo) {
    const fallback = state.capabilities?.default_target_model || defaultWbModelId();
    if (!photo) return fallback;
    return photo.requires_conversion ? photo.recipe.target_model || fallback
        : meta.get(photo.id)?.camera_model || photo.recipe.target_model || fallback;
}
function modelBundle(modelId) {
    if (!state.capabilities) return state.bundle;
    return state.capabilities.developer_models[modelId] ||
        {available:false,styles:[],style_groups:{},model_id:modelId,display_name:modelId};
}
const activeBundle = () => modelBundle(activeModelId(active()));
function conversionPairs(sourceCamera) {
    return (state.capabilities?.conversion_pairs || []).filter(pair=>pair.source_id===sourceCamera);
}
function profileLabels(photo, target) {
    const pair = conversionPairs(photo?.recipe.source_camera).find(pair=>pair.target_model_id===target);
    return pair ? Object.fromEntries(pair.modes.map(m=>[m.id,m.label])) : profiles;
}
const running = ()=>state.export_state.running;
const itemFor = id=>items.get(id);
let items = new Map();
let positions = new Map();
const frame = id=>frameNumber(positions.get(id) ?? 0);
const byId = (records,id)=>records.find(v=>v.id===id);
const guard = fn=>(...args)=>Promise.resolve().then(()=>fn(...args)).catch(err=>notice(err.message));
document.querySelectorAll('[data-icon]').forEach(el=>el.prepend(icon(el.dataset.icon)));
window.addEventListener('pywebviewready',()=>native=window.pywebview.api);

function watchOpening() {
    const input = new AbortController();
    function finish() {
        document.body.classList.remove('opening');
        input.abort();
    }
    for (const type of ['pointerdown','keydown','dragenter'])
        document.addEventListener(type,finish,{capture:true,signal:input.signal});
    // Capture only the initial animations, before preview and progress indicators start.
    Promise.allSettled(document.getAnimations().map(animation=>animation.finished)).then(finish);
}
watchOpening();

const preview = new Preview(request,async(photo,base)=>{
    if (activeId===photo.id) {identity(base);updateSliders();}
    const query = new URLSearchParams({profile:photo.recipe.profile,target_model:base.cameraModel});
    if (photo.requires_conversion) query.set('source_camera', photo.recipe.source_camera);
    const key = photo.id + '/' + query;
    if (meta.get(photo.id)?.requestKey === key || metaLoading.has(key)) return;
    metaLoading.add(key);
    try {
        const info = base.info || await api('photo/'+photo.id+'/meta?'+query);
        const current = byId(state.queue,photo.id);
        if (!current || (current.requires_conversion &&
            (current.recipe.source_camera !== query.get('source_camera') || current.recipe.target_model !== base.cameraModel ||
             current.recipe.profile !== query.get('profile')))) return;
        meta.set(photo.id,{...info,requestKey:key});
        if (photo.id===activeId) {identity();inspector();if ($('exif').open) fillExif();}
    } catch(err) {if ($('exif').open) notice(err.message);}
    finally {metaLoading.delete(key);}
}, (id, failed)=>{
    if (previewErrors.has(id) === failed) return;
    if (failed) previewErrors.add(id); else previewErrors.delete(id);
    if (view==='grid' && gridFilter==='failed') cards();
}, modelBundle);
preview.paused=()=>running() || view!=='single';
preview.editing=()=>sliderDragging;
preview.neighbors=id=>{
    const i=positions.get(id);
    return [state.queue[i+1],state.queue[i-1]].filter(Boolean);
};
preview.snapshotFor=id=>snapshots.get(id)?.recipe;
preview.onNeutral=({wb_temp,wb_tint})=>edit({wb_temp,wb_tint},true);

// Dragging updates the local preview until the slider is released.
let writes = Promise.resolve(), saveTimer;
let sliderDragging = false;
const dirty = new Map(), unacknowledged = new Map();
function serialize(action) {
    const result = writes.then(action);
    writes = result.catch(()=>{});
    return result;
}
function flush() {
    clearTimeout(saveTimer);
    if (!dirty.size) return writes;
    const batch = Array.from(dirty.entries());
    dirty.clear();
    return serialize(async()=>{
        for (const [id,patch] of batch) {
            const result = await api('queue/recipes','POST',{photo_ids:[id],patch});
            state.can_undo = result.can_undo;
            state.can_redo = result.can_redo;
            if (unacknowledged.get(id) === patch) unacknowledged.delete(id);
        }
    }).catch(async error=>{
        for (const [id,patch] of batch) {
            if (unacknowledged.get(id) === patch) unacknowledged.delete(id);
        }
        await refresh();
        throw error;
    });
}
async function mutate(path,data={},method='POST') {
    await flush();
    return serialize(async()=>{
        const result = await api(path,method,data);
        if (path==='export/start' && result.conflicts) return result;
        // SSE can complete a short RW2 pass before the start request returns.
        if (path === 'export/start' || path === 'export/stop') {
            const snapshot=await api('export/status');
            accept(snapshot);
            presentFinishedBatch();
        } else accept(result);
        return result;
    });
}
async function runHistory(endpoint) {
    await mutate(endpoint);
    group=byId(activeBundle().styles,active()?.recipe.photo_style)?.group || group;
    inspector();
}
function edit(patch, immediate=false) {
    const p = active();
    if (!p || running()) return;
    Object.assign(p.recipe,patch);
    p.customized = Object.entries(p.default_recipe || defaults).some(([k,v])=>v!==p.recipe[k]);
    const pending={...unacknowledged.get(p.id),...patch};
    dirty.set(p.id,pending);
    unacknowledged.set(p.id,pending);
    clearTimeout(saveTimer);
    let committed;
    if (immediate) {
        sliderDragging = false;
        committed=flush();
        committed.catch(err=>notice(err.message));
    } else if (!sliderDragging) saveTimer = setTimeout(guard(flush),250);
    preview.load(p,activeBundle());
    preview.scheduleThumbs();
    updateSliders();
    if (immediate) {inspector();cards();}
    else updateCardLabels(p);
    return committed;
}
function accept(data) {
    for (const [id,info] of Object.entries(data.capabilities?.developer_models || {})) {
        registerModelCalibration(id,info.wb_calibration);
    }
    const models=data.capabilities?.developer_models;
    if (models && Object.keys(models).length) {
        const target=data.capabilities.default_target_model;
        setDefaultWbModel(models[target] ? target : Object.keys(models)[0]);
    }
    const staleBatch=data.batch_report?.status==='running' && state.batch_report?.status==='finished'
        && data.batch_report.batch_id===state.batch_report.batch_id;
    for (const key of Object.keys(state)) {
        if (key in data && !(staleBatch && (key==='batch_report' || key==='export_state'))) state[key]=data[key];
    }
    for (const key of ['can_undo_queue','can_undo_recipes','can_undo','can_redo']) if (key in data) state[key]=data[key];
    if (data.library) {
        state.luts=data.library;
        for (const {recipe} of snapshots.values()) for (const slot of ['lut1_id','lut2_id']) {
            if (recipe[slot] && !byId(state.luts,recipe[slot])) recipe[slot]=null;
        }
    }
    if (data.queue) {
        positions=new Map(data.queue.map((p,i)=>[p.id,i]));
        for (const p of state.queue) {
            const pending=unacknowledged.get(p.id);
            if (pending) {
                Object.assign(p.recipe,pending);
                p.customized=Object.entries(p.default_recipe || defaults).some(([k,v])=>v!==p.recipe[k]);
            }
        }
        const ids = new Set(state.queue.map(p=>p.id));
        for (const id of snapshots.keys()) if (!ids.has(id)) snapshots.delete(id);
        selected = new Set([...selected].filter(id=>ids.has(id)));
        if (!ids.has(activeId)) {
            activeId=state.queue[0]?.id;
            if (activeId && !selected.size) selected.add(activeId);
        }
        if (!ids.has(anchor)) anchor=activeId;
        for (const id of meta.keys()) if (!ids.has(id)) meta.delete(id);
    }
    items = new Map((state.batch_report?.items || []).map(i=>[i.photo_id,i]));
    paint();
}
async function refresh() {
    const data = await api('bootstrap');
    if (data.batch_report?.status==='finished' && lastPresentedBatchId===null)
        lastPresentedBatchId=data.batch_report.batch_id;
    if (!Object.values(data.capabilities.developer_models).some(m=>m.available) && data.settings.output_mode!=='rw2_only' && !data.export_state.running)
        Object.assign(data,await api('settings','PATCH',{output_mode:'rw2_only'}));
    accept(data);
}
function paint() {
    const p = active();
    closeLutMenu(false);
    $('library-title').textContent='LUT 库 ('+state.luts.length+')';
    $('readiness').replaceChildren();
    preview.load(p,activeBundle());
    identity(); inspector(); cards(); exportUI();
    if ($('lut-library-overlay').open) library();
}
function identity(base) {
    const p=active();
    $('identity').hidden=!p;
    if (!p) return;
    const m=meta.get(p.id), size=m?.output_size || (base?[base.outW,base.outH]:null);
    const label=[frame(p.id)+' / '+frameNumber(state.queue.length-1),p.name,size?.join(' x '),
        (m?.iso || base?.iso)?'ISO '+(m?.iso || base.iso):null,m?.aperture,m?.shutter].filter(Boolean).join(' · ');
    $('identity').textContent=label;
    $('identity').title=label;
}
const tierLabels = {direct_pair:'实测双光源',sensor_family_pair:'同传感器族',pcs:'CIE XYZ (PCS)'};
const originLabels = {adapter_profile:'源相机配置',measured_file:'校准文件',libraw_rgb_xyz:'LibRaw RGB 至 XYZ 矩阵',
    target_spec_xyz_to_cam:'目标机身 XYZ 矩阵'};
const qualityLabels = {pcs_measured:'双边实测',pcs_hybrid:'混合校准',pcs_libraw_fallback:'LibRaw / 机身矩阵回退'};
function routeDetails(p) {
    const r=p.recipe, m=meta.get(p.id);
    const pair=conversionPairs(r.source_camera).find(pair=>pair.target_model_id===r.target_model);
    const resolved=m?.source_camera===r.source_camera && m?.target_model===r.target_model && m?.profile===r.profile ? m : {};
    return {tier:resolved.pair_tier || pair?.tier, resolved};
}
function fillExif() {
    const p=active(), m=meta.get(p?.id) || {};
    if (!p) return;
    const route=[];
    if (p.requires_conversion) {
        const source=state.capabilities.source_cameras.find(s=>s.source_id===p.recipe.source_camera);
        const {tier,resolved}=routeDetails(p);
        const mapping={direct_pair:'直连双光源实测',sensor_family_pair:'同传感器族',pcs:'CIE XYZ 合成'};
        const quality=qualityLabels[resolved.calibration_quality];
        route.push(['源相机配置',(source?.display_name || p.recipe.source_camera)+'（'+
            (p.recipe.source_camera===p.detected_source_camera?'EXIF 自动识别':'手动指定')+'）'],
            ['目标 Lumix 机型',p.recipe.target_model],['色彩映射方式',[mapping[tier],quality].filter(Boolean).join(' · ')],
            ['源校准来源',originLabels[resolved.source_pcs_origin] || resolved.source_pcs_origin],
            ['目标校准来源',originLabels[resolved.target_pcs_origin] || resolved.target_pcs_origin]);
    } else route.push(['目标 Lumix 机型','原生松下 RAW，无需转换']);
    $('exif').querySelector('dl').replaceWith(keyValues([['文件',p.name],['相机',p.detected_camera || m.camera],...route,['镜头',m.lens],
        ['尺寸',m.output_size?.join(' x ')],['ISO',m.iso],['光圈',m.aperture],['快门',m.shutter],
        ['焦距',m.focal_length],['等效焦距',m.focal_length_35mm],['拍摄时间',m.taken_at],['路径',p?.path]]));
}
function choose(id,event={}) {
    if (!byId(state.queue,id)) return;
    if (event.shiftKey && anchor) {
        const list=view==='grid'?state.queue.filter(p=>gridMatch(p)):state.queue;
        const indexes=[list.findIndex(p=>p.id===anchor),list.findIndex(p=>p.id===id)].sort((a,b)=>a-b);
        if (!event.metaKey && !event.ctrlKey) selected.clear();
        list.slice(Math.max(0,indexes[0]),indexes[1]+1).forEach(p=>selected.add(p.id));
    } else if (event.metaKey || event.ctrlKey) {
        if (selected.has(id)) selected.delete(id); else selected.add(id);
        anchor=id;
    } else { selected=new Set([id]); anchor=id; }
    activeId=id;
    group=byId(activeBundle().styles,active()?.recipe.photo_style)?.group || group;
    paint();
    $('frames').querySelector('[data-photo="'+id+'"]')?.scrollIntoView({block:'nearest',inline:'nearest'});
}
function changeView(next) {
    view=next;
    preview.setInfoOpen(false);
    preview.setPicking(false);preview.pointer=null;preview.updateLoupe();
    preview.hold(false);preview.holdSnapshot(false);
    $('stage').hidden=view!=='single';
    $('grid-view').hidden=view!=='grid';
    $('filmstrip').classList.toggle('grid-bar',view==='grid');
    document.querySelectorAll('[data-view]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.view===view));
    cards();preview.load(active(),activeBundle());preview.frame();preview.scheduleThumbs();
}
function selectMany(mode) {
    const ids=(view==='grid'?state.queue.filter(p=>gridMatch(p)):state.queue).map(p=>p.id);
    if (mode==='all') selected=new Set(ids);
    if (mode==='none') selected.clear();
    if (mode==='invert') selected=new Set(ids.filter(id=>!selected.has(id)));
    inspector();cards();exportUI();
}
function gridMatch(p,filter=gridFilter) {
    const status=itemFor(p.id)?.status;
    if (filter==='edited') return p.customized;
    if (filter==='failed') return status==='failed' || previewErrors.has(p.id);
    if (filter==='pending') return !status || status==='pending' || status==='stopped' || status==='skipped' || (status==='success' && recipeChanged(p));
    return true;
}
function recipeChanged(p) {
    const summary=itemFor(p.id)?.recipe_summary;
    if (!summary) return false;
    return Object.entries(p.recipe).some(([k,v])=>k.endsWith('_id') ?
        (byId(state.luts,v)?.name || null)!==summary[k.replace('_id','_name')] : summary[k]!==v);
}
function look(recipe) {
    const names=[byId(modelBundle(recipe.target_model).styles,recipe.photo_style)?.name];
    for (const n of [1,2]) {
        const prefix='lut'+n, name=byId(state.luts,recipe[prefix+'_id'])?.name;
        if (name && recipe[prefix+'_enabled']) names.push(name+' '+Math.round(100*recipe[prefix+'_strength'])+'%');
    }
    if (recipe.exposure_ev) names.push(signed(recipe.exposure_ev)+' EV');
    return names.filter(Boolean).join(' · ') || '默认';
}
function createCard(p,grid) {
    const b=element('button',grid?'grid-card':'frame');
    b.dataset.photo=p.id;
    const gate=element('span','gate'), canvas=element('canvas'), error=element('span','thumb-error','预览不可用');
    error.hidden=true;
    gate.append(canvas,error);
    const caption=element('span','caption');
    caption.append(element('span','frame-no'),element('span','dot'),element('span','custom-dot'),element('span','filename',p.name));
    b.append(gate,caption);
    if (grid) {
        const line=element('span','recipe-line');
        line.append(element('span','tag'),element('span','filename'));
        b.append(line);
    }
    b.onclick=e=>choose(b.dataset.photo,e);
    b.ondblclick=()=>{choose(b.dataset.photo);changeView('single');};
    b.oncontextmenu=e=>context(e,b.dataset.photo);
    preview.observe(canvas,p);
    return b;
}
function labelCard(b,p) {
    const item=itemFor(p.id), status=item?.status || 'pending';
    b.classList.toggle('selected',selected.has(p.id));
    b.setAttribute('aria-pressed',selected.has(p.id));
    b.querySelector('canvas').photo=p;
    b.querySelector('.frame-no').textContent=frame(p.id);
    b.querySelector('.dot').className='dot '+status;
    b.querySelector('.custom-dot').hidden=!p.customized;
    b.title=p.name+' · '+statuses[status];
    const tag=b.querySelector('.tag');
    if (tag) {
        tag.textContent=statuses[status];
        tag.className='tag '+status;
        tag.nextElementSibling.textContent=p.customized?look(p.recipe):'默认';
    }
}
function updateCardLabels(p) {
    document.querySelectorAll('[data-photo="'+p.id+'"]').forEach(b=>labelCard(b,p));
    if (view==='grid' && ['pending','edited'].includes(gridFilter)) cards();
}
function reconcileCards(parent,list,grid) {
    const existing=new Map(Array.from(parent.children,b=>[b.dataset.photo,b]));
    list.forEach((p,i)=>{
        const b=existing.get(p.id) || createCard(p,grid);
        if (parent.children[i]!==b) parent.insertBefore(b,parent.children[i] || null);
        existing.delete(p.id);
        labelCard(b,p);
    });
    for (const b of existing.values()) {preview.forget(b.querySelector('canvas'));b.remove();}
}
function cards() {
    reconcileCards($('frames'),state.queue,false);
    if (view==='grid') {
        const list=state.queue.filter(p=>gridMatch(p));
        reconcileCards($('grid'),list,true);
        $('grid-empty').hidden=Boolean(list.length);
    }
    for (const b of $('grid-filters').children) {
        const key=b.dataset.value;
        const count=state.queue.filter(p=>gridMatch(p,key)).length;
        b.textContent=({all:'全部',edited:'已调色',pending:'待导出',failed:'失败'})[key]+' '+count;
    }
    $('queue-count').textContent=state.queue.length+' 张照片 · 已选 '+selected.size+' 张';
    $('undo-queue').hidden=!state.can_undo_queue;
    $('remove').hidden=!selected.size;
    $('clear').disabled=!state.queue.length || running();
    $('remove').disabled=$('undo-queue').disabled=Boolean(running());
    preview.scheduleThumbs();
}
function context(e,id) {
    e.preventDefault();
    if (!selected.has(id)) choose(id);
    const menu=$('context');
    const revealLabel=navigator.platform.startsWith('Win')?'在文件资源管理器中显示源文件':'在 Finder 中显示源文件';
    const commands=[['应用当前调色到选中项',()=>sync(false),selected.size<2],['同步当前调色到全部',()=>sync(true),state.queue.length<2],
        ['重置为默认参数',()=>reset(id)],[revealLabel,()=>reveal(byId(state.queue,id).path,true)],
        ['从队列移除',()=>remove(selected.has(id)?[...selected]:[id])]];
    menu.replaceChildren(...commands.map(([label,action,disabled])=>{
        const b=button(label,guard(()=>{menu.hidden=true;return action();}));
        b.disabled=!!disabled || (running() && label!==revealLabel);
        b.setAttribute('role','menuitem');return b;
    }));
    menu.hidden=false;
    menu.style.left=clamp(e.clientX,0,innerWidth-menu.offsetWidth)+'px';
    menu.style.top=clamp(e.clientY,0,innerHeight-menu.offsetHeight)+'px';
    menu.querySelector('button:not(:disabled)')?.focus();
}
const remove=ids=>ids.length && mutate('queue/remove',{photo_ids:ids});
function sync(all) {
    const p=active();
    if (!p) return;
    const patch={...p.recipe};
    if (!p.requires_conversion) {
        delete patch.target_model;
        delete patch.profile;
    }
    return mutate('queue/recipes',{photo_ids:all?state.queue.map(p=>p.id):[...selected],patch,record_undo:true});
}
const reset=id=>mutate('queue/recipes',{photo_ids:[id],patch:byId(state.queue,id)?.default_recipe || defaults});
const reveal=(path,select=false)=>api('os/reveal','POST',{path,select});
const updateSettings=async patch=>{
    await mutate('settings',patch,'PATCH');
    if (!activeBundle().available && state.settings.output_mode!=='rw2_only') await mutate('settings',{output_mode:'rw2_only'},'PATCH');
};

const sliders=new Map();
function slider(parent,key,label,min,max,step,defaultValue,format,hint='') {
    const group=element('div','slider'), title=element('label','',label);
    const input=element('input'), readout=element('output');
    input.type='range'; input.min=min; input.max=max; input.step=step; input.dataset.key=key;
    input.id='range-'+key;title.htmlFor=input.id;
    input.setAttribute('aria-label',label);
    if (hint) title.append(element('small','',hint));
    const line=element('div','slider-line');
    line.append(input);
    if (key.startsWith('lut')) line.append(readout); else {title.append(readout);group.append(title);}
    group.append(line);parent.append(group);
    const set=(value,end)=>{
        const v=key.startsWith('lut')?value/100:value;
        if (key==='jpeg_quality') {
            readout.value=format(value);
            input.style.setProperty('--pct',(value-min)/(max-min)*100+'%');
            if (end) guard(updateSettings)({jpeg_quality:value});
        } else edit({[key]:v},end);
    };
    input.oninput=()=>set(+input.value,false);
    input.onchange=()=>set(+input.value,true);
    if (key!=='jpeg_quality') input.onpointerdown=()=>{sliderDragging=true;};
    title.ondblclick=input.ondblclick=e=>{e.preventDefault();input.value=defaultValue;set(defaultValue,true);};
    sliders.set(key,{input,readout,min,max,format});
}
function finishSliderDrag() {
    if (!sliderDragging) return;
    sliderDragging = false;
    preview.frame();
    if (dirty.size) guard(flush)();
}
window.addEventListener('pointerup',finishSliderDrag);
window.addEventListener('pointercancel',finishSliderDrag);
function updateSliders() {
    const p=active(), r=p?.recipe || defaults;
    sliders.forEach(({input,readout,min,max,format},key)=>{
        const v=key==='jpeg_quality'?state.settings.jpeg_quality:key.startsWith('lut')?Math.round(r[key]*100):r[key];
        input.value=v;
        const pct=(v-min)/(max-min)*100;
        input.style.setProperty('--pct',pct+'%');
        if (min<0) {
            const zero=-min/(max-min)*100;
            input.style.setProperty('--low',Math.min(pct,zero)+'%');
            input.style.setProperty('--high',Math.max(pct,zero)+'%');
            input.dataset.side=v<0?'negative':'positive';
        }
        input.disabled=Boolean(running() || (!p && key!=='jpeg_quality'));
        readout.value=format(v);
    });
    const base=preview.renderer?.scene?.base;
    const available=Boolean(p && base && preview.photo?.id===p.id);
    const kelvin=$('wb-kelvin');
    if (available) {
        const display=evaluateWbDisplay(r.wb_temp,r.wb_tint,base);
        kelvin.value=(display.modified?'原片 '+display.asShotKelvin+' K · ':'')+display.targetKelvin+' K';
    } else kelvin.value='— K';
    $('wb-picker').disabled=!available || !!running();
    $('wb-toggle').disabled=$('wb-field').disabled=!p || !!running();
    if ($('wb-picker').disabled && preview.wbPicking) preview.setPicking(false);
    const x=(r.wb_temp+100)/2,y=(100-r.wb_tint)/2;
    $('wb-puck').style.left=x+'%';$('wb-puck').style.top=y+'%';
    $('wb-vector').setAttribute('x2',x);$('wb-vector').setAttribute('y2',y);
    $('wb-field').setAttribute('aria-label','白平衡靶盘，色温 '+signed(r.wb_temp)+'，色调 '+signed(r.wb_tint)+'。方向键调节，双击归零');
    const calibration=p?.requires_conversion?(profileLabels(p,r.target_model)[r.profile] || r.profile)+'校准 · ':'';
    $('advanced-summary').textContent=calibration+'锐度 '+r.sharpness+' · 降噪 '+r.noise_reduction+' · JPG '+state.settings.jpeg_quality;
}

$('wb-picker').onclick=()=>{
    if (view!=='single') changeView('single');
    preview.setPicking(!preview.wbPicking);
};
$('wb-toggle').onclick=()=>{
    const panel=$('wb-pad');
    panel.hidden=!panel.hidden;
    $('wb-toggle').setAttribute('aria-expanded',!panel.hidden);
};
const wbField=$('wb-field');
let padFrame=0,padPatch;
function applyPad(end=false) {
    cancelAnimationFrame(padFrame);padFrame=0;
    if (padPatch) edit(padPatch,end);
    padPatch=null;
}
function movePad(e) {
    const r=wbField.getBoundingClientRect();
    let x=Math.round(clamp((e.clientX-r.left)/r.width*200-100,-100,100));
    let y=Math.round(clamp(100-(e.clientY-r.top)/r.height*200,-100,100));
    if (!e.altKey && Math.max(Math.abs(x),Math.abs(y))<=3) x=y=0;
    padPatch={wb_temp:x,wb_tint:y};
    if (!padFrame) padFrame=requestAnimationFrame(()=>applyPad());
}
wbField.onpointerdown=e=>{
    if (e.button!==0) return;
    wbField.setPointerCapture(e.pointerId);sliderDragging=true;movePad(e);
};
wbField.onpointermove=e=>{if (wbField.hasPointerCapture(e.pointerId)) movePad(e);};
wbField.onpointerup=e=>{
    if (wbField.hasPointerCapture(e.pointerId)) {movePad(e);applyPad(true);}
};
wbField.onlostpointercapture=()=>{applyPad(true);finishSliderDrag();};
wbField.ondblclick=()=>edit({wb_temp:0,wb_tint:0},true);
wbField.onkeydown=e=>{
    const delta={ArrowLeft:['wb_temp',-1],ArrowRight:['wb_temp',1],ArrowDown:['wb_tint',-1],ArrowUp:['wb_tint',1]}[e.key];
    if (!delta) return;
    e.preventDefault();e.stopPropagation();
    const [key,sign]=delta;
    edit({[key]:clamp(active().recipe[key]+sign,-100,100)},true);
};
$('swap-luts').onclick=()=>{
    const r=active().recipe,patch={};
    for (const field of ['id','enabled','strength']) {
        patch['lut1_'+field]=r['lut2_'+field];
        patch['lut2_'+field]=r['lut1_'+field];
    }
    edit(patch,true);
};
$('snap-capture').onclick=()=>{
    const p=active();
    snapshots.set(p.id,{recipe:{...p.recipe}});
    preview.load(p,activeBundle());inspector();
    notice('已定格快照 A · '+p.name);
};
$('snap-clear').onclick=()=>{
    if (running() || !snapshots.delete(activeId)) return;
    preview.holdSnapshot(false);
    const renderer=preview.renderer;
    if (renderer?.scene) renderer.scene.compare=null;
    if (renderer?.splitRef==='snapshot') renderer.splitRef='original';
    preview.load(active(),activeBundle());
    preview.syncScopes();
    inspector();
    $('snap-capture').focus({preventScroll:true});
    notice('已取消快照 A');
};
$('preview-info').onclick=()=>preview.setInfoOpen($('preview-info-popover').hidden);
$('snap-swap').onclick=guard(async()=>{
    const id=activeId;
    await flush();
    const p=active(),saved=snapshots.get(id);
    if (p?.id!==id || !saved || running()) return;
    const previous={recipe:{...p.recipe}};
    snapshots.set(id,previous);
    group=byId(modelBundle(saved.recipe.target_model).styles,saved.recipe.photo_style)?.group || group;
    try {
        await edit({...saved.recipe},true);
    } catch {
        if (snapshots.get(id)===previous) snapshots.set(id,saved);
        paint();
    }
});
const styleSwatches={
    standard:['#736659','#aca393','#c5c5b3'], vivid:['#965341','#c6a559','#729679'],
    natural:['#748473','#ada695','#d3bfa6'], landscape:['#416565','#7b9467','#babd97'],
    portrait:['#906a60','#c0967b','#dfc5aa'], flat:['#808382','#9b9d98','#bbbab3'],
    l_classicneo:['#536762','#aa876c','#d2b18c'], cinelike_d2:['#5d7476','#999380','#c8b595'],
    cinelike_v2:['#405e64','#a77b62','#c9ae89'], vlog:['#777878','#93928e','#aeaea9'],
    '709like':['#585c63','#8f8c7f','#c7b29a'], monochrome:['#454545','#949494','#dedede'],
    l_monochrome:['#494947','#898985','#d8d8ce'], l_monochrome_d:['#303232','#777976','#deded9'],
    l_monochrome_s:['#646564','#a3a4a2','#d8d9d6'], leica_monochrome:['#292a28','#85847f','#efeee5'],
    real_time_lut:['#566e76','#a98c74','#c8b385']
};
styleSwatches.v_log=styleSwatches.vlog;
styleSwatches.cnv2=styleSwatches.cinelike_v2;
styleSwatches.l_classic_neo=styleSwatches.l_classicneo;

const lutMenu=$('lut-menu');
let openLutSlot=null, lutTrigger=null, lutActiveIndex=-1;
function lutPatch(slotKey,lut) {
    return lutSelectionPatch(slotKey,lut,active()?.recipe,state.luts,activeBundle());
}
function restoreLutPreview() {
    preview.load(active(),activeBundle());
}
function closeLutMenu(restore=true) {
    if (!openLutSlot) return;
    const returnFocus=lutMenu.contains(document.activeElement);
    lutMenu.onscroll=null;
    preview.prepareLuts([]);
    lutMenu.hidden=true;
    lutMenu.removeAttribute('aria-activedescendant');
    lutTrigger.setAttribute('aria-expanded','false');
    if (returnFocus) lutTrigger.focus({preventScroll:true});
    openLutSlot=lutTrigger=null;
    lutActiveIndex=-1;
    if (restore) restoreLutPreview();
}
function highlightLut(index,scroll=false) {
    lutMenu.children[lutActiveIndex]?.classList.remove('active');
    lutActiveIndex=index;
    const option=lutMenu.children[index];
    option.classList.add('active');
    lutMenu.setAttribute('aria-activedescendant',option.id);
    if (scroll) option.scrollIntoView({block:'nearest'});
}
function positionLutMenu(trigger) {
    const rect=trigger.getBoundingClientRect(), margin=8, gap=4;
    const width=Math.min(Math.max(rect.width,220),innerWidth-2*margin);
    const below=innerHeight-margin-rect.bottom-gap, above=rect.top-margin-gap;
    const flip=below<200 && above>below;
    Object.assign(lutMenu.style,{
        width:width+'px',
        left:clamp(rect.left,margin,innerWidth-margin-width)+'px',
        maxHeight:Math.max(0,Math.min(360,flip?above:below))+'px',
        top:flip?'auto':rect.bottom+gap+'px',
        bottom:flip?innerHeight-rect.top+gap+'px':'auto'
    });
}
function openLutMenu(slotKey,trigger) {
    closeLutMenu();
    const photo=active();
    if (!photo || running()) return;
    $('context').hidden=true;
    openLutSlot=slotKey;
    lutTrigger=trigger;
    const luts=[null,...state.luts];
    const selectedIndex=Math.max(0,luts.findIndex(lut=>(lut?.id ?? null)===photo.recipe[slotKey+'_id']));
    const candidate=index=>{
        const lut=luts[index];
        const patch=lutPatch(slotKey,lut);
        if (lut) patch[slotKey+'_enabled']=true;
        return {...photo,recipe:{...photo.recipe,...patch}};
    };
    const audition=(index,scroll=false)=>{
        if (openLutSlot!==slotKey || active()!==photo || running()) return;
        highlightLut(index,scroll);
        preview.load(candidate(index),activeBundle(),{audition:true});
    };
    const prepareVisible=()=>{
        const options=lutMenu.children, top=lutMenu.scrollTop, bottom=top+lutMenu.clientHeight;
        // Locate the visible range without scanning a long list on every scroll.
        let first=1, end=options.length;
        while (first<end) {
            const mid=(first+end)>>1, option=options[mid];
            if (option.offsetTop+option.offsetHeight<=top) first=mid+1;
            else end=mid;
        }
        const indices=[];
        while (end<options.length && options[end].offsetTop<bottom) indices.push(end++);
        indices.sort((a,b)=>Math.abs(a-lutActiveIndex)-Math.abs(b-lutActiveIndex));
        if (first>1) indices.push(first-1);
        if (end<options.length) indices.push(end);
        preview.prepareLuts(indices.map(candidate));
    };
    const commit=index=>{
        const patch=lutPatch(slotKey,luts[index]);
        if (patch.photo_style) group=byId(activeBundle().styles,patch.photo_style).group;
        closeLutMenu(false);
        edit(patch,true);
    };
    lutMenu.replaceChildren(...luts.map((lut,index)=>{
        const name=lut?.name ?? '不使用 LUT';
        const option=button('',()=>commit(index));
        option.className='lut-option';
        option.id='lut-option-'+index;
        option.tabIndex=-1;
        option.title=name;
        option.setAttribute('role','option');
        option.setAttribute('aria-selected',index===selectedIndex);
        if (lut?.favorite) option.append(icon('star'));
        option.append(element('span','lut-option-label',name));
        const style=byId(activeBundle().styles,lut?.default_style);
        if (style) option.append(element('span','lut-style-badge',style.name));
        option.onpointerenter=()=>audition(index);
        return option;
    }));
    lutMenu.setAttribute('aria-label',slotKey==='lut1'?'LUT 1':'LUT 2');
    lutMenu.onpointerleave=restoreLutPreview;
    lutMenu.onkeydown=e=>{
        if (e.key==='Tab') {closeLutMenu();return;}
        switch (e.key) {
            case 'ArrowDown': audition(Math.min(lutActiveIndex+1,luts.length-1),true);break;
            case 'ArrowUp': audition(Math.max(lutActiveIndex-1,0),true);break;
            case 'Enter':
            case ' ': commit(lutActiveIndex);break;
            case 'Escape': closeLutMenu();break;
            case 'ArrowLeft':
            case 'ArrowRight': break;
            default: return;
        }
        e.preventDefault();
        e.stopPropagation();
    };
    positionLutMenu(trigger);
    lutMenu.hidden=false;
    trigger.setAttribute('aria-expanded','true');
    lutMenu.focus({preventScroll:true});
    highlightLut(selectedIndex,true);
    lutMenu.onscroll=prepareVisible;
    prepareVisible();
}
document.querySelector('.inspector-scroll').addEventListener('scroll',()=>closeLutMenu());
window.addEventListener('resize',()=>closeLutMenu());

for (const n of [1,2]) {
    const key='lut'+n, slot=element('div','slot'), row=element('div','row'), label=element('label','','LUT '+n);
    const enabled=element('input'), trigger=element('button','lut-trigger');
    slot.dataset.lutSlot=key;
    enabled.type='checkbox'; enabled.id=key+'-enabled';
    enabled.onchange=()=>edit({[key+'_enabled']:enabled.checked},true);
    label.prepend(enabled);
    trigger.type='button';trigger.id=key+'-select';
    trigger.setAttribute('aria-haspopup','listbox');
    trigger.setAttribute('aria-expanded','false');
    trigger.setAttribute('aria-controls','lut-menu');
    trigger.append(element('span','lut-trigger-label','不使用 LUT'),icon('chevron'));
    trigger.onclick=()=>openLutSlot===key?closeLutMenu():openLutMenu(key,trigger);
    trigger.onkeydown=e=>{
        if (e.key==='ArrowDown' || e.key==='ArrowUp') {
            e.preventDefault();
            openLutMenu(key,trigger);
        }
    };
    const clear=button('',()=>edit({[key+'_id']:null},true),'close');
    clear.setAttribute('aria-label','清除 LUT '+n);clear.id=key+'-clear';
    const chosen=element('div','lut-choice'), star=icon('star');
    star.id=key+'-favorite';star.setAttribute('hidden','');chosen.append(trigger,star);
    row.append(label,chosen,clear);slot.append(row);$('slots').append(slot);
    slider(slot,key+'_strength','LUT '+n+' 强度',0,100,1,100,v=>v+'%');
}
slider($('exposure'),'exposure_ev','曝光',-3,3,.05,0,v=>(v>0?'+':'')+Number(v).toFixed(2)+' EV');
slider($('adjustments'),'wb_temp','色温',-100,100,1,0,signed);
slider($('adjustments'),'wb_tint','色调',-100,100,1,0,signed);
slider($('detail-sliders'),'sharpness','清晰度',0,100,1,50,String,'停止调节后更新');
slider($('detail-sliders'),'noise_reduction','六段降噪',0,100,1,50,String,'停止调节后更新');
slider($('detail-sliders'),'jpeg_quality','JPG 质量',70,100,1,95,String);
function changeRoute(nextSource, preferredTarget) {
    const p=active(), pairs=conversionPairs(nextSource);
    const pair=pairs.find(pair=>pair.target_model_id===preferredTarget) || pairs[0];
    if (!pair) {
        inspector();
        throw Error('此源机型没有可用的目标 Lumix 机型');
    }
    const target=pair.target_model_id, styles=modelBundle(target).styles;
    const style=byId(styles,p.recipe.photo_style) || byId(styles,modelBundle(target).default_photo_style) || styles[0];
    const profile=byId(pair.modes,p.recipe.profile) || pair.modes[0];
    if (style) group=style.group;
    edit({source_camera:nextSource,target_model:target,profile:profile.id,photo_style:style?.id || modelBundle(target).default_photo_style || defaults.photo_style},true);
    paint();
}
$('source-camera').onchange=guard(()=>changeRoute($('source-camera').value,active().recipe.target_model));
$('restore-exif').onclick=guard(()=>changeRoute(active().detected_source_camera,active().recipe.target_model));
$('target-model').onchange=guard(async()=>{
    const target=$('target-model').value;
    changeRoute(active().recipe.source_camera,target);
    await mutate('settings',{default_target_model:target},'PATCH');
});
segments('modes',modes,guard(key=>updateSettings({output_mode:key})));
const groupNames = {standard:'常用',cinema:'电影·Log',monochrome:'黑白'};
function modelSegments(id, labels, action) {
    const key = JSON.stringify(labels);
    if ($(id).dataset.key !== key) {
        segments(id,labels,action);
        $(id).dataset.key = key;
    }
}
function cameraPipeline(p) {
    const convertible=Boolean(p?.requires_conversion);
    $('pipeline-empty').hidden=Boolean(p);
    $('pipeline-native').hidden=!p || convertible;
    $('pipeline-route').hidden=$('pipeline-exif-note').hidden=$('conversion-profile').hidden=!convertible;
    const badge=$('pipeline-tier');
    badge.replaceChildren();
    if (!p) return;
    if (!convertible) {
        $('native-model').textContent=p.detected_camera || p.recipe.target_model;
        return;
    }
    const source=p.recipe.source_camera, target=p.recipe.target_model;
    optionList($('source-camera'),state.capabilities.source_cameras.map(s=>[s.source_id,s.display_name]),source);
    const targets=new Set(conversionPairs(source).map(pair=>pair.target_model_id));
    optionList($('target-model'),state.capabilities.target_models.filter(t=>targets.has(t.model_id))
        .map(t=>[t.model_id,t.display_name]),target);
    $('source-camera').disabled=$('target-model').disabled=$('restore-exif').disabled=Boolean(running());
    const automatic=source===p.detected_source_camera;
    $('pipeline-exif').textContent=automatic?'EXIF 识别：'+p.detected_camera:'已手动指定（EXIF：'+p.detected_camera+'）';
    $('restore-exif').hidden=automatic;
    const {tier,resolved}=routeDetails(p);
    if (resolved.calibration_quality==='pcs_libraw_fallback') {
        badge.append(element('span','dot warning'));
        badge.title=qualityLabels.pcs_libraw_fallback;
    } else badge.title='';
    badge.append(tierLabels[tier] || '');
}
function inspector() {
    const p=active(), r=p?.recipe || defaults, locked=!p || running();
    if (locked) closeLutMenu();
    $('snap-hold').hidden=$('snap-swap').hidden=$('snap-clear').hidden=!snapshots.has(p?.id);
    $('snap-capture').disabled=$('snap-swap').disabled=$('snap-clear').disabled=!!locked;
    $('swap-luts').disabled=!!locked || !(r.lut1_id || r.lut2_id);
    $('scope').textContent=!p?'尚未选择照片':selected.size>1?'当前预览：'+frame(p.id)+'（已多选 '+selected.size+' 张）':'正在编辑：'+frame(p.id)+' · '+p.name;
    $('scope').title=p?.path || '';
    $('apply-selected').textContent='应用到选中 ('+selected.size+')';
    $('apply-selected').disabled=locked || selected.size<2;
    $('sync').disabled=locked || state.queue.length<2;
    $('reset').disabled=!!locked;
    $('undo-sync').hidden=!state.can_undo_recipes;$('undo-sync').disabled=!!running();
    const modelId = activeModelId(p), bundle = modelBundle(modelId);
    cameraPipeline(p);
    modelSegments('profiles',profileLabels(p,modelId),key=>edit({profile:key},true));
    const groups = Object.keys(bundle.style_groups || {});
    if (!groups.includes(group)) group = byId(bundle.styles,r.photo_style)?.group || groups[0];
    modelSegments('style-group',Object.fromEntries(groups.map(g=>[g,groupNames[g] || g])),key=>{group=key;inspector();});
    pressed('profiles',r.profile);
    for (const b of $('profiles').children) b.disabled=locked || !p?.requires_conversion;
    const styles=activeBundle().styles;
    $('style-group').hidden=$('styles').hidden=!activeBundle().available;
    pressed('style-group',group);
    for (const b of $('style-group').children) b.disabled=!!locked;
    const styleSet=styles.filter(s=>s.group===group);
    const key=JSON.stringify(styleSet);
    if ($('styles').dataset.key!==key) {
        $('styles').dataset.key=key;
        $('styles').replaceChildren(...styleSet.map(s=>{
            const b=button(s.name,()=>edit({photo_style:s.id},true));
            const swatch=element('i','style-swatch');
            (styleSwatches[s.id] || styleSwatches.standard).forEach((c,i)=>swatch.style.setProperty('--s'+i,c));
            b.prepend(swatch);
            b.dataset.value=s.id;
            b.onpointerenter=()=>{if (!openLutSlot && active() && !running()) preview.load({...active(),recipe:{...active().recipe,photo_style:s.id}},activeBundle(),{audition:true});};
            b.onpointerleave=()=>{if (!openLutSlot) preview.load(active(),activeBundle());};
            return b;
        }));
    }
    pressed('styles',r.photo_style);
    for (const b of $('styles').children) b.disabled=!!locked;
    $('style-notice').hidden=activeBundle().available;
    if (!activeBundle().available) $('style-notice').replaceChildren(element('p','','缺少照片格调资源，当前使用中性 sRGB 预览。'),button('恢复内置资源',()=>updateSettings({lumix_bundle:''})));
    for (const n of [1,2]) {
        const key='lut'+n, trigger=$(key+'-select'), chosenLut=byId(state.luts,r[key+'_id']);
        const name=chosenLut?.name ?? '不使用 LUT';
        trigger.querySelector('.lut-trigger-label').textContent=name;
        trigger.title=name;
        trigger.setAttribute('aria-label','LUT '+n+'：'+name);
        $(key+'-favorite').toggleAttribute('hidden',!chosenLut?.favorite);
        $(key+'-enabled').checked=r[key+'_enabled'];
        trigger.disabled=$(key+'-enabled').disabled=!!locked;
        $(key+'-clear').disabled=locked || !r[key+'_id'];
    }
    updateSliders();
}

function exportTargetIds() {
    return state.queue.filter(p=>selected.has(p.id)).map(p=>p.id);
}
function exportUI() {
    const batch=state.batch_report, exp=state.export_state, busy=!!exp.running;
    const photos=state.queue.filter(p=>selected.has(p.id));
    function unavailable(mode) {
        if (mode==='rw2_only') return '';
        for (const photo of photos) {
            const id=activeModelId(photo);
            const target=photo.requires_conversion && state.capabilities.target_models.find(t=>t.model_id===id);
            if (target && !target.output_modes.includes(mode)) return target.limitation;
            if (!modelBundle(id).available) return '缺少照片格调资源，无法导出 JPG';
        }
        return '';
    }
    pressed('modes',state.settings.output_mode);
    for (const b of $('modes').children) {
        const reason=unavailable(b.dataset.value);
        b.disabled=busy || !!reason;b.title=reason;
    }
    document.querySelectorAll('[data-pick]').forEach(b=>b.disabled=busy && !b.dataset.pick.startsWith('lut'));
    const path=state.settings.output_dir || '';
    $('output-path').title=path;
    $('output-path').textContent=path.length>32?path.slice(0,10)+'…'+path.slice(-21):path;
    const targetIds=exportTargetIds();
    const repeated=batch?.status==='finished' && targetIds.length>0 && batch.items.length===targetIds.length
        && targetIds.every(id=>items.has(id));
    const label=state.queue.length>1 ? (repeated?'重新导出选中':'导出选中') : (repeated?'重新导出':'开始导出');
    $('export').querySelector('span').textContent=label+'（'+targetIds.length+' 张）';
    $('export').disabled=!targetIds.length || busy || !!unavailable(state.settings.output_mode);
    $('export').hidden=busy;$('export-progress').hidden=!busy;
    if (busy) {
        const idx=batch.items.findIndex(i=>i.photo_id===exp.photo_id);
        $('progress-label').textContent=exp.stopping?'正在完成当前照片…':'第 '+(Math.max(0,idx)+1)+' / '+batch.counts.total+' 张 · '+(exp.stage || '准备导出');
        $('percent').value=Math.round(exp.progress*100)+'%';
        $('export-progress').querySelector('progress').value=exp.progress;
        $('stop').disabled=exp.stopping;
    }
}
function selectDialog(id) {
    preview.setInfoOpen(false);
    closeLutMenu();
    cancelConfirm();$('context').hidden=true;
    preview.setPicking(false);preview.pointer=null;preview.updateLoupe();
    preview.hold(false);preview.holdSnapshot(false);
    const d=$(id);
    if (!d.open) d.showModal();
    const anchor=id==='exif' ? $('identity') : null;
    if (anchor) {
        const r=anchor.getBoundingClientRect();
        d.style.left=clamp(r.right-d.offsetWidth,8,innerWidth-d.offsetWidth-8)+'px';
        d.style.top=clamp(r.bottom+6,8,innerHeight-d.offsetHeight-8)+'px';
    }
}
function openLibrary() {
    const id='lut-library-overlay';
    if ($(id).open) {$(id).close();return;}
    selectDialog(id);
    library();
}
document.querySelectorAll('dialog').forEach(d=>{
    d.addEventListener('click',e=>{
        if (e.target!==d) return;
        const r=d.getBoundingClientRect();
        if (e.clientX<r.left || e.clientX>r.right || e.clientY<r.top || e.clientY>r.bottom) d.close();
    });
    d.addEventListener('close',()=>{cancelConfirm();if (d.contains($('toast'))) {document.body.append($('toast'));$('toast').hidden=true;}});
});
document.querySelectorAll('[data-back]').forEach(b=>b.onclick=()=>b.closest('dialog').close());
segments('lut-filters',{all:'全部',favorite:'收藏'},key=>{libraryFilter=key;library();});
$('lut-search').oninput=library;
const libraryRows = new Map();
function forgetLibrary() {
    for (const canvas of $('library-list').querySelectorAll('canvas')) preview.forget(canvas);
}
$('lut-library-overlay').addEventListener('close',e=>{
    if (!e.target.open) forgetLibrary();
});
function applyLibraryLut(lut) {
    const photo=active();
    if (!photo || running()) return;
    const slots=['lut1','lut2'];
    const ids=slots.map(slot=>photo.recipe[slot+'_id']);
    const apply=slot=>{
        const current=active();
        if (current?.id!==photo.id || running() || !byId(state.luts,lut.id)) return;
        if (slots.some((key,i)=>current.recipe[key+'_id']!==ids[i])) return;
        assignSlot(current,slot,lut);
        library();
    };
    const empty=slots.find((_,i)=>!ids[i]);
    if (empty) return apply(empty);

    const dialog=$('lut-replace-dialog');
    $('lut-replace-summary').textContent='两个槽位都已占用。要将「'+lut.name+'」套用到哪个槽位？';
    slots.forEach((slot,i)=>{
        const choice=$('replace-'+slot);
        choice.textContent='替换 LUT '+(i+1)+' · '+(byId(state.luts,ids[i])?.name || ids[i]);
        choice.onclick=()=>{
            dialog.close();
            apply(slot);
        };
    });
    selectDialog(dialog.id);
}
function library() {
    forgetLibrary();
    const photo=active(),bundle=activeBundle();
    const reference=photo?null:{...createReferenceBase(),cameraModel:activeModelId(),
        sourceStyle:bundle.default_source_style};
    const focus=document.activeElement.closest('[data-library-id]');
    const focusedControl=focus && [...focus.querySelectorAll('button,select')].indexOf(document.activeElement);
    $('library-source').textContent=photo?'预览源：当前帧 '+frame(photo.id)+' · '+photo.name:'预览源：标准色阶参考';
    pressed('lut-filters',libraryFilter);
    const query=$('lut-search').value.trim().toLocaleLowerCase();
    const luts=state.luts.filter(v=>(libraryFilter!=='favorite' || v.favorite) && (v.name+' '+v.filename).toLocaleLowerCase().includes(query));
    const list=$('library-list');
    const ids=new Set(state.luts.map(l=>l.id));
    for (const [id,entry] of libraryRows) {
        if (!ids.has(id)) {
            preview.releaseImage(entry.canvas);
            libraryRows.delete(id);
        }
    }
    const styles=bundle.styles.map(s=>[s.id,s.name]);
    const controlsKey=JSON.stringify([styles,bundle.available,!!running(),photo?.id]);
    list.replaceChildren(...luts.map(l=>{
        const previous=libraryRows.get(l.id);
        const key=controlsKey+JSON.stringify([l.name,l.filename,l.favorite,l.default_style,
            photo?.recipe.lut1_id===l.id,photo?.recipe.lut2_id===l.id]);
        const canvas=previous?.canvas || element('canvas');
        canvas.library=true;
        // Gallery cards always grade with exactly one LUT at full strength.
        const recipe={...defaults,photo_style:bundle.default_photo_style,...photo?.recipe,lut1_id:null,lut2_id:null,lut1_enabled:true,lut1_strength:1,
            lut2_enabled:true,lut2_strength:1};
        Object.assign(recipe,lutSelectionPatch('lut1',l,recipe,[],bundle));
        const source=photo?{...photo,recipe}:{id:'reference',reference,recipe};
        if (previous?.key===key) {
            preview.observe(canvas,source);
            return previous.row;
        }
        const row=element('div','library-item'), name=element('div','name'), title=element('strong','',l.name);
        title.title=l.name;
        const update=guard(async patch=>{
            await api('luts/'+l.id,'PATCH',patch);
            state.luts=await api('luts');
            inspector();library();cards();
        });
        const rename=()=>{
            const field=element('input');
            field.value=l.name;field.setAttribute('aria-label','LUT 显示名称');
            title.replaceWith(field);field.focus();field.select();
            let canceled=false;
            field.onkeydown=e=>{
                if (e.key==='Escape') {e.stopPropagation();e.preventDefault();canceled=true;field.blur();}
                if (e.key==='Enter') {e.preventDefault();field.blur();}
            };
            field.onblur=()=>{const value=field.value.trim();field.replaceWith(title);if (!canceled && value && value!==l.name) update({name:value});};
        };
        const favorite=button('',()=>update({favorite:!l.favorite}),'star');
        favorite.className='favorite';favorite.setAttribute('aria-pressed',l.favorite);
        favorite.setAttribute('aria-label',l.favorite?'取消收藏 '+l.name:'收藏 '+l.name);
        title.ondblclick=rename;
        const filename=element('small','',l.filename);
        filename.title=l.filename;
        name.append(title,filename);
        const editName=button('',rename,'edit');editName.setAttribute('aria-label','重命名 '+l.name);
        const select=element('select','lut-default-style');
        select.setAttribute('aria-label','默认格调 '+l.name);
        const options=[['','默认格调：无'],...styles];
        if (l.default_style && !byId(bundle.styles,l.default_style)) options.push([l.default_style,l.default_style]);
        optionList(select,options,l.default_style || '');
        select.disabled=!bundle.available;
        select.onchange=()=>update({default_style:select.value || null});
        const del=button('删除',()=>confirmInline(del,'确认删除',guard(()=>mutate('luts/'+l.id,{},'DELETE'))));
        del.className='danger';del.disabled=!!running();
        row.dataset.libraryId=l.id;
        const gate=button('',()=>applyLibraryLut(l)),error=element('span','thumb-error','预览不可用');
        gate.className='gate';
        gate.disabled=!photo || !!running();
        gate.title=photo?'点击套用 '+l.name:'导入照片后可套用 '+l.name;
        const occupied=[1,2].filter(n=>photo?.recipe['lut'+n+'_id']===l.id).map(n=>'LUT '+n).join(' / ');
        gate.setAttribute('aria-label',gate.title+(occupied?'，已装入 '+occupied:''));
        gate.append(canvas,error);error.hidden=!!preview.renderer;
        if (occupied) gate.append(element('span','library-slot',occupied));
        preview.observe(canvas,source);
        const caption=element('div','library-caption'),controls=element('div','library-controls');
        caption.append(name,editName,favorite);
        controls.append(select,del);
        row.append(gate,caption,controls);
        libraryRows.set(l.id,{key,row,canvas});
        return row;
    }));
    if (focus && focusedControl>=0) list.querySelector('[data-library-id="'+focus.dataset.libraryId+'"]')
        ?.querySelectorAll('button,select')[focusedControl]?.focus({preventScroll:true});
    if (!luts.length) list.append(element('p','quiet',state.luts.length?'没有符合条件的 LUT':'拖入 33³ .cube 文件，或选择文件夹导入 LUT。'));
}
function presentFinishedBatch() {
    const batch=state.batch_report;
    if (batch?.status==='finished' && batch.batch_id!==lastPresentedBatchId) {
        lastPresentedBatchId=batch.batch_id;
        showExportReport();
    }
}
function showExportReport() {
    const batch=state.batch_report;
    if (!batch) return;
    const dialog=$('batch-report-overlay'), list=$('report-list');
    const failedItems=batch.items.filter(it=>it.status==='failed');
    const c=batch.counts, hasFailures=failedItems.length>0;
    dialog.classList.toggle('has-failures',hasFailures);
    $('report-directory').hidden=!batch.output_dir || (hasFailures && c.success===0);
    list.hidden=!hasFailures;
    if (hasFailures) {
        $('report-heading').textContent=c.success>0?'导出完成（有失败项）':'导出失败';
        $('report-summary').textContent='成功 '+c.success+' 张 · 失败 '+c.failed+' 张'+(c.stopped?' · 已停止 '+c.stopped+' 张':'');
        list.replaceChildren(...failedItems.map(it=>{
            const row=element('article','report-item');
            const back=button('回到该照片',()=>{dialog.close();choose(it.photo_id);changeView('single');});
            back.disabled=!byId(state.queue,it.photo_id);
            row.append(element('strong','',it.name),element('p','',it.error || '导出失败'),back);
            return row;
        }));
        list.scrollTop=0;
    } else {
        const stopped=batch.outcome==='stopped';
        $('report-heading').textContent=stopped?'导出已停止':'导出完成';
        $('report-summary').textContent=stopped?'已完成 '+c.success+' 张，已停止 '+c.stopped+' 张。':'已成功导出 '+c.success+' 张照片。';
        list.replaceChildren();
    }
    if (c.skipped===c.total) {
        $('report-heading').textContent='已全部跳过';
        $('report-summary').textContent=c.skipped+' 张照片的输出文件均重名，未导出新文件。';
    } else if (c.skipped) {
        $('report-summary').textContent+=' 已跳过 '+c.skipped+' 张同名照片。';
    }
    selectDialog('batch-report-overlay');
}

const progressiveImports=new Set();
const pickLabels={photo_files:'导入照片',photo_folder:'导入照片文件夹',lut_files:'导入 .cube 文件',lut_folder:'导入 LUT 文件夹',
    output_dir:'选择输出目录'};
async function picked(kind,paths) {
    if (!paths?.length) return;
    if (kind==='output_dir') {
        await updateSettings({output_dir:paths[0]});
        return;
    }
    if (kind.startsWith('lut')) return {luts:await api('luts/import','POST',{paths})};
    return {photos:await mutate('queue/import',{paths})};
}
function pick(kind) {
    const bridge=native || window.pywebview?.api;
    if (bridge) return guard(async()=>handleImport(await picked(kind,await bridge['pick_'+kind]())))();
    pathKind=kind;
    $('path-title').textContent=pickLabels[kind];
    $('path-label').textContent=kind.endsWith('_files')?'本机文件的完整路径，每行一项':'本机文件夹的完整路径';
    $('paths').value='';
    selectDialog('path-dialog');
}
$('path-dialog').querySelector('form').onsubmit=guard(async e=>{
    const paths=$('paths').value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
    if (!paths.length) return;
    if (!pathKind.endsWith('_files') && paths.length>1) throw Error('请选择一个文件夹。');
    const payload=await picked(pathKind,paths);
    $('path-dialog').close();
    handleImport(payload);
});
// Prevent the form navigation synchronously, before an asynchronous action runs.
$('path-dialog').querySelector('form').addEventListener('submit',e=>e.preventDefault());
function handleImport(payload) {
    if (!payload) return;
    if (payload.error || payload.notice) notice(payload.error || payload.notice);
    if (payload.photos) {
        accept(payload.photos);
        const first=payload.photos.added[0]?.id;
        if (first && !progressiveImports.delete(first)) choose(first);
        const result=payload.photos;
        const duplicates=result.skipped_duplicates.length?' · 重复 '+result.skipped_duplicates.length+' 张':'';
        if (result.rejected?.length) {
            $('photo-import-summary').textContent='已导入 '+result.added.length+' 张 · 不支持 '+result.rejected.length+' 张'+duplicates;
            const errors=$('photo-import-errors');
            errors.replaceChildren(...result.rejected.map(v=>element('li','',v.name+' · '+v.reason)));
            errors.scrollTop=0;
            selectDialog('photo-import-dialog');
        } else if (duplicates) notice('已导入 '+result.added.length+' 张'+duplicates);
    }
    if (payload.luts) {
        state.luts=payload.luts.library;
        inspector();$('library-title').textContent='LUT 库 ('+state.luts.length+')';
        if ($('lut-library-overlay').open) library();
        const {imported,duplicates,rejected}=payload.luts;
        const duplicateSummary=duplicates.length?' · 重复 '+duplicates.length+' 个':'';
        if (rejected.length) {
            $('lut-import-summary').textContent='已导入 '+imported.length+' 个'+duplicateSummary+' · 拒绝 '+rejected.length+' 个';
            const errors=$('lut-import-errors');
            errors.replaceChildren(...rejected.map(v=>element('li','',v.name+' · '+v.reason)));
            errors.scrollTop=0;
            selectDialog('lut-import-dialog');
        } else notice('已导入 '+imported.length+' 个 LUT'+duplicateSummary);
    }
}
function assignSlot(photo,slot,lut) {
    if (!photo || !lut || running() || !['lut1','lut2'].includes(slot)) return;
    const bundle=modelBundle(activeModelId(photo));
    const patch={...lutSelectionPatch(slot,lut,photo.recipe,state.luts,bundle),[slot+'_enabled']:true};
    if (photo.id===activeId) {
        group=byId(bundle.styles,patch.photo_style)?.group || group;
        edit(patch,true);
    } else return mutate('queue/recipes',{photo_ids:[photo.id],patch});
}
function dropTarget(node) {
    return {zone:!!node?.closest('[data-lut-zone]'),slot:node?.closest('[data-lut-slot]')?.dataset.lutSlot,
        photoId:activeId};
}
window.__studioDropTarget=(x,y)=>dropTarget(document.elementFromPoint(x,y));
async function finishDrop(payload,target) {
    handleImport(payload);
    if (target?.slot && payload.luts) {
        const lut=payload.luts.imported[0] || payload.luts.duplicates[0];
        await assignSlot(byId(state.queue,target.photoId),target.slot,lut);
    }
}
window.__studioNativeDrop=guard(async payload=>{
    const target=payload.target;
    await flush();
    if (!state.capabilities) await refresh();
    if (payload.paths) {
        const luts=await picked('lut_files',payload.paths.lut_files);
        const photos=await picked('photo_files',payload.paths.photo_files);
        payload={...luts,...photos};
    }
    await finishDrop(payload,target);
});
for (const payload of window.__studioPendingDrops || []) window.__studioNativeDrop(payload);
delete window.__studioPendingDrops;
let highlighted;
function highlightDrop(node) {
    if (node===highlighted) return;
    highlighted?.classList.remove('drop-target');
    highlighted=node;highlighted?.classList.add('drop-target');
}
document.addEventListener('dragover',e=>{
    e.preventDefault();
    if (!e.dataTransfer.types.includes('Files')) return;
    const slot=e.target.closest('[data-lut-slot]');
    highlightDrop(slot || ($('lut-library-overlay').open ? $('lut-library-overlay') : view==='grid'?$('grid-view'):$('stage')));
});
document.addEventListener('dragleave',e=>{if (!e.relatedTarget) highlightDrop(null);});
document.addEventListener('dragend',()=>highlightDrop(null));
window.addEventListener('blur',()=>highlightDrop(null));
document.addEventListener('drop',e=>{
    e.preventDefault();highlightDrop(null);
    if (window.pywebview?.api) return;
    const target=dropTarget(e.target),files=[...e.dataTransfer.files];
    const cubes=files.filter(file=>file.name.toLowerCase().endsWith('.cube'));
    guard(async()=>{
        const combined={imported:[],duplicates:[],rejected:[],library:state.luts};
        for (const file of cubes) {
            const res=await fetch('/api/luts/upload?'+new URLSearchParams({name:file.name}),
                {method:'POST',headers:{'X-Studio-Token':token},body:file});
            const result=await res.json();
            if (!res.ok) {combined.rejected.push({name:file.name,reason:result.error});continue;}
            combined.library=result.library;
            for (const key of ['imported','duplicates','rejected']) combined[key].push(...result[key]);
        }
        if (cubes.length) await finishDrop({luts:combined},target);
        if (files.length!==cubes.length || !files.length) pick(target.zone?'lut_files':'photo_files');
    })();
});
document.querySelectorAll('[data-open="library"]').forEach(b=>b.onclick=openLibrary);
document.querySelectorAll('[data-pick]').forEach(b=>b.onclick=()=>pick(b.dataset.pick));
document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>changeView(b.dataset.view));
document.querySelectorAll('[data-selection]').forEach(b=>b.onclick=()=>selectMany(b.dataset.selection));
$('pipeline-exif').onclick=$('native-model').onclick=$('identity').onclick=()=>{fillExif();selectDialog('exif');};
$('apply-selected').onclick=guard(()=>sync(false));$('sync').onclick=guard(()=>sync(true));
$('reset').onclick=guard(()=>reset(activeId));
$('undo-sync').onclick=guard(()=>mutate('queue/recipes/undo'));
$('undo-queue').onclick=guard(()=>mutate('queue/undo'));
$('remove').onclick=guard(()=>remove([...selected]));
$('clear').onclick=e=>confirmInline(e.currentTarget,'确认清空',guard(()=>mutate('queue/clear')));
$('stop').onclick=e=>confirmInline(e.currentTarget,'确认停止',guard(()=>mutate('export/stop')));
$('open-output').onclick=guard(()=>reveal(state.settings.output_dir));
$('report-directory').onclick=guard(()=>reveal(state.batch_report.output_dir));
$('export').onclick=guard(async()=>{
    const photo_ids=exportTargetIds();
    if (!photo_ids.length || running()) return;
    $('export').disabled=true;
    try {
        const {conflicts}=await mutate('export/start',{photo_ids});
        if (!conflicts) return;
        const dialog=$('collision-dialog');
        $('collision-summary').textContent='有 '+conflicts.count+' 张照片的输出文件重名（'+conflicts.example+'）。自动编号会保留两个版本，跳过将不导出这些照片。选择仅对本次导出生效。';
        dialog.returnValue='';
        const closed=new Promise(resolve=>dialog.addEventListener('close',resolve,{once:true}));
        selectDialog(dialog.id);
        await closed;
        const collision=dialog.returnValue;
        if (collision==='rename' || collision==='skip') await mutate('export/start',{photo_ids,collision});
    } finally {exportUI();}
});
$('collapse').onclick=()=>{
    const collapsed=$('filmstrip').classList.toggle('collapsed');
    $('collapse').setAttribute('aria-expanded',!collapsed);$('collapse').setAttribute('aria-label',collapsed?'展开胶片带':'收起胶片带');
};
$('frames').addEventListener('wheel',e=>{
    if (Math.abs(e.deltaY)>Math.abs(e.deltaX)) {e.preventDefault();$('frames').scrollLeft+=e.deltaY*(e.deltaMode===1?16:1);}
},{passive:false});
segments('grid-filters',{all:'全部',edited:'已调色',pending:'待导出',failed:'失败'},key=>{gridFilter=key;pressed('grid-filters',key);cards();});
pressed('grid-filters',gridFilter);
document.addEventListener('pointerdown',e=>{
    if (!$('preview-info-popover').hidden && !e.target.closest('#preview-info,#preview-info-popover'))
        preview.setInfoOpen(false);
    if (!e.target.closest('#context')) $('context').hidden=true;
    if (openLutSlot && !lutMenu.contains(e.target) && !lutTrigger.contains(e.target)) closeLutMenu();
});
document.addEventListener('keydown',e=>{
    const key=e.key.toLowerCase(), mod=e.metaKey || e.ctrlKey;
    if (key==='escape' && !$('preview-info-popover').hidden) {
        e.preventDefault();
        preview.setInfoOpen(false);
        $('preview-info').focus({preventScroll:true});
        return;
    }
    const textEditing=e.target.closest?.('input:not([type=range],[type=checkbox]),textarea,[contenteditable=true]');
    if (mod && key==='z' && !e.altKey) {
        if (textEditing || document.querySelector('dialog[open]')) return;
        e.preventDefault();
        if (!e.repeat && !running()) {
            if (e.shiftKey) {
                if (state.can_redo) guard(runHistory)('history/redo');
            } else if (state.can_undo || dirty.size || unacknowledged.size) guard(runHistory)('history/undo');
        }
        return;
    }
    if (openLutSlot) return;
    if (key==='escape') {
        if (document.querySelector('.armed')) {e.preventDefault();cancelConfirm();}
        else if (document.querySelector('dialog[open]')) return;
        else if (preview.wbPicking) preview.setPicking(false);
        else if (preview.loupeActive) $('toggle-loupe').click();
        else if (!$('context').hidden) {$('context').hidden=true;e.preventDefault();}
        return;
    }
    const editing=textEditing || e.target.closest?.('select');
    if (editing) return;
    if (document.querySelector('.small-dialog[open]')) return;
    if (mod && key==='l') {e.preventDefault();if (!e.repeat) openLibrary();return;}
    if (document.querySelector('dialog[open]')) return;
    if (mod) {
        if (e.shiftKey || e.altKey) return;
        const actions={o:()=>pick('photo_files'),a:()=>{selected=new Set(state.queue.map(p=>p.id));cards();inspector();exportUI();},
            enter:()=>$('export').click()};
        if (actions[key]) {e.preventDefault();if (!e.repeat) actions[key]();}
    } else if (!e.altKey && !e.shiftKey && view==='single' && active() && !$('hud').hidden &&
        !e.target.closest?.('input,select,textarea,[role=slider],#wb-field') && ['h','j','m','s','a'].includes(key)) {
        e.preventDefault();
        if (e.repeat) return;
        if (key==='a') preview.holdSnapshot(true);
        else $(({h:'toggle-histogram',j:'toggle-clipping',m:'toggle-loupe',s:'split'})[key]).click();
    } else if (key===' ' || key==='\\') {
        if (key===' ' && e.target.closest?.('button,input,select,summary')) return;
        e.preventDefault();if (view==='single' && active()) preview.hold(true);
    }
    else if (key==='arrowleft' || key==='arrowright') {
        if (e.target.matches?.('input[type=range]')) return;
        e.preventDefault();
        const i=state.queue.findIndex(p=>p.id===activeId)+(key==='arrowleft'?-1:1);
        if (state.queue[i]) choose(state.queue[i].id);
    } else if (key==='delete' || key==='backspace') {if (e.target.closest?.('input,textarea,select,#inspector')) return;e.preventDefault();if (!running() && !e.repeat) guard(remove)([...selected]);}
});
document.addEventListener('keyup',e=>{if (e.key.toLowerCase()==='a') preview.holdSnapshot(false);if (e.key===' ' || e.key==='\\') preview.hold(false);});

function live() {
    const stream=new EventSource('/api/events?token='+encodeURIComponent(token));
    // Buffer events while taking a reconnect snapshot. Replay in delivery order.
    let backlog=null;
    stream.onopen=guard(async()=>{
        const pending=[];backlog=pending;
        try {if (!sliderDragging) await flush();await refresh();}
        catch (err) {if (backlog===pending) backlog=null;throw err;}
        if (backlog===pending) {backlog=null;pending.forEach(([name,data])=>applyEvent(name,data));}
    });
    for (const name of ['import_progress','export_started','export_stopping','photo_stage','photo_result','export_finished'])
        stream.addEventListener(name,e=>{
            const data=JSON.parse(e.data);
            if (backlog) backlog.push([name,data]); else applyEvent(name,data);
        });
    return stream;
}
function applyEvent(name,data) {
    if (name==='import_progress') {
        const incoming=data.added.filter(p=>!positions.has(p.id));
        if (!incoming.length) return;
        if (data.first) {
            activeId=anchor=incoming[0].id;
            selected=new Set([activeId]);
            progressiveImports.add(activeId);
        }
        accept({queue:[...state.queue,...incoming]});
        return;
    }
    if (name==='export_started' || name==='export_finished') {
        if (name==='export_started' && data.batch_report.batch_id===state.batch_report?.batch_id) return;
        accept(data);
        if (name==='export_finished') presentFinishedBatch();
        return;
    }
    if (!state.batch_report || !running()) return;
    if (name==='photo_result') {
        const item=itemFor(data.photo_id);
        if (item) {
            const c=state.batch_report.counts;
            if (item.status in c) c[item.status]--;
            Object.assign(item,data);
            if (item.status in c) c[item.status]++;
        }
    } else {
        state.export_state=data;
        if (data.photo_id && itemFor(data.photo_id)) itemFor(data.photo_id).status='running';
    }
    exportUI();
    if (name==='photo_result' || name==='photo_stage') {
        const p=byId(state.queue,data.photo_id);
        if (p) updateCardLabels(p);
        if (view==='grid' && gridFilter!=='all') cards();
    }
}
live();
