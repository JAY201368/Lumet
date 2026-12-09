import {adjustmentGains} from './wb_model.js';
import {clamp} from './ui.js';

// All incoming image rows are already EXIF-oriented, top to bottom.
const vertex = `#version 300 es
uniform vec2 extent, offset;
out vec2 uv;
void main() {
    vec2 p = vec2(gl_VertexID & 1, gl_VertexID >> 1);
    uv = p;
    gl_Position = vec4((p * 2.0 - 1.0) * extent * vec2(1,-1) + offset, 0, 1);
}`;
const fragment = `#version 300 es
precision highp float;
precision highp int;
precision highp sampler2D;
in vec2 uv;
out vec4 color;
uniform sampler2D base, gammaCurve, toneCurve, lowCube, highCube, lut1, lut2;
uniform bool styled, toneEnabled;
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
void main() {
    vec3 rgb = clamp(clamp(texture(base,uv).rgb*wb,0.,1.)*brightness,0.,1.);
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
    color = vec4(floor(rgb*255.)/255.,1);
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
        this.caches = {base:new Map(), style:new Map(), lut:new Map()};
        this.blank = this.texture(1,1,gl.RGBA8,gl.RGBA,gl.UNSIGNED_BYTE,new Uint8Array(4));
        this.zoom = null; // null fits. 1 maps one output pixel to one physical display pixel.
        this.pan = [0,0]; // CSS pixels
        this.splitX = .5;
        this.split = this.hold = false;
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
        else if (kind === 'base') {
            entry = [this.texture(pack.w,pack.h,gl.RGBA16F,gl.RGBA,gl.HALF_FLOAT,new Uint16Array(pack.data),true)];
        } else {
            const floats = new Float32Array(pack.data), n = 33**3*4;
            const cube = start => this.texture(1089,33,gl.RGBA32F,gl.RGBA,gl.FLOAT,floats.subarray(start,start+n));
            const curve = start => this.texture(2048,1,gl.R32F,gl.RED,gl.FLOAT,floats.subarray(start,start+2048));
            entry = kind === 'lut' ? [cube(0)] : [curve(0),cube(2048),cube(2048+n),curve(2048+2*n)];
        }
        cache.set(pack,entry);
        if (cache.size > (kind === 'base' ? 12 : kind === 'lut' ? 32 : 16)) {
            const first = cache.keys().next().value;
            cache.get(first).forEach(texture => gl.deleteTexture(texture));
            cache.delete(first);
        }
        return entry;
    }
    get fit() {
        const {outW,outH} = this.scene.base;
        return Math.min(this.canvas.width/outW, this.canvas.height/outH);
    }
    imageGeometry(w,h,dpr) {
        const {outW,outH} = this.scene.base;
        const fit = Math.min(w/outW,h/outH);
        const scale = Math.max(fit,this.zoom ?? fit);
        const ex = outW*scale/w, ey = outH*scale/h;
        const maxPanX = Math.max(0,(ex-1)*w)/(2*dpr);
        const maxPanY = Math.max(0,(ey-1)*h)/(2*dpr);
        const pan = [clamp(this.pan[0],-maxPanX,maxPanX),clamp(this.pan[1],-maxPanY,maxPanY)];
        return {ex,ey,pan};
    }
    imageBounds() {
        const canvas = this.canvas;
        if (!this.scene || !canvas.clientWidth || !canvas.clientHeight)
            return {minX:0,maxX:1,minY:0,maxY:1};
        const dpr = window.devicePixelRatio || 1;
        const w = canvas.width || Math.max(1,Math.round(canvas.clientWidth*dpr));
        const h = canvas.height || Math.max(1,Math.round(canvas.clientHeight*dpr));
        const {ex,ey,pan} = this.imageGeometry(w,h,dpr);
        const x = .5+pan[0]*dpr/w, y = .5+pan[1]*dpr/h;
        return {minX:clamp(x-ex/2,0,1),maxX:clamp(x+ex/2,0,1),
            minY:clamp(y-ey/2,0,1),maxY:clamp(y+ey/2,0,1)};
    }
    render(width, height) {
        if (!this.scene) return;
        const gl = this.gl, canvas = this.canvas;
        const dpr = window.devicePixelRatio || 1;
        const w = width ?? Math.max(1,Math.round(canvas.clientWidth*dpr));
        const h = height ?? Math.max(1,Math.round(canvas.clientHeight*dpr));
        if (canvas.width !== w) canvas.width = w;
        if (canvas.height !== h) canvas.height = h;
        gl.viewport(0,0,w,h);
        gl.clearColor(18/255,18/255,18/255,1);
        gl.clear(gl.COLOR_BUFFER_BIT);
        const {base, style, baseline, lut1, lut2, recipe} = this.scene;
        const {ex,ey,pan} = this.imageGeometry(w,h,dpr);
        this.pan = pan;
        gl.uniform2f(this.u.extent,ex,ey);
        gl.uniform2f(this.u.offset,2*this.pan[0]*dpr/w,-2*this.pan[1]*dpr/h);
        const pass = original => {
            const pack = original ? baseline : style;
            const [gamma,low,high,tone] = this.textures('style',pack);
            const baseTex = this.textures('base',base)[0];
            const a = original ? null : lut1, b = original ? null : lut2;
            const textures = [baseTex,gamma,low,high,tone,this.textures('lut',a)[0],this.textures('lut',b)[0]];
            const names = ['base','gammaCurve','lowCube','highCube','toneCurve','lut1','lut2'];
            textures.forEach((tex,i) => {
                gl.activeTexture(gl.TEXTURE0+i);
                gl.bindTexture(gl.TEXTURE_2D,tex || this.blank);
                gl.uniform1i(this.u[names[i]],i);
            });
            const {brightness, wbR, wbB} = original
                ? {brightness: 1, wbR: 1, wbB: 1}
                : adjustmentGains(recipe.exposure_ev, recipe.wb_temp, recipe.wb_tint, base);
            gl.uniform3f(this.u.wb, wbR, 1, wbB);
            gl.uniform1f(this.u.brightness, Math.fround(brightness) * Math.fround(base.green));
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
        };
        if (this.split && !this.hold) {
            const {minX,maxX} = this.imageBounds();
            this.splitX = clamp(this.splitX,minX,maxX);
            const at = Math.round(w*this.splitX);
            gl.enable(gl.SCISSOR_TEST);
            gl.scissor(0,0,at,h);
            pass(true);
            gl.scissor(at,0,w-at,h);
            pass(false);
            gl.disable(gl.SCISSOR_TEST);
        } else pass(this.hold);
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
        for (const cache of Object.values(this.caches)) {
            for (const textures of cache.values()) textures.forEach(tex => this.gl.deleteTexture(tex));
            cache.clear();
        }
        this.gl.deleteTexture(this.blank);
        this.gl.deleteProgram(this.program);
        this.scene = null;
    }
}
