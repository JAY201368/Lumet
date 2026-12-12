import {Refinements} from './refinement.js';
import {StudioGLRenderer} from './webgl_renderer.js';
import {$, element, clamp, notice} from './ui.js';
import {histogram,drawHistogram,drawLoupe} from './scopes.js';
import {decodeFloat16,solveNeutralWbSliders,defaultAsShotWbForModel,defaultWbModelId,wbCalcForModel} from './wb_model.js';

function ratioHeader(value, length) {
    const ratios = value?.split(',').map(Number);
    return ratios?.length === length && ratios.every(v => Number.isFinite(v) && v > 0) ? ratios : undefined;
}

let reference;
export function createReferenceBase() {
    if (reference) return reference;
    const w=180,h=120,data=new Uint16Array(w*h*4);
    const patches=[[.69,.39,.25],[.36,.17,.10],[.10,.24,.07],[.47,.30,.08],
        [.48,.07,.04],[.05,.32,.23],[.07,.13,.46],[.39,.12,.28],[.55,.48,.09]];
    const half=v=>{
        if (v===0) return 0;
        const e=Math.floor(Math.log2(v));
        return ((e+15)<<10)+Math.round((v/2**e-1)*1024);
    };
    for (let y=0;y<h;y++) for (let x=0;x<w;x++) {
        let rgb;
        if (y<48) {
            const t=(x/w+y/48)/2;
            rgb=[.06+.51*t,.19+.49*t,.44+.39*t];
        } else if (y<86) rgb=patches[Math.floor(x*patches.length/w)];
        else rgb=Array(3).fill(.18*2**(-4+6*Math.floor(x/15)/11));
        const at=(y*w+x)*4;
        for (let c=0;c<3;c++) data[at+c]=half(rgb[c]);
        data[at+3]=0x3c00;
    }
    return reference={w,h,outW:w,outH:h,data,iso:100,sourceStyle:1,weight:0,green:1,cameraModel:defaultWbModelId()};
}

export function sampleLinear(base,[u,v]) {
    const data=base.data instanceof Uint16Array ? base.data : new Uint16Array(base.data);
    const cx=clamp(Math.floor(u*base.w),0,base.w-1), cy=clamp(Math.floor(v*base.h),0,base.h-1);
    const rgb=[0,0,0];
    for (let dy=-2;dy<=2;dy++)
        for (let dx=-2;dx<=2;dx++) {
            const y=clamp(cy+dy,0,base.h-1), x=clamp(cx+dx,0,base.w-1);
            const at=(y*base.w+x)*4;
            for (let c=0;c<3;c++) rgb[c]+=decodeFloat16(data[at+c]);
        }
    return rgb.map(value=>value/25);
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
        this.fullRequests=new Map();
        this.photoJobs=0;
        this.refinements=new Refinements(fetchAsset,()=>{
            this.measured=null;
            this.frame();
        },status=>{
            if (this.qualityStatus===status) return;
            this.qualityStatus=status;
            $('quality-status').textContent=status;
            $('preview-info').title=status+' · 实时预览与快捷键说明';
        });
        this.thumb = new AssetCache(64);
        this.styles = new AssetCache(16);
        this.luts = new AssetCache(32);
        this.menuLooks = new Map();
        this.warming = false;
        this.sequence = 0;
        this.visible = new Set();
        this.nearby = new Set();
        this.libraryJobs = 0;
        this.libraryImages = new Set();
        this.observer = new IntersectionObserver(entries=>{
            for (const e of entries) {
                if (e.isIntersecting) this.visible.add(e.target);
                else this.visible.delete(e.target);
            }
            this.scheduleThumbs();
        });
        // The gallery scrolls inside a dialog. Pre-render one extra row only
        // after giving visible cards first choice of the available slots.
        this.prefetch = new IntersectionObserver(entries=>{
            for (const e of entries) {
                if (e.isIntersecting) this.nearby.add(e.target);
                else this.nearby.delete(e.target);
            }
            this.scheduleThumbs();
        },{root:$('library-list'),rootMargin:'350px 0px'});
        this.resize = new ResizeObserver(entries=>{
            for (const e of entries) {
                if (e.target === $('stage') || e.target === $('hud')) this.frame();
                else this.scheduleThumbs();
            }
        });
        this.resize.observe($('stage'));
        this.resize.observe($('hud'));
        const canvas = $('stage-canvas');
        try { this.renderer = new StudioGLRenderer(canvas); }
        catch (err) { this.diagnostic = err.message; }
        canvas.addEventListener('webglcontextlost', e=>{
            e.preventDefault();
            this.refinements.clear();
            this.diagnostic = '图形上下文已中断，正在等待 GPU 恢复。';
            this.message(this.diagnostic);
        });
        canvas.addEventListener('webglcontextrestored',()=>{
            this.renderer = new StudioGLRenderer(canvas);
            this.renderer.clipping=$('toggle-clipping').getAttribute('aria-pressed')==='true';
            this.renderer.split=$('split').getAttribute('aria-pressed')==='true';
            this.diagnostic = '';
            this.key = '';
            this.load(this.photo,this.bundle);
            for (const target of this.visible) target.thumbKey = '';
            this.scheduleThumbs();
        });
        this.gestures();
    }
    async binary(url,signal) {
        const res = await this.fetch(url,'GET',undefined,signal);
        return {data:await res.arrayBuffer(),header:key=>res.headers.get('X-'+key)};
    }
    base(photo,size,background=false) {
        const query = new URLSearchParams({size});
        if (needsConversion(photo)) {
            if (photo.recipe.source_camera) query.set('source_camera', photo.recipe.source_camera);
            query.set('profile', photo.recipe.profile);
            query.set('target_model', photo.recipe.target_model);
        }
        const key = photo.id+'/'+query;
        return this[size].get(key,async()=>{
            if (background) query.set('background','1');
            const controller=new AbortController();
            if (size==='full') this.fullRequests.set(key,{controller,id:photo.id});
            let response;
            try {response=await this.binary('photo/'+photo.id+'/preview?'+query,controller.signal);}
            finally {
                if (this.fullRequests.get(key)?.controller===controller) this.fullRequests.delete(key);
            }
            const {data,header}=response;
            const w = +header('Width'), h = +header('Height');
            if (!w || !h || data.byteLength !== w*h*8) throw Error('RAW 预览数据长度不匹配');
            const cameraModel = header('Camera-Model');
            if (!cameraModel) throw Error('RAW 预览缺少机型');
            const exposureResponse = JSON.parse(header('Exposure-Response') || 'null');
            if (!Array.isArray(exposureResponse) || ![1,121].includes(exposureResponse.length)
                || !exposureResponse.every(v=>Number.isFinite(v) && v>0)) throw Error('无效的曝光响应');
            const requiresConversion = header('Requires-Conversion') === '1';
            const asShotWb = ratioHeader(header('As-Shot-Wb'), 2) ?? defaultAsShotWbForModel(cameraModel);
            const wbAnchors = ratioHeader(header('Wb-Anchors'), 8);
            const kelvin = Number(header('As-Shot-Kelvin') ?? NaN), dbb = Number(header('As-Shot-Dbb') ?? NaN);
            const fallback = Number.isFinite(kelvin) && Number.isFinite(dbb)
                ? undefined : wbCalcForModel(cameraModel, wbAnchors).wbToKelvin(...asShotWb);
            const encoded=header('Photo-Info');
            const info=encoded && JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(encoded),c=>c.charCodeAt(0))));
            return {key,info,exposureResponse,data:new Uint16Array(data),w,h,cameraModel,requiresConversion,outW:+header('Output-Width'),outH:+header('Output-Height'),green:+header('Green-Gain'),
                weight:+header('Style-Weight'),iso:+header('ISO'),sourceStyle:+header('Source-Style'),
                asShotWb,wbAnchors,asShotKelvin:Number.isFinite(kelvin) ? kelvin : fallback[0],
                asShotDbb:Number.isFinite(dbb) ? dbb : fallback[1]};
        });
    }
    style(id,base,bundle) {
        if (!bundle.available) return null;
        const url = 'style/'+encodeURIComponent(id)+'/pack?iso='+base.iso+'&source_style='+base.sourceStyle+'&model='+encodeURIComponent(base.cameraModel || defaultWbModelId());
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
    async styledBase(photo,size) {
        const base = photo.reference || await this.base(photo,size);
        const bundle = this.bundleForModel(base.cameraModel);
        const baselineId = bundle.styles.find(s=>s.id===bundle.default_photo_style)?.id ?? bundle.styles[0]?.id;
        const [style,baseline] = await Promise.all([
            this.style(photo.recipe.photo_style,base,bundle),
            size==='full' && baselineId ? this.style(baselineId,base,bundle) : null
        ]);
        return {base,style,baseline,bundlePath:bundle.bundle_path};
    }
    async scene(photo,size) {
        const recipe = photo.recipe;
        const [source,lut1,lut2] = await Promise.all([
            this.styledBase(photo,size),this.lut(recipe.lut1_id),this.lut(recipe.lut2_id)
        ]);
        return {...source,lut1,lut2,recipe};
    }
    menuKey(photo) {
        return JSON.stringify([photo.id,photo.recipe,this.bundle.bundle_path,this.bundle.available]);
    }
    prepareLuts(photos) {
        const next = new Map();
        if (this.renderer && !this.diagnostic) {
            for (const photo of photos) {
                const key = this.menuKey(photo);
                next.set(key,this.menuLooks.get(key) || {photo});
            }
        }
        this.menuLooks = next;
        this.warmMenu();
    }
    async warmMenu() {
        // Parsing uncached cubes competes with foreground work. Keep at most
        // one speculative load in flight and pause while an audition loads.
        if (this.warming || this.loading) return;
        const next = [...this.menuLooks].find(([,entry])=>!entry.started);
        if (!next) return;
        const [key,entry] = next;
        this.warming = entry.started = true;
        try {
            const scene = await this.scene(entry.photo,'full');
            if (this.menuLooks.get(key)!==entry || this.diagnostic) return;
            this.renderer.prepareLook(scene);
            entry.scene = scene;
        } catch {
            // Keep the current image. Explicit audition retries failed assets.
        } finally {
            this.warming = false;
            this.warmMenu();
        }
    }
    message(text,loading=false) {
        const box = $('stage-message');
        box.hidden = !text;
        box.classList.toggle('loading',loading);
        box.replaceChildren();
        if (text) box.append(element('h2','',loading?'正在读取 RAW':'无法显示预览'),element('p','',text));
        $('hud').hidden = Boolean(text) || !this.photo;
        if ($('hud').hidden) {
            $('stage').classList.remove('zoomed');
            this.setInfoOpen(false);
        }
        this.syncScopes();
        if (text || !this.photo) {this.setPicking(false);this.pointer=null;$('spot-loupe').hidden=true;}
    }
    cancelBackground(keepId) {
        clearTimeout(this.neighborTimer);
        this.refinements?.clear();
        for (const [key,job] of this.fullRequests || []) {
            if (job.id===keepId) continue;
            job.controller.abort();
            this.full.map.delete(key);
            this.fullRequests.delete(key);
        }
    }
    warmNeighbors() {
        clearTimeout(this.neighborTimer);
        if (!this.neighbors || !this.photo || this.paused?.() || $('stage').hidden) return;
        const id=this.photo.id;
        this.neighborTimer=setTimeout(async()=>{
            for (const other of this.neighbors(id)) {
                if (this.photo?.id!==id || this.paused?.() || $('stage').hidden) return;
                try {await this.base(other,'full',true);}
                catch { /* A foreground selection will retry with normal diagnostics. */ }
            }
        },260);
    }
    async load(photo,bundle,{audition=false}={}) {
        this.bundle = bundle;
        const changed = this.photo?.id !== photo?.id;
        this.audition=audition;
        if (changed) {
            this.cancelBackground(photo?.id);
            if (!photo) {
                this.full.map.clear();
                this.thumb.map.clear();
                this.menuLooks.clear();
                this.renderer?.releaseImages();
            }
            this.setPicking(false);
            this.pointer=null;
            if (this.renderer) { this.renderer.holdMode=null; this.renderer.splitRef='original'; }
        }
        if (changed) this.measured=null;
        this.photo = photo;
        $('empty-state').hidden = Boolean(photo);
        if ($('stage').hidden && photo) {
            this.cancelBackground();
            this.sequence++;
            this.key='';
            this.loading=false;
            this.queuedLook=null;
            if (this.renderer) this.renderer.scene=null;
            return;
        }
        if (!photo || this.diagnostic) {
            this.sequence++;
            this.queuedLook = null;
            this.loading = false;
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
        const snapshot = this.snapshotFor?.(photo.id);
        const key = JSON.stringify([photo.id,r.source_camera,r.target_model,needsConversion(photo) ? r.profile : 'auto',bundle.bundle_path,bundle.available,r.photo_style,r.lut1_id,r.lut2_id,snapshot]);
        if (key === this.key) {
            if (this.loading) return;
            const scene = this.queuedLook || this.renderer.scene;
            if (scene) scene.recipe = r;
            this.frame();
            return;
        }
        const switching=changed && this.loading;
        this.key = key;
        this.loading = true;
        this.queuedLook = null;
        const seq = ++this.sequence;
        const ready = audition && this.menuLooks.get(this.menuKey(photo))?.scene;
        if (audition && !ready) {
            // Start the first miss immediately. If several options are crossed
            // in a single frame, only the latest may start another request.
            if (this.coldFrame) {
                await this.coldFrame;
                if (seq !== this.sequence) return;
            }
            this.coldFrame = new Promise(resolve=>requestAnimationFrame(()=>{
                this.coldFrame = null;
                resolve();
            }));
        }
        if (changed || !this.renderer.scene) {
            this.renderer.zoom = null;
            this.renderer.pan = [0,0];
            this.renderer.scene = null;
            this.message(photo.name,true);
        }
        if (switching) {
            await new Promise(resolve=>setTimeout(resolve,55));
            if (seq!==this.sequence) return;
        }
        try {
            const [scene,compare] = await Promise.all([ready ? {...ready} : this.scene(photo,'full'),
                snapshot ? this.scene({...photo,recipe:snapshot},'full') : null]);
            scene.compare=compare;
            if (seq !== this.sequence) return;
            scene.recipe = this.photo.recipe;
            if (audition && this.renderer.scene?.base===scene.base) {
                this.queuedLook = scene;
                this.frame();
                return;
            }
            this.renderer.scene = scene;
            $('stage-canvas').hidden = false;
            this.message('');
            this.frame();
            this.notifyMeta(photo,scene.base);
            this.notifyStatus(photo.id,false);
            if (!audition) this.warmNeighbors();
        } catch (e) {
            if (seq !== this.sequence) return;
            this.renderer.scene = null;
            this.message(e.message);
            this.notifyStatus(photo.id,true);
        } finally {
            if (seq === this.sequence) {
                this.loading = false;
                if (this.menuLooks.size) this.warmMenu();
            }
        }
    }
    setInfoOpen(open) {
        $('preview-info-popover').hidden=!open;
        $('preview-info').setAttribute('aria-expanded',open);
    }
    updateSafeInsets() {
        const compact=this.renderer.canvas.clientWidth<=720;
        const pad=compact?18:34, hud=$('hud');
        const bottom=hud.hidden ? pad : hud.offsetHeight+(compact?18:32);
        this.renderer.safeInsets={top:pad,right:pad,bottom,left:pad};
        $('stage').style.setProperty('--stage-pad-bottom',bottom+'px');
    }
    frame() {
        if (this.pending || !this.renderer?.scene) return;
        this.pending = requestAnimationFrame(()=>{
            this.pending = 0;
            if (!this.renderer.scene || $('stage').hidden) return;
            if (this.queuedLook) {
                this.renderer.scene = this.queuedLook;
                this.queuedLook = null;
            }
            this.updateSafeInsets();
            this.renderer.render(undefined,undefined,()=>{
                this.refinements?.sync(this.renderer,this.photo,{paused:this.paused?.() || this.loading,
                    audition:this.audition || this.editing?.()});
            });
            $('stage').classList.toggle('zoomed',this.renderer.zoom>this.renderer.fit+1e-4);
            this.syncDivider();
            this.syncScopes();
            if (!$('histogram-panel').hidden) this.measureHistogram();
            this.updateLoupe();
            $('zoom').value = Math.round((this.renderer.zoom ?? this.renderer.fit)*100)+'%';
        });
    }
    measureHistogram() {
        const renderer=this.renderer,scene=renderer.scene;
        const mode=renderer.holdMode || 'graded';
        const split=renderer.split && !renderer.holdMode;
        const {minX,maxX}=renderer.imageBounds(false);
        const cut=split ? clamp((renderer.splitX-minX)/(maxX-minX),0,1) : 0;
        const key=JSON.stringify([mode,scene.recipe,split && renderer.splitRef,cut]);
        if (this.measured?.scene!==scene || this.measured.key!==key) {
            const sample=renderer.sampleAnalysis(mode);
            if (split && cut>0) {
                const ref=renderer.sampleAnalysis(renderer.splitRef);
                const n=Math.round(cut*sample.w);
                for (let y=0;y<sample.h;y++) {
                    // Route changes in Snapshot A can produce a differently sized probe.
                    const row=Math.floor((y+.5)*ref.h/sample.h)*ref.w;
                    if (ref.w===sample.w) {
                        sample.data.set(ref.data.subarray(row*4,(row+n)*4),y*sample.w*4);
                        continue;
                    }
                    for (let x=0;x<n;x++) {
                        const i=(row+Math.floor((x+.5)*ref.w/sample.w))*4;
                        sample.data.set(ref.data.subarray(i,i+4),(y*sample.w+x)*4);
                    }
                }
            }
            this.measured={scene,key,bins:histogram(sample.data)};
        }
        drawHistogram(this.measured.bins,renderer.clipping);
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
        if (canvas.library) {
            const source = JSON.stringify([photo.id,photo.reference?.cameraModel,photo.recipe,
                this.bundle.bundle_path,this.bundle.available]);
            if (canvas.sourceKey !== source) {
                canvas.sourceKey = source;
                this.releaseImage(canvas);
            }
            canvas.nextElementSibling.hidden = !!this.renderer;
            this.prefetch.observe(canvas);
        }
        if (this.renderer) canvas.parentElement.classList.toggle('decoding',!canvas.thumbKey);
        else {
            canvas.nextElementSibling.hidden=false;
            canvas.nextElementSibling.title=this.diagnostic;
        }
        this.observer.observe(canvas);
        this.resize.observe(canvas);
    }
    forget(canvas) {
        this.visible.delete(canvas);
        this.nearby.delete(canvas);
        this.observer.unobserve(canvas);
        this.resize.unobserve(canvas);
        if (canvas.library) this.prefetch.unobserve(canvas);
        canvas.job = null;
        if (!canvas.nextElementSibling.hidden) canvas.thumbKey = '';
    }
    releaseImage(canvas) {
        this.libraryImages.delete(canvas);
        if (canvas.thumbKey) {
            canvas.width = 0;
            canvas.parentElement.classList.add('decoding');
        }
        canvas.thumbKey = '';
    }
    thumbKey(canvas) {
        const {photo} = canvas;
        const source = canvas.sourceKey || JSON.stringify([photo.id,photo.recipe,this.bundle.bundle_path,this.bundle.available]);
        return source + '/' +
            canvas.clientWidth+'x'+canvas.clientHeight+'@'+window.devicePixelRatio;
    }
    scheduleThumbs() {
        if (this.scheduled || !this.renderer || !this.bundle) return;
        this.scheduled = true;
        queueMicrotask(()=>{
            this.scheduled = false;
            for (const canvas of this.visible) {
                if (canvas.library ? this.libraryJobs < 6 : this.photoJobs < (this.loading ? 1 : 2)) this.startThumb(canvas);
            }
            // Don't let speculative requests fill the queue during fast scrolling.
            for (const canvas of this.nearby) {
                if (this.libraryJobs >= 2) break;
                if (!this.visible.has(canvas)) this.startThumb(canvas);
            }
        });
    }
    async startThumb(canvas) {
        if (canvas.job || !canvas.isConnected || !canvas.clientWidth || !canvas.photo) return;
        const key = this.thumbKey(canvas);
        if (canvas.thumbKey === key) return;
        const photo = canvas.photo, job = canvas.job = {};
        if (canvas.library) this.libraryJobs++;
        else this.photoJobs++;
        const current = ()=>canvas.job === job && canvas.isConnected &&
            (this.visible.has(canvas) || this.nearby.has(canvas)) && this.thumbKey(canvas) === key;
        try {
            const s = await this.scene(photo,'thumb');
            if (!current()) return;
            this.renderer.renderThumbnailToCanvas(s.base,s.style,s.lut1,s.lut2,s.recipe,canvas);
            canvas.thumbKey = key;
            canvas.nextElementSibling.hidden = true;
            canvas.parentElement.classList.remove('decoding');
            if (canvas.library) {
                this.libraryImages.add(canvas);
                // Bound Retina backing stores even when browsing a large library.
                if (this.libraryImages.size > 32) {
                    for (const old of this.libraryImages) {
                        if (!this.visible.has(old) && !this.nearby.has(old)) {
                            this.releaseImage(old);
                            break;
                        }
                    }
                }
            } else this.notifyStatus(photo.id,false);
        } catch (err) {
            if (!current()) return;
            canvas.thumbKey = key;
            canvas.nextElementSibling.hidden = false;
            canvas.nextElementSibling.title = err.message;
            canvas.parentElement.classList.remove('decoding');
            if (!canvas.library) this.notifyStatus(photo.id,true);
        } finally {
            if (canvas.job === job) canvas.job = null;
            if (canvas.library) this.libraryJobs--;
            else this.photoJobs--;
            this.scheduleThumbs();
        }
    }
    canvasToImageUv(clientX,clientY) {
        if (!this.renderer?.scene) return null;
        const rect=this.renderer.canvas.getBoundingClientRect();
        const x=(clientX-rect.left)/rect.width, y=(clientY-rect.top)/rect.height;
        // The unclipped bounds retain the image origin under zoom and pan.
        const {minX,maxX,minY,maxY}=this.renderer.imageBounds(false);
        if (x<0 || x>1 || y<0 || y>1 || x<minX || x>maxX || y<minY || y>maxY) return null;
        return [(x-minX)/(maxX-minX),(y-minY)/(maxY-minY)];
    }
    syncScopes() {
        const r=this.renderer, hidden=$('hud').hidden;
        $('split-ui').hidden=hidden || !r?.split || Boolean(r.holdMode);
        $('split-ref').textContent=r?.splitRef==='snapshot'?'快照 A':'原片基准';
        $('split-ref').disabled=!r?.scene?.compare;
        $('histogram-panel').hidden=hidden || !this.histogramOpen;
        $('hold').setAttribute('aria-pressed',r?.holdMode==='original');
        $('snap-hold').setAttribute('aria-pressed',r?.holdMode==='snapshot');
    }
    holdMode(mode,value) {
        const r=this.renderer;
        if (!r || (value && (!r.scene || (mode==='snapshot' && !r.scene.compare)))) return;
        if (!value && r.holdMode!==mode) return;
        r.holdMode=value?mode:null;
        this.syncScopes();
        this.frame();
    }
    hold(value) { this.holdMode('original',value); }
    holdSnapshot(value) { this.holdMode('snapshot',value); }
    setPicking(value) {
        this.wbPicking=value;
        $('wb-picker').setAttribute('aria-pressed',value);
        $('picker-tip').hidden=!value;
        $('stage-canvas').classList.toggle('picking',value);
        if (value) $('spot-loupe').hidden=true;
    }
    updateLoupe() {
        const uv=this.pointer && this.canvasToImageUv(...this.pointer);
        if (!uv || this.panning || this.wbPicking || !(this.loupeActive || this.altHover)) {
            $('spot-loupe').hidden=true;
            return;
        }
        drawLoupe(this.renderer,uv,this.pointer);
    }
    scheduleLoupe() {
        if (!this.loupeFrame) this.loupeFrame=requestAnimationFrame(()=>{
            this.loupeFrame=0;
            this.updateLoupe();
        });
    }
    gestures() {
        const canvas = $('stage-canvas'), r = ()=>this.renderer;
        const zoom = (factor,point)=>{
            const renderer=r();
            if (!renderer?.scene) return;
            this.updateSafeInsets();
            const {fit,centerX,centerY}=renderer.imageGeometry();
            const old=renderer.zoom ?? fit;
            renderer.zoom=factor===null ? null : clamp(factor,Math.min(1,fit*.35),Math.max(8,fit));
            if (factor===null) renderer.pan=[0,0];
            else if (point) {
                const center=[(centerX-.5)*canvas.clientWidth,(centerY-.5)*canvas.clientHeight];
                renderer.pan=center.map((v,i)=>point[i]+(v-point[i])*renderer.zoom/old);
            }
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
        $('toggle-histogram').onclick=()=>{
            this.histogramOpen=!this.histogramOpen;
            $('toggle-histogram').setAttribute('aria-pressed',this.histogramOpen);
            this.syncScopes();this.frame();
        };
        $('toggle-clipping').onclick=$('shadow-clip').onclick=$('highlight-clip').onclick=()=>{
            r().clipping=!r().clipping;
            $('toggle-clipping').setAttribute('aria-pressed',r().clipping);
            this.frame();
        };
        $('toggle-loupe').onclick=()=>{
            this.loupeActive=!this.loupeActive;
            $('toggle-loupe').setAttribute('aria-pressed',this.loupeActive);
            this.scheduleLoupe();
        };
        const alt=e=>{
            if (this.altHover===e.altKey) return;
            this.altHover=e.altKey;
            if (this.pointer) this.scheduleLoupe();
        };
        window.addEventListener('keydown',alt);
        window.addEventListener('keyup',alt);
        canvas.onpointerleave=()=>{this.pointer=null;$('spot-loupe').hidden=true;};
        let pan;
        canvas.onpointerdown = e=>{
            if (e.button!==0 || !r()?.scene) return;
            if (this.wbPicking) {
                const uv=this.canvasToImageUv(e.clientX,e.clientY);
                if (!uv) return;
                this.setPicking(false);
                const {base,linear}=r().scene;
                const local=linear && uv.map((v,i)=>(v-linear.uv[i])/linear.uv[i+2]);
                const rgb=local?.every(v=>v>=0 && v<=1) ? sampleLinear(linear,local) : sampleLinear(base,uv);
                const solution=solveNeutralWbSliders(rgb,base);
                if (solution) this.onNeutral(solution);
                else notice('该区域过暗、高光已剪切或超出白平衡校准范围，请另选中性灰。');
                return;
            }
            const {ex,ey}=r().imageGeometry();
            if (ex<=1 && ey<=1) return;
            this.panning=true;
            $('spot-loupe').hidden=true;
            pan = [e.clientX-r().pan[0],e.clientY-r().pan[1]];
            canvas.setPointerCapture(e.pointerId);
        };
        canvas.onpointermove=e=>{
            this.pointer=[e.clientX,e.clientY];
            this.altHover=e.altKey;
            if (pan) {r().pan=[e.clientX-pan[0],e.clientY-pan[1]];this.frame();}
            else if (this.loupeActive || this.altHover || !$('spot-loupe').hidden) this.scheduleLoupe();
        };
        canvas.onlostpointercapture=()=>{pan=null;this.panning=false;this.scheduleLoupe();};
        for (const [id,mode] of [['hold','original'],['snap-hold','snapshot']]) {
            const b=$(id);
            b.onpointerdown=e=>{if (e.button===0) {b.setPointerCapture(e.pointerId);this.holdMode(mode,true);}};
            b.onlostpointercapture=()=>this.holdMode(mode,false);
            for (const type of ['keydown','keyup']) b.addEventListener(type,e=>{
                if (e.key===' ' || e.key==='Enter') {
                    e.preventDefault();e.stopPropagation();this.holdMode(mode,type==='keydown');
                }
            });
            b.onblur=()=>this.holdMode(mode,false);
        }
        window.addEventListener('blur',()=>{
            this.hold(false);this.holdSnapshot(false);this.altHover=false;
            this.pointer=null;this.scheduleLoupe();
        });
        $('split-ref').onclick=()=>{
            r().splitRef=r().splitRef==='original'?'snapshot':'original';
            this.syncScopes();this.frame();
        };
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
        let recenter=0;
        $('divider').onpointerdown = e=>{
            cancelAnimationFrame(recenter);
            e.currentTarget.setPointerCapture(e.pointerId);move(e);
        };
        $('divider').onpointermove = e=>{if(e.currentTarget.hasPointerCapture(e.pointerId)) move(e);};
        $('divider').ondblclick=()=>{
            const {minX,maxX}=r().imageBounds();
            cancelAnimationFrame(recenter);
            const center=(minX+maxX)/2, start=r().splitX;
            if (matchMedia('(prefers-reduced-motion: reduce)').matches) {splitAt(center);return;}
            const time=performance.now(),scene=r().scene;
            const step=now=>{
                if (scene!==r().scene || !r().split) return;
                const t=clamp((now-time)/180,0,1);
                splitAt(center+(start-center)*(1-t)**3);
                if (t<1) recenter=requestAnimationFrame(step);
            };
            recenter=requestAnimationFrame(step);
        };
        $('divider').onkeydown = e=>{
            if (['ArrowLeft','ArrowRight'].includes(e.key)) {
                const {minX,maxX} = r().imageBounds();
                cancelAnimationFrame(recenter);
                const step = Math.max(.005,(maxX-minX)*.02);
                e.stopPropagation();e.preventDefault();splitAt(r().splitX+(e.key==='ArrowLeft'?-step:step));
            }
        };
    }
}
