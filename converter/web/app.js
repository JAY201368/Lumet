import {Preview} from './preview.js';
import {$,element,icon,button,segments,pressed,optionList,keyValues,cancelConfirm,confirmInline,notice,signed,frameNumber,clamp} from './ui.js';

const token = document.querySelector('meta[name="studio-token"]').content;
async function request(path, method='GET', data) {
    const headers = {'X-Studio-Token':token};
    if (data !== undefined) headers['Content-Type'] = 'application/json';
    const res = await fetch('/api/'+path,{method,headers,body:JSON.stringify(data)});
    if (!res.ok) throw Error((await res.json()).error || res.statusText);
    return res;
}
const api = async (...args)=>(await request(...args)).json();
const defaults = {profile:'auto',photo_style:'standard',lut1_id:null,lut1_enabled:true,lut1_strength:1,
    lut2_id:null,lut2_enabled:true,lut2_strength:1,exposure_ev:0,wb_temp:0,wb_tint:0,sharpness:50,noise_reduction:50};
const modes = {jpg_only:'仅 JPG',rw2_and_jpg:'RW2 + JPG',rw2_only:'仅 RW2'};
const profiles = {auto:'自动',daylight:'日光',lowlight:'暖光'};
const statuses = {pending:'待导出',running:'导出中',success:'成功',failed:'失败',stopped:'已停止'};
const state = {queue:[],luts:[],presets:[],export_state:{},batch_report:null,settings:{},bundle:{available:false,styles:[]}};
let activeId,anchor,view='single',group='standard',gridFilter='all',libraryFilter='all',reportFilter='all',selectedPreset='';
let selected = new Set(), importFeedback, pathKind, native = window.pywebview?.api;
const meta = new Map(), metaLoading = new Set(), previewErrors = new Set();
const active = ()=>state.queue.find(p=>p.id===activeId);
const running = ()=>state.export_state.running;
const itemFor = id=>items.get(id);
let items = new Map();
let positions = new Map();
const frame = id=>frameNumber(positions.get(id) ?? 0);
const byId = (records,id)=>records.find(v=>v.id===id);
const guard = fn=>(...args)=>Promise.resolve().then(()=>fn(...args)).catch(err=>notice(err.message));
document.querySelectorAll('[data-icon]').forEach(el=>el.prepend(icon(el.dataset.icon)));
window.addEventListener('pywebviewready',()=>native=window.pywebview.api);

const preview = new Preview(request,async(photo,base)=>{
    if (activeId===photo.id) identity(base);
    if (meta.has(photo.id) || metaLoading.has(photo.id)) return;
    metaLoading.add(photo.id);
    try {
        meta.set(photo.id,await api('photo/'+photo.id+'/meta'));
        if (photo.id===activeId) {identity();if ($('exif').open) fillExif();}
    } catch(err) {if ($('exif').open) notice(err.message);}
    finally {metaLoading.delete(photo.id);}
}, (id, failed)=>{
    if (previewErrors.has(id) === failed) return;
    if (failed) previewErrors.add(id); else previewErrors.delete(id);
    if (view==='grid' && gridFilter==='failed') cards();
});

// Serialize writes. Slider events only edit the local model until the quiet period ends.
let writes = Promise.resolve(), saveTimer;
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
            await api('queue/recipes','POST',{photo_ids:[id],patch});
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
        // SSE can complete a short RW2 pass before the start request returns.
        if (path === 'export/start' || path === 'export/stop') {
            const snapshot=await api('export/status');
            accept(snapshot);
        } else accept(result);
        return result;
    });
}
function edit(patch, immediate=false) {
    const p = active();
    if (!p || running()) return;
    Object.assign(p.recipe,patch);
    p.customized = Object.entries(defaults).some(([k,v])=>v!==p.recipe[k]);
    const pending={...unacknowledged.get(p.id),...patch};
    dirty.set(p.id,pending);
    unacknowledged.set(p.id,pending);
    clearTimeout(saveTimer);
    if (immediate) guard(flush)();
    else saveTimer = setTimeout(guard(flush),180);
    preview.load(p,state.bundle);
    preview.scheduleThumbs();
    updateSliders();
    if (immediate) {inspector();cards();}
    else updateCardLabels(p);
}
function accept(data) {
    const staleBatch=data.batch_report?.status==='running' && state.batch_report?.status==='finished'
        && data.batch_report.batch_id===state.batch_report.batch_id;
    for (const key of Object.keys(state)) {
        if (key in data && !(staleBatch && (key==='batch_report' || key==='export_state'))) state[key]=data[key];
    }
    for (const key of ['can_undo_queue','can_undo_recipes']) if (key in data) state[key]=data[key];
    if (data.library) state.luts=data.library;
    if (data.queue) {
        positions=new Map(data.queue.map((p,i)=>[p.id,i]));
        for (const p of state.queue) {
            const pending=unacknowledged.get(p.id);
            if (pending) {
                Object.assign(p.recipe,pending);
                p.customized=Object.entries(defaults).some(([k,v])=>v!==p.recipe[k]);
            }
        }
        const ids = new Set(state.queue.map(p=>p.id));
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
    if (!data.bundle.available && data.settings.output_mode!=='rw2_only' && !data.export_state.running)
        Object.assign(data,await api('settings','PATCH',{output_mode:'rw2_only'}));
    accept(data);
}
function paint() {
    const p = active();
    $('library-title').textContent='LUT 库 ('+state.luts.length+')';
    const ready = state.bundle.available;
    $('readiness').replaceChildren(element('span','dot '+(ready?'success':'warning')),
        element('span','',ready?'S5M2 格调资源已就绪（'+state.bundle.styles.length+' 种）':'尚未找到 S5M2 格调资源'));
    if (!ready) $('readiness').append(button('定位 LUMIX Lab.app',()=>pick('lumix_bundle')));
    preview.load(p,state.bundle);
    identity(); inspector(); cards(); exportUI();
    if ($('lut-library-overlay').open) library();
    if ($('batch-report-overlay').open) report();
}
function identity(base) {
    const p=active();
    $('identity').hidden=!p;
    if (!p) return;
    const m=meta.get(p.id), size=m?.output_size || (base?[base.outW,base.outH]:null);
    const label=[frame(p.id)+' / '+frameNumber(state.queue.length-1),p.name,size?.join('×'),
        (m?.iso || base?.iso)?'ISO '+(m?.iso || base.iso):null,m?.aperture,m?.shutter].filter(Boolean).join(' · ');
    $('identity').textContent=label;
    $('identity').title=label;
}
function fillExif() {
    const p=active(), m=meta.get(p?.id) || {};
    $('exif').querySelector('dl').replaceWith(keyValues([['文件',p?.name],['相机',m.camera],['镜头',m.lens],
        ['尺寸',m.output_size?.join(' × ')],['ISO',m.iso],['光圈',m.aperture],['快门',m.shutter],
        ['焦距',m.focal_length],['等效焦距',m.focal_length_35mm],['拍摄时间',m.taken_at],['路径',p?.path]]));
}
function choose(id,event={}) {
    if (!byId(state.queue,id)) return;
    if (event.shiftKey && anchor) {
        const list=view==='grid'?state.queue.filter(gridMatch):state.queue;
        const indexes=[list.findIndex(p=>p.id===anchor),list.findIndex(p=>p.id===id)].sort((a,b)=>a-b);
        if (!event.metaKey && !event.ctrlKey) selected.clear();
        list.slice(Math.max(0,indexes[0]),indexes[1]+1).forEach(p=>selected.add(p.id));
    } else if (event.metaKey || event.ctrlKey) {
        if (selected.has(id)) selected.delete(id); else selected.add(id);
        anchor=id;
    } else { selected=new Set([id]); anchor=id; }
    activeId=id;
    group=byId(state.bundle.styles,active()?.recipe.photo_style)?.group || group;
    paint();
    $('frames').querySelector('[data-photo="'+id+'"]')?.scrollIntoView({block:'nearest',inline:'nearest'});
}
function changeView(next) {
    view=next;
    $('stage').hidden=view!=='single';
    $('grid-view').hidden=view!=='grid';
    $('filmstrip').classList.toggle('grid-bar',view==='grid');
    document.querySelectorAll('[data-view]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.view===view));
    cards();preview.frame();preview.scheduleThumbs();
}
function selectMany(mode) {
    const ids=(view==='grid'?state.queue.filter(gridMatch):state.queue).map(p=>p.id);
    if (mode==='all') selected=new Set(ids);
    if (mode==='none') selected.clear();
    if (mode==='invert') selected=new Set(ids.filter(id=>!selected.has(id)));
    inspector();cards();
}
function gridMatch(p) {
    const status=itemFor(p.id)?.status;
    if (gridFilter==='edited') return p.customized;
    if (gridFilter==='failed') return status==='failed' || previewErrors.has(p.id);
    if (gridFilter==='pending') return !status || status==='pending' || status==='stopped' || (status==='success' && recipeChanged(p));
    return true;
}
function recipeChanged(p) {
    const summary=itemFor(p.id)?.recipe_summary;
    if (!summary) return false;
    return Object.entries(p.recipe).some(([k,v])=>k.endsWith('_id') ?
        (byId(state.luts,v)?.name || null)!==summary[k.replace('_id','_name')] : summary[k]!==v);
}
function look(recipe, snapshot=false) {
    const names=[snapshot?recipe.photo_style_name:byId(state.bundle.styles,recipe.photo_style)?.name];
    for (const n of [1,2]) {
        const prefix='lut'+n, name=snapshot?recipe[prefix+'_name']:byId(state.luts,recipe[prefix+'_id'])?.name;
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
        const list=state.queue.filter(gridMatch);
        reconcileCards($('grid'),list,true);
        $('grid-empty').hidden=Boolean(list.length);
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
    const commands=[['应用当前调色到选中项',()=>sync(false),selected.size<2],['同步当前调色到全部',()=>sync(true),state.queue.length<2],
        ['重置为默认参数',()=>reset(id)],['在 Finder 中显示源文件',()=>reveal(byId(state.queue,id).path,true)],
        ['从队列移除',()=>remove(selected.has(id)?[...selected]:[id])]];
    menu.replaceChildren(...commands.map(([label,action,disabled])=>{
        const b=button(label,guard(()=>{menu.hidden=true;return action();}));
        b.disabled=!!disabled || (running() && !label.includes('Finder'));
        b.setAttribute('role','menuitem');return b;
    }));
    menu.hidden=false;
    menu.style.left=clamp(e.clientX,0,innerWidth-menu.offsetWidth)+'px';
    menu.style.top=clamp(e.clientY,0,innerHeight-menu.offsetHeight)+'px';
    menu.querySelector('button:not(:disabled)')?.focus();
}
const remove=ids=>ids.length && mutate('queue/remove',{photo_ids:ids});
const sync=all=>active() && mutate('queue/recipes',{photo_ids:all?state.queue.map(p=>p.id):[...selected],patch:{...active().recipe},record_undo:true});
const reset=id=>mutate('queue/recipes',{photo_ids:[id],patch:defaults});
const reveal=(path,select=false)=>api('os/reveal','POST',{path,select});
const updateSettings=async patch=>{
    await mutate('settings',patch,'PATCH');
    if (!state.bundle.available && state.settings.output_mode!=='rw2_only') await mutate('settings',{output_mode:'rw2_only'},'PATCH');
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
    title.ondblclick=input.ondblclick=e=>{e.preventDefault();input.value=defaultValue;set(defaultValue,true);};
    sliders.set(key,{input,readout,min,max,format});
}
function updateSliders() {
    const p=active(), r=p?.recipe || defaults;
    sliders.forEach(({input,readout,min,max,format},key)=>{
        const v=key==='jpeg_quality'?state.settings.jpeg_quality:key.startsWith('lut')?Math.round(r[key]*100):r[key];
        input.value=v;
        input.style.setProperty('--pct',(v-min)/(max-min)*100+'%');
        input.disabled=Boolean(running() || (!p && key!=='jpeg_quality'));
        readout.value=format(v);
    });
    $('advanced-summary').textContent=profiles[r.profile]+'校准 · 锐度 '+r.sharpness+' · 降噪 '+r.noise_reduction+' · JPG '+state.settings.jpeg_quality;
}
for (const n of [1,2]) {
    const key='lut'+n, slot=element('div','slot'), row=element('div','row'), label=element('label','','LUT '+n);
    const enabled=element('input'), select=element('select');
    enabled.type='checkbox'; enabled.id=key+'-enabled';
    enabled.onchange=()=>edit({[key+'_enabled']:enabled.checked},true);
    label.prepend(enabled);select.id=key+'-select'; select.setAttribute('aria-label','LUT '+n+' 选择');
    select.onchange=()=>edit({[key+'_id']:select.value || null},true);
    const clear=button('',()=>edit({[key+'_id']:null},true),'close');
    clear.setAttribute('aria-label','清除 LUT '+n);clear.id=key+'-clear';
    const chosen=element('div','lut-choice'), star=icon('star');
    star.id=key+'-favorite';star.setAttribute('hidden','');chosen.append(star,select);
    row.append(label,chosen,clear);slot.append(row);$('slots').append(slot);
    slider(slot,key+'_strength','LUT '+n+' 强度',0,100,1,100,v=>v+'%');
}
slider($('adjustments'),'exposure_ev','曝光',-3,3,.05,0,v=>(v>0?'+':'')+Number(v).toFixed(2)+' EV');
slider($('adjustments'),'wb_temp','色温',-100,100,1,0,signed);
slider($('adjustments'),'wb_tint','色调',-100,100,1,0,signed);
slider($('detail-sliders'),'sharpness','清晰度',0,100,1,50,String,'导出时 Metal 执行');
slider($('detail-sliders'),'noise_reduction','六段降噪',0,100,1,50,String,'导出时 Metal 执行');
slider($('detail-sliders'),'jpeg_quality','JPG 质量',70,100,1,95,String);
segments('profiles',profiles,key=>edit({profile:key},true));
segments('collision',{rename:'自动编号',error:'跳过报错'},guard(key=>updateSettings({collision:key})));
segments('modes',modes,guard(key=>updateSettings({output_mode:key})));
segments('style-group',{standard:'常用',cinema:'电影·Log',monochrome:'黑白'},key=>{group=key;inspector();});
function inspector() {
    const p=active(), r=p?.recipe || defaults, locked=!p || running();
    $('scope').textContent=!p?'尚未选择照片':selected.size>1?'当前预览：'+frame(p.id)+'（已多选 '+selected.size+' 张）':'正在编辑：'+frame(p.id)+' · '+p.name;
    $('scope').title=p?.path || '';
    $('apply-selected').textContent='应用到选中 ('+selected.size+')';
    $('apply-selected').disabled=locked || selected.size<2;
    $('sync').disabled=locked || state.queue.length<2;
    $('reset').disabled=$('save-preset').disabled=$('preset').disabled=!!locked;
    $('undo-sync').hidden=!state.can_undo_recipes;$('undo-sync').disabled=!!running();
    optionList($('preset'),[['','选择预设'],...state.presets.map(v=>[v.id,v.name])],selectedPreset);
    pressed('profiles',r.profile);pressed('collision',state.settings.collision);
    for (const b of $('profiles').children) b.disabled=locked || p.source_kind!=='nef';
    for (const b of $('collision').children) b.disabled=!!running();
    const styles=state.bundle.styles;
    $('style-group').hidden=$('styles').hidden=!state.bundle.available;
    pressed('style-group',group);
    const styleSet=styles.filter(s=>s.group===group);
    const key=JSON.stringify(styleSet);
    if ($('styles').dataset.key!==key) {
        $('styles').dataset.key=key;
        $('styles').replaceChildren(...styleSet.map(s=>{
            const b=button(s.name,()=>edit({photo_style:s.id},true));
            b.dataset.value=s.id;
            b.onpointerenter=()=>{if (active() && !running()) preview.load({...active(),recipe:{...active().recipe,photo_style:s.id}},state.bundle);};
            b.onpointerleave=()=>preview.load(active(),state.bundle);
            return b;
        }));
    }
    pressed('styles',r.photo_style);
    for (const b of $('styles').children) b.disabled=!!locked;
    $('style-notice').hidden=state.bundle.available;
    if (!state.bundle.available) $('style-notice').replaceChildren(element('p','','缺少 S5M2 格调资源，当前使用中性 sRGB 预览。'),button('定位 LUMIX Lab.app',()=>pick('lumix_bundle')));
    for (const n of [1,2]) {
        const key='lut'+n, select=$(key+'-select');
        const options=[['','不使用 LUT'],...state.luts.map(l=>[l.id,(l.favorite?'收藏 · ':'')+l.name])];
        optionList(select,options,r[key+'_id']);
        $(key+'-favorite').toggleAttribute('hidden',!byId(state.luts,r[key+'_id'])?.favorite);
        $(key+'-enabled').checked=r[key+'_enabled'];
        select.disabled=$(key+'-enabled').disabled=!!locked;
        $(key+'-clear').disabled=locked || !r[key+'_id'];
    }
    updateSliders();
    $('bundle-path').textContent=$('bundle-path').title=state.settings.lumix_bundle;
}

function outcome(batch) {
    if (!batch) return '';
    if (batch.status==='running') return '导出中';
    if (batch.outcome==='stopped') return '已停止';
    if (batch.counts.failed) return batch.counts.success?'部分失败':'导出失败';
    return '已完成';
}
function exportUI() {
    const batch=state.batch_report, exp=state.export_state, busy=!!exp.running;
    pressed('modes',state.settings.output_mode);
    for (const b of $('modes').children) {
        const missing=b.dataset.value!=='rw2_only' && !state.bundle.available;
        b.disabled=busy || missing;b.title=missing?'请先定位 LUMIX Lab.app 以导出 JPG':'';
    }
    document.querySelectorAll('[data-pick]').forEach(b=>b.disabled=busy && !b.dataset.pick.startsWith('lut'));
    const path=state.settings.output_dir || '';
    $('output-path').title=path;
    $('output-path').textContent=path.length>32?path.slice(0,10)+'…'+path.slice(-21):path;
    const repeated=batch?.status==='finished' && batch.items.length===state.queue.length && state.queue.every(p=>items.has(p.id));
    $('export').querySelector('span').textContent=(repeated?'重新导出':'开始导出')+'（'+state.queue.length+' 张）';
    $('export').disabled=!state.queue.length || busy;
    $('export').hidden=busy;$('export-progress').hidden=!busy;
    $('batch-banner').hidden=!batch || busy;
    $('report-title').replaceChildren();
    if (!batch) {$('report-title').textContent='批次报告';return;}
    const c=batch.counts;
    $('report-title').append(element('span','dot '+(busy?'running':c.failed?'failed':c.stopped?'warning':'success')),
        document.createTextNode(' 批次报告 · '+(c.success+c.failed+c.stopped)+'/'+c.total));
    if (busy) {
        const idx=batch.items.findIndex(i=>i.photo_id===exp.photo_id);
        $('progress-label').textContent=exp.stopping?'正在完成当前照片…':'第 '+(Math.max(0,idx)+1)+' / '+c.total+' 张 · '+(exp.stage || '准备导出');
        $('percent').value=Math.round(exp.progress*100)+'%';
        $('export-progress').querySelector('progress').value=exp.progress;
        $('stop').disabled=exp.stopping;
    } else {
        $('batch-banner').replaceChildren(element('span','',outcome(batch)+' · 成功 '+c.success+(c.failed?' / 失败 '+c.failed:'')),
            button('查看报告',()=>openOverlay('report')),button('打开目录',guard(()=>reveal(batch.output_dir))));
    }
}
function selectDialog(id) {
    cancelConfirm();$('context').hidden=true;
    const d=$(id);
    if (!d.open) d.showModal();
    const anchor=id==='exif' ? $('identity') : id==='preset-dialog' ? $('save-preset') : null;
    if (anchor) {
        const r=anchor.getBoundingClientRect();
        d.style.left=clamp(r.right-d.offsetWidth,8,innerWidth-d.offsetWidth-8)+'px';
        d.style.top=clamp(r.bottom+6,8,innerHeight-d.offsetHeight-8)+'px';
    }
}
function openOverlay(which) {
    const id=which==='library'?'lut-library-overlay':'batch-report-overlay';
    const other=$(which==='library'?'batch-report-overlay':'lut-library-overlay');
    if (other.open) other.close();
    if ($(id).open) {$(id).close();return;}
    selectDialog(id);
    if (which==='library') library();else report();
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
function importBanner() {
    const banner=$('import-feedback');
    banner.hidden=!importFeedback;
    if (!importFeedback) return;
    const {imported,duplicates,rejected}=importFeedback;
    banner.replaceChildren(element('strong','','已导入 '+imported.length+' 个 · 重复 '+duplicates.length+' 个 · 拒绝 '+rejected.length+' 个'));
    if (rejected.length) {
        const details=element('details'), list=element('ul');
        list.append(...rejected.map(v=>element('li','',v.name+' · '+v.reason)));
        details.append(element('summary','','查看拒绝原因'),list);banner.append(details);
    }
}
function library() {
    pressed('lut-filters',libraryFilter);
    const query=$('lut-search').value.trim().toLocaleLowerCase();
    const luts=state.luts.filter(v=>(libraryFilter!=='favorite' || v.favorite) && (v.name+' '+v.filename).toLocaleLowerCase().includes(query));
    importBanner();
    const list=$('library-list');
    list.replaceChildren(...luts.map(l=>{
        const row=element('div','library-item'), name=element('div','name'), title=element('strong','',l.name);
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
        name.append(title,element('small','',l.filename+' · 输入域 '+l.domain_min.join(', ')+' → '+l.domain_max.join(', ')));
        const editName=button('',rename,'edit');editName.setAttribute('aria-label','重命名 '+l.name);
        row.append(favorite,name,editName);
        for (const n of [1,2]) {
            const assign=button('设为 LUT '+n,()=>{
                edit({['lut'+n+'_id']:l.id,['lut'+n+'_enabled']:true},true);
                notice('已将 '+l.name+' 设为 LUT '+n);
            });
            assign.disabled=!active() || running();row.append(assign);
        }
        const del=button('删除',()=>confirmInline(del,'确认删除',guard(()=>mutate('luts/'+l.id,{},'DELETE'))));
        del.className='danger';del.disabled=!!running();row.append(del);
        return row;
    }));
    if (!luts.length) list.append(element('p','quiet',state.luts.length?'没有符合条件的 LUT':'拖入 33³ .cube 文件，或选择文件夹导入 LUT。'));
}
segments('report-filters',{all:'全部',success:'成功',warning:'有提示',failed:'失败'},key=>{reportFilter=key;report();});
function report() {
    const batch=state.batch_report;
    pressed('report-filters',reportFilter);
    const summary=$('report-summary'), list=$('report-list');
    $('report-directory').disabled=!batch;
    if (!batch) {
        summary.textContent='尚无批次报告';list.replaceChildren(element('p','quiet','开始导出后，可在这里查看每张照片的结果。'));return;
    }
    const c=batch.counts;
    summary.replaceChildren(element('strong','',outcome(batch)+' · 共 '+c.total+' 张'),
        element('p','','成功 '+c.success+' · 有提示 '+batch.items.filter(i=>i.warnings?.length).length+' · 失败 '+c.failed+' · 已停止 '+c.stopped),
        element('p','mono','开始 '+batch.started_at+(batch.finished_at?' · 结束 '+batch.finished_at:'')),
        element('p','path',modes[batch.output_mode]+' · '+batch.output_dir));
    const existing=new Map([...list.querySelectorAll('.report-item')].map(el=>[el.dataset.photoId,el]));
    list.querySelector('.quiet')?.remove();
    let index=0;
    for (const it of batch.items) {
        if (reportFilter==='warning'?!it.warnings?.length:reportFilter!=='all' && it.status!==reportFilter) continue;
        const previous=existing.get(it.photo_id);
        existing.delete(it.photo_id);
        const present=Boolean(byId(state.queue,it.photo_id));
        const signature=JSON.stringify([batch.batch_id,it.status,it.elapsed_seconds,present]);
        if (previous?.dataset.signature===signature) {index++;continue;}
        const row=element('article','report-item'), details=element('details'), head=element('summary');
        row.dataset.photoId=it.photo_id;row.dataset.signature=signature;
        details.dataset.id=it.photo_id;details.open=previous?.querySelector('details').open || false;
        const r=it.recipe_summary, result=it.result || {};
        head.append(element('strong','',it.name),element('small','',look(r,true)),element('span','tag '+it.status,statuses[it.status]),
            element('output','',it.elapsed_seconds==null?'':it.elapsed_seconds.toFixed(2)+' s'));
        const pairs=[['源文件',it.source],['格式',it.source_kind.toUpperCase()],['照片格调',r.photo_style_name],
            ['颜色校准',profiles[r.profile]],['曝光',signed(r.exposure_ev)+' EV'],['白平衡','色温 '+signed(r.wb_temp)+' · 色调 '+signed(r.wb_tint)],
            ['清晰度 / 降噪',r.sharpness+' / '+r.noise_reduction],['ISO',result.iso],['源文件 SHA-256',result.source_sha256],
            ['输出 SHA-256',result.output_sha256]];
        for (const n of [1,2]) {
            const prefix='lut'+n;
            pairs.push(['LUT '+n,r[prefix+'_name']?r[prefix+'_name']+' · '+Math.round(r[prefix+'_strength']*100)+'% · '+(r[prefix+'_enabled']?'启用':'停用'):'不使用 LUT']);
        }
        const back=button('回到该照片调色',()=>{$('batch-report-overlay').close();choose(it.photo_id);changeView('single');});
        back.disabled=!byId(state.queue,it.photo_id);
        details.append(head,keyValues(pairs),back);row.append(details);
        const outputs=new Set([result.jpg_output,result.rw2_output,result.output].filter(Boolean));
        if (outputs.size) {
            const links=element('div','report-outputs');
            for (const path of outputs) links.append(button(path.split('/').pop(),guard(()=>reveal(path,true)),'external'));
            row.append(links);
        }
        if (it.error) row.append(element('p','report-note failed',it.error));
        for (const warning of it.warnings || []) row.append(element('p','report-note warning',warning));
        if (previous) previous.replaceWith(row);
        else list.insertBefore(row,list.children[index] || null);
        index++;
    }
    for (const el of existing.values()) el.remove();
    if (!list.children.length) list.append(element('p','quiet','没有符合条件的记录'));
}

const pickLabels={photo_files:'导入照片',photo_folder:'导入照片文件夹',lut_files:'导入 .cube 文件',lut_folder:'导入 LUT 文件夹',
    output_dir:'选择输出目录',lumix_bundle:'定位 LUMIX Lab.app'};
async function picked(kind,paths) {
    if (!paths?.length) return;
    if (kind==='output_dir' || kind==='lumix_bundle') return updateSettings({[kind]:paths[0]});
    if (kind.startsWith('lut')) {
        const result=await api('luts/import','POST',{paths});
        handleImport({luts:result});
    } else {
        const result=await mutate('queue/import',{paths});
        handleImport({photos:result});
    }
}
function pick(kind) {
    const bridge=native || window.pywebview?.api;
    if (bridge) return guard(async()=>picked(kind,await bridge['pick_'+kind]()))();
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
    await picked(pathKind,paths);
    $('path-dialog').close();
});
// Prevent the form navigation synchronously, before an asynchronous action runs.
for (const dialog of ['path-dialog','preset-dialog']) $(dialog).querySelector('form').addEventListener('submit',e=>e.preventDefault());
function handleImport(payload) {
    if (payload.error || payload.notice) notice(payload.error || payload.notice);
    if (payload.photos) {
        accept(payload.photos);
        if (payload.photos.added.length) choose(payload.photos.added[0].id);
        const result=payload.photos;
        if (result.skipped_duplicates.length || result.unsupported.length)
            notice('已添加 '+result.added.length+' 张 · 重复 '+result.skipped_duplicates.length+' · 不支持 '+result.unsupported.length);
    }
    if (payload.luts) {
        importFeedback=payload.luts;
        state.luts=payload.luts.library;
        inspector();$('library-title').textContent='LUT 库 ('+state.luts.length+')';
        if (!$('lut-library-overlay').open) openOverlay('library'); else library();
    }
}
window.__studioNativeDrop=payload=>{guard(async()=>{await flush();handleImport(payload);})();};
document.addEventListener('dragover',e=>{e.preventDefault();});
document.addEventListener('drop',e=>{
    e.preventDefault();
    if (window.pywebview?.api) return;
    const isLut=e.target.closest('[data-lut-zone]') || [...e.dataTransfer.files].some(f=>f.name.toLowerCase().endsWith('.cube'));
    pick(isLut?'lut_files':'photo_files');
});
document.querySelectorAll('[data-open]').forEach(b=>b.onclick=()=>openOverlay(b.dataset.open));
document.querySelectorAll('[data-pick]').forEach(b=>b.onclick=()=>pick(b.dataset.pick));
document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>changeView(b.dataset.view));
document.querySelectorAll('[data-selection]').forEach(b=>b.onclick=()=>selectMany(b.dataset.selection));
$('identity').onclick=()=>{fillExif();selectDialog('exif');};
$('save-preset').onclick=()=>{
    $('preset-name').value='';$('delete-preset').hidden=!selectedPreset;
    $('delete-preset').title=byId(state.presets,selectedPreset)?.name || '';selectDialog('preset-dialog');
};
$('preset-dialog').querySelector('form').onsubmit=guard(async()=>{
    await flush();const name=$('preset-name').value.trim();
    if (!name) throw Error('请输入预设名称。');
    const result=await api('presets','POST',{name,...active().recipe});
    selectedPreset=result.id;state.presets=await api('presets');inspector();$('preset-dialog').close();
});
$('delete-preset').onclick=e=>confirmInline(e.currentTarget,'确认删除',guard(async()=>{
    await api('presets/'+selectedPreset,'DELETE');selectedPreset='';state.presets=await api('presets');
    inspector();$('preset-dialog').close();
}));
$('preset').onchange=guard(async()=>{
    const id=$('preset').value;
    selectedPreset=id;
    const preset=byId(state.presets,id);
    if (preset && [preset.lut1_id,preset.lut2_id].some(lut=>lut && !byId(state.luts,lut)))
        throw Error('此预设引用的 LUT 已从库中移除，请重新导入对应的 .cube 文件。');
    if (id && active()) await mutate('queue/apply-preset',{photo_ids:[activeId],preset_id:id,scope:$('preset-scope').value});
    group=byId(state.bundle.styles,active()?.recipe.photo_style)?.group || group;
    inspector();
});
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
    if (!state.queue.length || running()) return;
    $('export').disabled=true;
    try {await mutate('export/start');} finally {exportUI();}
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
document.addEventListener('pointerdown',e=>{if (!e.target.closest('#context')) $('context').hidden=true;});
document.addEventListener('keydown',e=>{
    const key=e.key.toLowerCase(), mod=e.metaKey || e.ctrlKey;
    if (key==='escape') {
        if (document.querySelector('.armed')) {e.preventDefault();cancelConfirm();}
        else if (!$('context').hidden) {$('context').hidden=true;e.preventDefault();}
        return;
    }
    const editing=e.target.closest?.('input:not([type=range],[type=checkbox]),textarea,select,[contenteditable=true]');
    if (editing) return;
    if (document.querySelector('.small-dialog[open]')) return;
    if (mod && (key==='l' || key==='i')) {e.preventDefault();if (!e.repeat) openOverlay(key==='l'?'library':'report');return;}
    if (document.querySelector('dialog[open]')) return;
    if (mod) {
        const actions={o:()=>pick('photo_files'),a:()=>{selected=new Set(state.queue.map(p=>p.id));cards();inspector();},
            z:()=>{if (!running() && state.can_undo_queue) $('undo-queue').click();else if (state.can_undo_recipes) $('undo-sync').click();},
            enter:()=>$('export').click()};
        if (actions[key]) {e.preventDefault();if (!e.repeat) actions[key]();}
    } else if (key===' ' || key==='\\') {e.preventDefault();if (view==='single' && active()) preview.hold(true);}
    else if (key==='arrowleft' || key==='arrowright') {
        if (e.target.matches?.('input[type=range]')) return;
        e.preventDefault();
        const i=state.queue.findIndex(p=>p.id===activeId)+(key==='arrowleft'?-1:1);
        if (state.queue[i]) choose(state.queue[i].id);
    } else if (key==='delete' || key==='backspace') {if (e.target.closest?.('input,textarea,select,#inspector')) return;e.preventDefault();if (!running() && !e.repeat) guard(remove)([...selected]);}
});
document.addEventListener('keyup',e=>{if (e.key===' ' || e.key==='\\') preview.hold(false);});

function live() {
    const stream=new EventSource('/api/events?token='+encodeURIComponent(token));
    // Buffer events while taking a reconnect snapshot. Replay in delivery order.
    let backlog=null;
    stream.onopen=guard(async()=>{
        const pending=[];backlog=pending;
        try {await flush();await refresh();}
        catch (err) {if (backlog===pending) backlog=null;throw err;}
        if (backlog===pending) {backlog=null;pending.forEach(([name,data])=>applyEvent(name,data));}
    });
    for (const name of ['export_started','export_stopping','photo_stage','photo_result','export_finished'])
        stream.addEventListener(name,e=>{
            const data=JSON.parse(e.data);
            if (backlog) backlog.push([name,data]); else applyEvent(name,data);
        });
    return stream;
}
function applyEvent(name,data) {
    if (name==='export_started' || name==='export_finished') {
        if (name==='export_started' && data.batch_report.batch_id===state.batch_report?.batch_id) return;
        accept(data);return;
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
    if ($('batch-report-overlay').open) report();
}
live();
