import {StudioGLRenderer} from './webgl_renderer.js';
import {$, element, clamp} from './ui.js';
import {defaultAsShotWbForModel, wbCalcForModel} from './wb_model.js';

function ratioHeader(value, length) {
    const ratios = value?.split(',').map(Number);
    return ratios?.length === length && ratios.every(v => Number.isFinite(v) && v > 0) ? ratios : undefined;
}

class AssetCache {
    constructor(limit) { this.limit = limit; this.map = new Map(); }
    get(key, load) {
        let value = this.map.get(key);
        if (value) this.map.delete(key);
        else value = load().catch(error => {
            if (this.map.get(key) === value) this.map.delete(key);
            throw error;
        });
        this.map.set(key,value);
        if (this.map.size > this.limit) this.map.delete(this.map.keys().next().value);
        return value;
    }
}

export function needsConversion(photo) {
    return photo.requires_conversion ?? (photo.source_kind !== 'rw2');
}

export class Preview {
    constructor(fetchAsset, notifyMeta, notifyStatus, bundleForModel) {
        this.fetch = fetchAsset;
        this.bundleForModel = bundleForModel;
        this.notifyMeta = notifyMeta;
        this.notifyStatus = notifyStatus;
        this.full = new AssetCache(12);
        this.thumb = new AssetCache(64);
        this.styles = new AssetCache(16);
        this.luts = new AssetCache(32);
        this.sequence = 0;
        this.visible = new Set();
        this.observer = new IntersectionObserver(entries=>{
            for (const e of entries) {
                if (e.isIntersecting) this.visible.add(e.target);
                else this.visible.delete(e.target);
            }
            this.scheduleThumbs();
        });
        this.resize = new ResizeObserver(entries=>{
            for (const e of entries) {
                if (e.target === $('stage')) this.frame();
                else this.invalidateThumb(e.target);
            }
        });
        this.resize.observe($('stage'));
        const canvas = $('stage-canvas');
        try { this.renderer = new StudioGLRenderer(canvas); }
        catch (err) { this.diagnostic = err.message; }
        canvas.addEventListener('webglcontextlost', e=>{
            e.preventDefault();
            this.diagnostic = '图形上下文已中断，正在等待 GPU 恢复。';
            this.message(this.diagnostic);
        });
        canvas.addEventListener('webglcontextrestored',()=>{
            this.renderer = new StudioGLRenderer(canvas);
            this.diagnostic = '';
            this.key = '';
            this.load(this.photo,this.bundle);
            for (const target of this.visible) this.invalidateThumb(target);
        });
        this.gestures();
    }
    async binary(url) {
        const res = await this.fetch(url);
        return {data:await res.arrayBuffer(),header:key=>res.headers.get('X-'+key)};
    }
    base(photo,size) {
        const query = new URLSearchParams({size});
        if (needsConversion(photo)) {
            if (photo.recipe.source_camera) query.set('source_camera', photo.recipe.source_camera);
            query.set('profile', photo.recipe.profile);
            query.set('target_model', photo.recipe.target_model);
        }
        const key = photo.id+'/'+query;
        return this[size].get(key,async()=>{
            const {data,header} = await this.binary('photo/'+photo.id+'/preview?'+query);
            const w = +header('Width'), h = +header('Height');
            if (!w || !h || data.byteLength !== w*h*8) throw Error('RAW 预览数据长度不匹配');
            const cameraModel = header('Camera-Model') || 'DC-S5M2';
            const requiresConversion = header('Requires-Conversion') === '1';
            const asShotWb = ratioHeader(header('As-Shot-Wb'), 2) ?? defaultAsShotWbForModel(cameraModel);
            const wbAnchors = ratioHeader(header('Wb-Anchors'), 8);
            const kelvin = Number(header('As-Shot-Kelvin') ?? NaN), dbb = Number(header('As-Shot-Dbb') ?? NaN);
            const fallback = Number.isFinite(kelvin) && Number.isFinite(dbb)
                ? undefined : wbCalcForModel(cameraModel, wbAnchors).wbToKelvin(...asShotWb);
            return {data,w,h,cameraModel,requiresConversion,outW:+header('Output-Width'),outH:+header('Output-Height'),green:+header('Green-Gain'),
                weight:+header('Style-Weight'),iso:+header('ISO'),sourceStyle:+header('Source-Style'),
                asShotWb,wbAnchors,asShotKelvin:Number.isFinite(kelvin) ? kelvin : fallback[0],
                asShotDbb:Number.isFinite(dbb) ? dbb : fallback[1]};
        });
    }
    style(id,base,bundle) {
        if (!bundle.available) return null;
        const url = 'style/'+encodeURIComponent(id)+'/pack?iso='+base.iso+'&source_style='+base.sourceStyle+'&model='+encodeURIComponent(base.cameraModel || 'DC-S5M2');
        return this.styles.get(bundle.bundle_path+url,async()=>{
            const {data,header} = await this.binary(url);
            if (data.byteLength !== 1166368) throw Error('格调资源长度不匹配');
            return {data,clip:+header('Vlog-Clip'),tone:+header('Tone-Enabled')};
        });
    }
    lut(id) {
        if (!id) return null;
        return this.luts.get(id,async()=>{
            const {data,header} = await this.binary('luts/'+id+'/table');
            if (data.byteLength !== 33**3*16) throw Error('LUT 数据长度不匹配');
            return {data,min:header('Domain-Min').split(',').map(Number),max:header('Domain-Max').split(',').map(Number)};
        });
    }
    async scene(photo,size,bundle) {
        const recipe = photo.recipe, base = await this.base(photo,size);
        bundle = this.bundleForModel(base.cameraModel);
        const baselineId = bundle.styles.some(s=>s.id==='standard') ? 'standard' : bundle.styles[0]?.id;
        const [style, baseline, lut1, lut2] = await Promise.all([
            this.style(recipe.photo_style,base,bundle),size==='full' && baselineId ? this.style(baselineId,base,bundle) : null,
            this.lut(recipe.lut1_id),this.lut(recipe.lut2_id)
        ]);
        return {base,style,baseline,lut1,lut2,recipe};
    }
    message(text,loading=false) {
        const box = $('stage-message');
        box.hidden = !text;
        box.classList.toggle('loading',loading);
        box.replaceChildren();
        if (text) box.append(element('h2','',loading?'正在读取 RAW':'无法显示预览'),element('p','',text));
        $('hud').hidden = Boolean(text) || !this.photo;
        $('split-ui').hidden = $('hud').hidden || !this.renderer?.split;
    }
    async load(photo,bundle) {
        this.bundle = bundle;
        const changed = this.photo?.id !== photo?.id;
        this.photo = photo;
        $('empty-state').hidden = Boolean(photo);
        if (!photo || this.diagnostic) {
            this.sequence++;
            this.key = '';
            if (this.renderer) this.renderer.scene = null;
            $('stage-canvas').hidden = true;
            this.message(this.diagnostic || '');
            if (!photo && this.diagnostic) {
                this.message('');
                $('readiness').append(element('span','warning',this.diagnostic));
            }
            return;
        }
        const r = photo.recipe;
        const key = JSON.stringify([photo.id,r.source_camera,r.target_model,needsConversion(photo) ? r.profile : 'auto',bundle.bundle_path,bundle.available,r.photo_style,r.lut1_id,r.lut2_id]);
        if (key === this.key) {
            if (this.renderer.scene) this.renderer.scene.recipe = r;
            this.frame();
            return;
        }
        this.key = key;
        const seq = ++this.sequence;
        if (changed || !this.renderer.scene) {
            this.renderer.zoom = null;
            this.renderer.pan = [0,0];
            this.renderer.scene = null;
            this.message(photo.name,true);
        }
        try {
            const scene = await this.scene(photo,'full',bundle);
            if (seq !== this.sequence) return;
            scene.recipe = this.photo.recipe;
            this.renderer.scene = scene;
            $('stage-canvas').hidden = false;
            this.message('');
            this.frame();
            this.notifyMeta(photo,scene.base);
            this.notifyStatus(photo.id,false);
        } catch (e) {
            if (seq !== this.sequence) return;
            this.renderer.scene = null;
            this.message(e.message);
            this.notifyStatus(photo.id,true);
        }
    }
    frame() {
        if (this.pending || !this.renderer?.scene) return;
        this.pending = requestAnimationFrame(()=>{
            this.pending = 0;
            if (!this.renderer.scene || $('stage').hidden) return;
            this.renderer.render();
            this.syncDivider();
            $('zoom').value = Math.round((this.renderer.zoom ?? this.renderer.fit)*100)+'%';
        });
    }
    syncDivider() {
        const {minX,maxX,minY,maxY} = this.renderer.imageBounds();
        const divider = $('divider');
        const x = this.renderer.splitX = clamp(this.renderer.splitX,minX,maxX);
        divider.style.left = x*100+'%';
        divider.style.top = minY*100+'%';
        divider.style.height = Math.max(0,maxY-minY)*100+'%';
        divider.setAttribute('aria-valuenow',Math.round((x-minX)/Math.max(1e-6,maxX-minX)*100));
    }
    observe(canvas,photo) {
        canvas.photo = photo;
        canvas.parentElement.classList.add('decoding');
        this.observer.observe(canvas);
        this.resize.observe(canvas);
        this.invalidateThumb(canvas);
    }
    forget(canvas) {
        this.visible.delete(canvas);
        this.observer.unobserve(canvas);
        this.resize.unobserve(canvas);
    }
    invalidateThumb(canvas) {
        canvas.thumbKey = '';
        this.scheduleThumbs();
    }
    scheduleThumbs() {
        if (this.timer || this.busy || !this.renderer || !this.bundle) return;
        this.timer = setTimeout(async()=>{
            this.timer = 0;
            this.busy = true;
            try {
                for (const canvas of this.visible) {
                    if (!canvas.isConnected || !canvas.clientWidth || !canvas.photo) continue;
                    const photo = canvas.photo;
                    const key = JSON.stringify([photo.id,photo.recipe,this.bundle.bundle_path,canvas.clientWidth,window.devicePixelRatio]);
                    if (canvas.thumbKey === key) continue;
                    canvas.thumbKey = key;
                    try {
                        const s = await this.scene(photo,'thumb',this.bundle);
                        if (canvas.thumbKey === key && canvas.isConnected) {
                            this.renderer.renderThumbnailToCanvas(s.base,s.style,s.lut1,s.lut2,s.recipe,canvas);
                            canvas.nextElementSibling.hidden = true;
                            canvas.parentElement.classList.remove('decoding');
                            this.notifyStatus(photo.id,false);
                        }
                    } catch (err) {
                        if (canvas.thumbKey === key) {
                            canvas.nextElementSibling.hidden = false;
                            canvas.nextElementSibling.title = err.message;
                            canvas.parentElement.classList.remove('decoding');
                            this.notifyStatus(photo.id,true);
                        }
                    }
                    this.busy = false;
                    this.scheduleThumbs();
                    return;
                }
            } finally { this.busy = false; }
        },40);
    }
    hold(value) {
        if (!this.renderer) return;
        this.renderer.hold = value;
        $('hold').setAttribute('aria-pressed',value);
        $('split-ui').hidden = value || !this.renderer.split || !$('hud').offsetWidth;
        this.frame();
    }
    gestures() {
        const canvas = $('stage-canvas'), r = ()=>this.renderer;
        const zoom = (factor,point)=>{
            if (!r()?.scene) return;
            const old = r().zoom ?? r().fit;
            const next = factor === null ? r().fit : clamp(factor,r().fit,Math.max(8,r().fit));
            if (point) r().pan = r().pan.map((v,i)=>point[i]+(v-point[i])*next/old);
            r().zoom = next === r().fit ? null : next;
            this.frame();
        };
        $('fit').onclick = ()=>zoom(null);
        $('actual').onclick = ()=>zoom(1);
        $('plus').onclick = ()=>zoom((r().zoom ?? r().fit)*2);
        $('minus').onclick = ()=>zoom((r().zoom ?? r().fit)/2);
        canvas.ondblclick = ()=>zoom(r().zoom === null ? 1 : null);
        canvas.addEventListener('wheel',e=>{
            if (!r()?.scene) return;
            e.preventDefault();
            zoom((r().zoom ?? r().fit)*Math.exp(-e.deltaY*(e.ctrlKey ? .015 : .003)),
                [e.offsetX-canvas.clientWidth/2,e.offsetY-canvas.clientHeight/2]);
        },{passive:false});
        let pinch;
        canvas.addEventListener('gesturestart',e=>{e.preventDefault(); if (r()?.scene) pinch = r().zoom ?? r().fit;});
        canvas.addEventListener('gesturechange',e=>{e.preventDefault(); if (pinch) zoom(pinch*e.scale);});
        let pan;
        canvas.onpointerdown = e=>{
            if (e.button !== 0 || !r()?.zoom) return;
            pan = [e.clientX-r().pan[0],e.clientY-r().pan[1]];
            canvas.setPointerCapture(e.pointerId);
        };
        canvas.onpointermove = e=>{ if (pan) {r().pan=[e.clientX-pan[0],e.clientY-pan[1]];this.frame();} };
        canvas.onlostpointercapture = ()=>pan=null;
        $('hold').onpointerdown = e=>{e.currentTarget.setPointerCapture(e.pointerId);this.hold(true);};
        $('hold').onlostpointercapture = ()=>this.hold(false);
        window.addEventListener('blur',()=>this.hold(false));
        const splitAt = x=>{
            const {minX,maxX} = r().imageBounds();
            r().splitX = clamp(x,minX,maxX);
            this.syncDivider();
            this.frame();
        };
        $('split').onclick = ()=>{
            r().split = !r().split;
            $('split').setAttribute('aria-pressed',r().split);
            $('split-ui').hidden = !r().split;
            splitAt(r().splitX);
        };
        const move = e=>splitAt((e.clientX-canvas.getBoundingClientRect().left)/canvas.clientWidth);
        $('divider').onpointerdown = e=>{e.currentTarget.setPointerCapture(e.pointerId);move(e);};
        $('divider').onpointermove = e=>{if(e.currentTarget.hasPointerCapture(e.pointerId)) move(e);};
        $('divider').onkeydown = e=>{
            if (['ArrowLeft','ArrowRight'].includes(e.key)) {
                const {minX,maxX} = r().imageBounds();
                const step = Math.max(.005,(maxX-minX)*.02);
                e.stopPropagation();e.preventDefault();splitAt(r().splitX+(e.key==='ArrowLeft'?-step:step));
            }
        };
    }
}
