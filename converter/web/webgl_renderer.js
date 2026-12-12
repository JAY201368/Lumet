import {detailAt,sampleSource} from './refinement.js';
import {adjustmentGains} from './wb_model.js';
import {clamp} from './ui.js';

// A single coefficient represents a linear camera. Other responses are sampled
// at every Studio exposure stop by the same profile used for Metal exports.
export function displayBrightness(gain, response = [1]) {
    if (response.length === 1) return Math.fround(Math.fround(gain) * response[0]);
    const index = clamp((Math.log2(gain)+3)*(response.length-1)/6, 0, response.length-1);
    const lo = Math.floor(index), hi = Math.ceil(index);
    return Math.fround(response[lo]+(response[hi]-response[lo])*(index-lo));
}

// All incoming image rows are already EXIF-oriented, top to bottom.
const vertex = `#version 300 es
uniform vec2 extent, offset;
uniform vec4 sampleRect;
out vec2 uv;
void main() {
    vec2 p = vec2(gl_VertexID & 1, gl_VertexID >> 1);
    uv = sampleRect.xy + p * sampleRect.zw;
    gl_Position = vec4((p * 2.0 - 1.0) * extent * vec2(1,-1) + offset, 0, 1);
}`;
const fragment = `#version 300 es
precision highp float;
precision highp int;
precision highp sampler2D;
in vec2 uv;
out vec4 color;
uniform sampler2D base, gammaCurve, toneCurve, lowCube, highCube, lut1, lut2;
uniform sampler2D detail;
uniform vec4 detailRect;
uniform int detailMode;
uniform bool styled, toneEnabled, showClipping;
uniform float brightness, weight, clipCode, alpha1, alpha2;
uniform vec3 wb, min1, max1, min2, max2;
float curve(float x, sampler2D table) {
    float pos = clamp(x,0.,1.)*2047.;
    int i = min(int(pos),2046);
    float a = texelFetch(table,ivec2(i,0),0).r;
    return a + (texelFetch(table,ivec2(i+1,0),0).r-a)*(pos-float(i));
}
vec3 node(sampler2D table, ivec2 pos, bool correction) {
    vec3 value = texelFetch(table,pos,0).rgb;
    if (correction) return (1.-weight)*value + weight*texelFetch(highCube,pos,0).rgb;
    return value;
}
vec3 row(sampler2D table, ivec2 pos, float x, bool correction) {
    vec3 a = node(table,pos,correction);
    return a+(node(table,pos+ivec2(1,0),correction)-a)*x;
}
vec3 cube(sampler2D table, vec3 rgb, bool correction) {
    vec3 pos = clamp(rgb,0.,1.)*32.;
    ivec3 cell = min(ivec3(pos),ivec3(31));
    vec3 f = pos-vec3(cell);
    ivec2 at = ivec2(cell.y*33+cell.x,cell.z);
    vec3 a = row(table,at,f.x,correction), b = row(table,at+ivec2(33,0),f.x,correction);
    vec3 c = row(table,at+ivec2(0,1),f.x,correction), d = row(table,at+ivec2(33,1),f.x,correction);
    vec3 lower = a+(b-a)*f.y, upper = c+(d-c)*f.y;
    return lower+(upper-lower)*f.z;
}
vec3 layer(vec3 rgb, sampler2D table, vec3 lo, vec3 hi, float alpha) {
    return clamp(alpha*cube(table,(rgb-lo)/(hi-lo),false)+(1.-alpha)*rgb,0.,1.);
}
vec3 develop(vec3 inputRGB) {
    vec3 rgb = clamp(clamp(inputRGB*wb,0.,1.)*brightness,0.,1.);
    if (styled) {
        if (toneEnabled) {
            float y = dot(rgb,vec3(.299,.587,.114));
            rgb = clamp(rgb*(y>0.?curve(y,toneCurve)/y:0.),0.,1.);
        }
        rgb = vec3(curve(rgb.r,gammaCurve),curve(rgb.g,gammaCurve),curve(rgb.b,gammaCurve));
        rgb = clamp(cube(lowCube,rgb,true),0.,clipCode/4095.);
    } else {
        rgb = mix(1.055*pow(rgb,vec3(1./2.4))-.055,12.92*rgb,lessThanEqual(rgb,vec3(.0031308)));
    }
    rgb = floor(rgb*4095.)/4095.;
    if (alpha1>0.) rgb = layer(rgb,lut1,min1,max1,alpha1);
    if (alpha2>0.) rgb = layer(rgb,lut2,min2,max2,alpha2);
    return floor(rgb*255.)/255.;
}
void main() {
    vec2 at = (uv-detailRect.xy)/detailRect.zw;
    bool useDetail = detailMode>0 && all(greaterThanEqual(at,vec2(0))) && all(lessThanEqual(at,vec2(1)));
    vec3 sampleRGB = useDetail ? texture(detail,at).rgb : texture(base,uv).rgb;
    vec3 q = useDetail && detailMode==2 ? sampleRGB : develop(sampleRGB);
    if (showClipping && mod(gl_FragCoord.x + gl_FragCoord.y, 9.) < 3.) {
        float peak = max(q.r,max(q.g,q.b));
        if (peak >= 254./255.) q = vec3(235.,94.,72.)/255.;
        else if (peak <= 1./255.) q = vec3(107.,216.,206.)/255.;
    }
    color = vec4(q,1);
}`;

function program(gl) {
    const result = gl.createProgram();
    for (const [type, code] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
        const shader = gl.createShader(type);
        gl.shaderSource(shader, code);
        gl.compileShader(shader);
        if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(shader));
        gl.attachShader(result, shader);
        gl.deleteShader(shader);
    }
    gl.linkProgram(result);
    if (!gl.getProgramParameter(result, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(result));
    return result;
}

export class StudioGLRenderer {
    constructor(canvas) {
        this.canvas = canvas;
        const gl = canvas.getContext('webgl2', {alpha:false, antialias:false, depth:false, stencil:false});
        if (!gl) throw Error('WebGL2 不可用，请启用图形加速或使用支持 WebGL2 的浏览器。');
        this.gl = gl;
        this.program = program(gl);
        gl.useProgram(this.program);
        gl.disable(gl.DITHER);
        this.u = {};
        for (let i=0; i<gl.getProgramParameter(this.program, gl.ACTIVE_UNIFORMS); i++) {
            const name = gl.getActiveUniform(this.program,i).name;
            this.u[name] = gl.getUniformLocation(this.program,name);
        }
        this.caches = {detail:new Map(), base:new Map(), style:new Map(), lut:new Map()};
        this.blank = this.texture(1,1,gl.RGBA8,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array(4));
        this.zoom = null; // null fits. 1 maps one output pixel to one physical display pixel.
        this.safeInsets = {top:0,right:0,bottom:0,left:0}; // CSS pixels, main stage only
        this.pan = [0,0]; // CSS pixels
        this.splitX = .5;
        this.split = this.clipping = false;
        this.holdMode = null;
        this.splitRef = 'original';
    }
    texture(w,h,internal,format,type,data,linear=false) {
        const gl = this.gl, texture = gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D,texture);
        for (const key of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T])
            gl.texParameteri(gl.TEXTURE_2D,key,gl.CLAMP_TO_EDGE);
        for (const key of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER])
            gl.texParameteri(gl.TEXTURE_2D,key,linear ? gl.LINEAR : gl.NEAREST);
        gl.texImage2D(gl.TEXTURE_2D,0,internal,w,h,0,format,type,data);
        return texture;
    }
    textures(kind, pack) {
        if (!pack) return [];
        const cache = this.caches[kind], gl = this.gl;
        let entry = cache.get(pack);
        if (entry) cache.delete(pack);
        else if (kind === 'detail' && pack.finished) {
            gl.pixelStorei(gl.UNPACK_ALIGNMENT,1);
            try {entry = [this.texture(pack.w,pack.h,gl.RGB8,gl.RGB,gl.UNSIGNED_BYTE,pack.data,true)];}
            finally {gl.pixelStorei(gl.UNPACK_ALIGNMENT,4);}
        } else if (kind === 'base' || kind === 'detail') {
            const pixels=pack.data instanceof Uint16Array ? pack.data : new Uint16Array(pack.data);
            entry = [this.texture(pack.w,pack.h,gl.RGBA16F,gl.RGBA,gl.HALF_FLOAT,pixels,true)];
        } else {
            const floats = new Float32Array(pack.data), n = 33**3*4;
            const cube = start => this.texture(1089,33,gl.RGBA32F,gl.RGBA,gl.FLOAT,floats.subarray(start,start+n));
            const curve = start => this.texture(2048,1,gl.R32F,gl.RED,gl.FLOAT,floats.subarray(start,start+2048));
            entry = kind === 'lut' ? [cube(0)] : [curve(0),cube(2048),cube(2048+n),curve(2048+2*n)];
        }
        cache.set(pack,entry);
        if (cache.size > (kind === 'detail' ? 4 : kind === 'base' ? 12 : kind === 'lut' ? 32 : 16)) {
            const first = cache.keys().next().value;
            cache.get(first).forEach(texture => gl.deleteTexture(texture));
            cache.delete(first);
        }
        return entry;
    }
    releaseImages() {
        this.scene=null;
        this.thumbnails?.releaseImages();
        for (const cache of [this.caches.base,this.caches.detail]) {
            for (const textures of cache.values()) for (const texture of textures) this.gl.deleteTexture(texture);
            cache.clear();
        }
    }
    prepareLook({style,lut1,lut2}) {
        // Gallery textures belong to a separate WebGL context. Upload to the
        // stage's existing LRU without changing the scene or drawing a frame.
        this.textures('style',style);
        this.textures('lut',lut1);
        this.textures('lut',lut2);
    }
    get fit() {
        return this.imageGeometry().fit;
    }
    imageGeometry(w=this.canvas.width,h=this.canvas.height,dpr=window.devicePixelRatio || 1) {
        const {outW,outH} = this.scene.base;
        const {top,right,bottom,left} = this.safeInsets;
        const fit = Math.min(Math.max(1,w-(left+right)*dpr)/outW,
            Math.max(1,h-(top+bottom)*dpr)/outH);
        const scale = this.zoom ?? fit;
        const ex = outW*scale/w, ey = outH*scale/h;
        const halfSpareX = (w-outW*scale)/(2*dpr), halfSpareY = (h-outH*scale)/(2*dpr);
        const maxPanX = Math.max(0,-halfSpareX), maxPanY = Math.max(0,-halfSpareY);
        const pan = [clamp(this.pan[0],-maxPanX,maxPanX),clamp(this.pan[1],-maxPanY,maxPanY)];
        // Keep the mat centered at fit, then release its offset as the image fills each axis.
        const offsetX = halfSpareX>0 ? clamp((left-right)/2,-halfSpareX,halfSpareX) : pan[0];
        const offsetY = halfSpareY>0 ? clamp((top-bottom)/2,-halfSpareY,halfSpareY) : pan[1];
        // At 1:1 even a half-pixel offset blends adjacent sensor samples.
        const center=(offset,size,image)=>{
            const value=size/2+offset*dpr;
            return (scale===1 ? Math.round(value-image/2)+image/2 : value)/size;
        };
        return {fit,ex,ey,pan,centerX:center(offsetX,w,outW),centerY:center(offsetY,h,outH)};
    }
    imageBounds(visible = true) {
        const canvas = this.canvas;
        if (!this.scene || !canvas.clientWidth || !canvas.clientHeight)
            return {minX:0,maxX:1,minY:0,maxY:1};
        const {ex,ey,centerX,centerY} = this.imageGeometry();
        const bound = value => visible ? clamp(value,0,1) : value;
        return {minX:bound(centerX-ex/2),maxX:bound(centerX+ex/2),
            minY:bound(centerY-ey/2),maxY:bound(centerY+ey/2)};
    }
    pass(mode) {
        const gl = this.gl;
        const source = mode === 'snapshot' && this.scene.compare || this.scene;
        const original = mode === 'original' || (mode === 'snapshot' && !this.scene.compare);
        const base = source.base || this.scene.base, recipe = source.recipe;
        const pack = original ? this.scene.baseline : source.style;
        const [gamma,low,high,tone] = this.textures('style',pack);
        const baseTex = this.textures('base',base)[0];
        const a = original ? null : source.lut1, b = original ? null : source.lut2;
        const patch = detailAt(source,original || mode==='picker');
        gl.uniform4fv(this.u.detailRect,patch?.uv || [0,0,1,1]);
        gl.uniform1i(this.u.detailMode,patch ? (patch.finished ? 2 : 1) : 0);
        const samplers = [
            ['base',baseTex], ['gammaCurve',gamma], ['lowCube',low], ['highCube',high], ['toneCurve',tone],
            ['lut1',this.textures('lut',a)[0]], ['lut2',this.textures('lut',b)[0]],
            ['detail',this.textures('detail',patch)[0]]
        ];
        samplers.forEach(([name,tex],i) => {
            gl.activeTexture(gl.TEXTURE0+i);
            gl.bindTexture(gl.TEXTURE_2D,tex || this.blank);
            gl.uniform1i(this.u[name],i);
        });
        const {brightness, wbR, wbB} = original
            ? {brightness: 1, wbR: 1, wbB: 1}
            : adjustmentGains(recipe.exposure_ev, recipe.wb_temp, recipe.wb_tint, base);
        gl.uniform3f(this.u.wb, wbR, 1, wbB);
        gl.uniform1f(this.u.brightness, displayBrightness(brightness,base.exposureResponse));
        gl.uniform1i(this.u.styled,Boolean(pack));
        gl.uniform1i(this.u.toneEnabled,Boolean(pack?.tone));
        gl.uniform1f(this.u.clipCode,pack?.clip ?? 4095);
        gl.uniform1f(this.u.weight,base.weight);
        for (const [n,lut] of [[1,a],[2,b]]) {
            gl.uniform3fv(this.u['min'+n],lut?.min ?? [0,0,0]);
            gl.uniform3fv(this.u['max'+n],lut?.max ?? [1,1,1]);
            gl.uniform1f(this.u['alpha'+n],lut && recipe['lut'+n+'_enabled'] ? recipe['lut'+n+'_strength'] : 0);
        }
        gl.drawArrays(gl.TRIANGLE_STRIP,0,4);
    }
    // A full-bleed pass shares the stage's textures. readPixels returns bottom-up rows.
    sampleAnalysis(mode = 'graded', point = null) {
        const gl = this.gl;
        const base = mode === 'snapshot' && this.scene.compare?.base || this.scene.base;
        const scale = Math.min(180/base.outW,120/base.outH);
        const w = point ? 13 : Math.max(1,Math.round(base.outW*scale));
        const h = point ? 13 : Math.max(1,Math.round(base.outH*scale));
        this.probes ??= new Map();
        const key = w+'x'+h;
        if (!this.probes.has(key)) {
            if (this.probes.size >= 3) {
                const [old,probe] = this.probes.entries().next().value;
                gl.deleteFramebuffer(probe.fbo);
                gl.deleteTexture(probe.texture);
                this.probes.delete(old);
            }
            const fbo = gl.createFramebuffer();
            const texture = this.texture(w,h,gl.RGBA8,gl.RGBA,gl.UNSIGNED_BYTE,null);
            gl.bindFramebuffer(gl.FRAMEBUFFER,fbo);
            gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,texture,0);
            this.probes.set(key,{fbo,texture});
        }
        gl.bindFramebuffer(gl.FRAMEBUFFER,this.probes.get(key).fbo);
        try {
            gl.viewport(0,0,w,h);
            gl.uniform2f(this.u.extent,1,1);
            gl.uniform2f(this.u.offset,0,0);
            gl.uniform1i(this.u.showClipping,false);
            if (point) {
                const source=mode==='snapshot' && this.scene.compare || this.scene;
                const tile=detailAt(source,mode==='original' || mode==='picker');
                const {texture,local}=sampleSource(base,tile,point);
                const [u,v,du,dv]=texture===tile ? tile.uv : [0,0,1,1];
                const dx=du/texture.w, dy=dv/texture.h;
                const x=clamp(Math.floor(local[0]*texture.w),0,texture.w-1);
                const y=clamp(Math.floor(local[1]*texture.h),0,texture.h-1);
                gl.uniform4f(this.u.sampleRect,u+(x-6)*dx,v+(y-6)*dy,w*dx,h*dy);
            } else gl.uniform4f(this.u.sampleRect,0,0,1,1);
            this.pass(mode);
            const data = new Uint8Array(w*h*4);
            gl.readPixels(0,0,w,h,gl.RGBA,gl.UNSIGNED_BYTE,data);
            return {data,w,h};
        } finally {
            gl.bindFramebuffer(gl.FRAMEBUFFER,null);
        }
    }
    render(width, height, beforeDraw) {
        if (!this.scene) return;
        const gl = this.gl, canvas = this.canvas;
        const dpr = window.devicePixelRatio || 1;
        const w = width ?? Math.max(1,Math.round(canvas.clientWidth*dpr));
        const h = height ?? Math.max(1,Math.round(canvas.clientHeight*dpr));
        if (canvas.width !== w) canvas.width = w;
        if (canvas.height !== h) canvas.height = h;
        gl.viewport(0,0,w,h);
        gl.clearColor(14/255,15/255,16/255,1);
        gl.clear(gl.COLOR_BUFFER_BIT);
        gl.uniform4f(this.u.sampleRect,0,0,1,1);
        gl.uniform1i(this.u.showClipping,this.clipping);
        const {ex,ey,pan,centerX,centerY} = this.imageGeometry(w,h,dpr);
        this.pan = pan;
        beforeDraw?.();
        gl.uniform2f(this.u.extent,ex,ey);
        gl.uniform2f(this.u.offset,2*centerX-1,1-2*centerY);
        if (this.split && !this.holdMode) {
            const {minX,maxX} = this.imageBounds();
            this.splitX = clamp(this.splitX,minX,maxX);
            const at = Math.round(w*this.splitX);
            gl.enable(gl.SCISSOR_TEST);
            gl.scissor(0,0,at,h);
            this.pass(this.splitRef);
            gl.scissor(at,0,w-at,h);
            this.pass('graded');
            gl.disable(gl.SCISSOR_TEST);
        } else this.pass(this.holdMode || 'graded');
    }
    renderThumbnailToCanvas(baseTextureInfo,stylePack,lut1Pack,lut2Pack,recipe,targetCanvas) {
        this.thumbnails ??= new StudioGLRenderer(document.createElement('canvas'));
        this.thumbnails.scene = {base:baseTextureInfo,style:stylePack,lut1:lut1Pack,lut2:lut2Pack,recipe};
        const dpr = window.devicePixelRatio || 1;
        const w = Math.max(1,Math.round(targetCanvas.clientWidth*dpr));
        const h = Math.max(1,Math.round(targetCanvas.clientHeight*dpr));
        this.thumbnails.render(w,h);
        targetCanvas.width = w;
        targetCanvas.height = h;
        targetCanvas.getContext('2d').drawImage(this.thumbnails.canvas,0,0);
    }
    dispose() {
        this.thumbnails?.dispose();
        for (const {fbo,texture} of this.probes?.values() || []) {
            this.gl.deleteFramebuffer(fbo);
            this.gl.deleteTexture(texture);
        }
        for (const cache of Object.values(this.caches)) {
            for (const textures of cache.values()) textures.forEach(tex => this.gl.deleteTexture(tex));
            cache.clear();
        }
        this.gl.deleteTexture(this.blank);
        this.gl.deleteProgram(this.program);
        this.scene = null;
    }
}
