// Sensor coordinates refer to the oriented, active image. Keep a little overlap
// while panning, but never interpolate an enlarged low-resolution tile at 100%.
export function previewWindow(base, bounds, scale) {
    const {outW:w,outH:h}=base;
    const span=(lo,hi,size)=>{
        const p0=Math.max(0,Math.floor(-lo/(hi-lo)*size/64)*64-64);
        const p1=Math.min(size,Math.ceil((1-lo)/(hi-lo)*size/64)*64+64);
        return [p0,p1-p0];
    };
    const [x,width]=span(bounds.minX,bounds.maxX,w);
    const [y,height]=span(bounds.minY,bounds.maxY,h);
    const edge=Math.max(1,Math.ceil(Math.min(1,scale)*Math.max(width,height)));
    return {rect:[x,y,width,height],edge,uv:[x/w,y/h,width/w,height/h]};
}

// The loupe and the WB click must snap to the same texel, even on a cropped tile.
export function sampleSource(base,tile,point) {
    const local=tile && point.map((v,i)=>(v-tile.uv[i])/tile.uv[i+2]);
    return local?.every(v=>v>=0 && v<=1) ? {texture:tile,local} : {texture:base,local:point};
}

export function detailAt(source, original=false) {
    if (original) return source.linear;
    return source.finished || source.linear;
}

// Only the main viewer owns these textures. No gallery look holds a sensor tile.
export class Refinements {
    constructor(fetch, repaint, status) {
        this.fetch=fetch;
        this.repaint=repaint;
        this.status=status;
        this.tiles=new Map();
        this.failed=new Set();
    }
    cancel() {
        clearTimeout(this.timer);
        this.request?.abort();
        this.request=null;
        this.pending=null;
    }
    clear() {
        this.cancel();
        this.tiles.clear();
        this.failed.clear();
    }
    get(key) {
        const value=this.tiles.get(key);
        if (value) {
            this.tiles.delete(key);
            this.tiles.set(key,value);
        }
        return value;
    }
    sync(renderer,photo,{paused=false,audition=false}={}) {
        const scene=renderer.scene, bounds=renderer.imageBounds(false);
        if (!photo || !scene || !scene.base.outW || bounds.maxX<=bounds.minX || bounds.maxY<=bounds.minY) return;
        const scale=renderer.zoom ?? renderer.fit;
        const requests=[];
        const attach=(source,finish)=>{
            const base=source.base, recipe={...source.recipe};
            const view=previewWindow(base,bounds,scale);
            const id=JSON.stringify([base.key,view.rect,view.edge,source.style?.tone]);
            const look=JSON.stringify([id,recipe,source.bundlePath]);
            source.linear=this.get(id);
            source.finished=this.get(look);
            if (!source.linear) requests.push({key:id,recipe,view,stage:'linear'});
            if (finish && source.style && !source.finished) requests.push({key:look,recipe,view,stage:'finished'});
        };
        attach(scene,!audition);
        if (scene.compare && (renderer.holdMode==='snapshot' || (renderer.split && renderer.splitRef==='snapshot')))
            attach(scene.compare,!audition);
        const next=requests.find(job=>!this.failed.has(job.key));
        const failed=requests.some(job=>this.failed.has(job.key));
        this.status(scene.finished?'完整显影':failed?'精细预览不可用':scene.linear?'高清底图':'快速预览');
        if (paused || !next) {this.cancel();return;}
        if (this.pending===next.key) return;
        this.cancel();
        this.pending=next.key;
        this.timer=setTimeout(()=>this.load(photo.id,next),next.stage==='linear'?75:380);
    }
    async load(photoId,{key,recipe,view,stage}) {
        if (this.pending!==key) return;
        const controller=this.request=new AbortController();
        const finished=stage==='finished';
        try {
            const response=await this.fetch('photo/'+photoId+'/refine','POST',
                {recipe,rect:view.rect,edge:view.edge,stage},controller.signal);
            const data=await response.arrayBuffer();
            if (controller.signal.aborted) return;
            const w=+response.headers.get('X-Width'), h=+response.headers.get('X-Height');
            if (!w || !h || data.byteLength!==w*h*(finished?3:8) ||
                response.headers.get('X-Format')!==(finished?'rgb8':'rgba16f')) throw Error('精细预览数据不完整');
            this.tiles.set(key,{w,h,data:finished?new Uint8Array(data):new Uint16Array(data),finished,uv:view.uv});
            // Two sets cover split view. Discard older viewports in insertion order.
            while (this.tiles.size>4) this.tiles.delete(this.tiles.keys().next().value);
        } catch(error) {
            if (controller.signal.aborted) return;
            this.failed.add(key);
            if (this.failed.size>8) this.failed.delete(this.failed.values().next().value);
            console.warn('精细预览未完成',error);
        } finally {
            if (this.request===controller) {
                this.pending=null;
                this.request=null;
                this.repaint();
            }
        }
    }
}
