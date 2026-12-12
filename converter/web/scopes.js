import {$,clamp} from './ui.js';

const luma = (r,g,b) => .2126*r + .7152*g + .0722*b;

export function histogram(data) {
    const bins = Array.from({length:4},()=>new Uint32Array(256));
    let shadows = 0, highlights = 0;
    for (let i=0;i<data.length;i+=4) {
        const r=data[i], g=data[i+1], b=data[i+2], peak=Math.max(r,g,b);
        bins[0][r]++; bins[1][g]++; bins[2][b]++;
        bins[3][Math.round(luma(r,g,b))]++;
        if (peak<=1) shadows++;
        if (peak>=254) highlights++;
    }
    const percent = 400/data.length;
    return {bins,shadows:shadows*percent,highlights:highlights*percent};
}

export function drawHistogram({bins,shadows,highlights},clipping) {
    const canvas=$('histogram-canvas'), ctx=canvas.getContext('2d');
    const w=canvas.clientWidth,h=canvas.clientHeight,dpr=window.devicePixelRatio || 1;
    canvas.width=Math.round(w*dpr); canvas.height=Math.round(h*dpr);
    ctx.scale(dpr,dpr);
    ctx.strokeStyle='#515455'; ctx.lineWidth=.5;
    for (let i=1;i<4;i++) {
        ctx.beginPath(); ctx.moveTo(w*i/4,0); ctx.lineTo(w*i/4,h); ctx.stroke();
    }
    const peak=Math.max(...bins.map(b=>Math.max(...b)));
    for (const [n,color] of ['#ed9384','#8bc69b','#8aafe1','#dfdace'].entries()) {
        const counts=bins[n];
        ctx.beginPath(); ctx.moveTo(0,h);
        for (let i=0;i<256;i++) {
            const count=(counts[Math.max(0,i-1)]+2*counts[i]+counts[Math.min(i+1,255)])/4;
            ctx.lineTo(w*i/255,h-1-Math.sqrt(count/peak)*(h-2));
        }
        ctx.lineTo(w,h); ctx.closePath();
        ctx.fillStyle=color+'20'; ctx.fill();
        ctx.strokeStyle=color; ctx.lineWidth=1.25; ctx.stroke();
    }
    for (const [id,label,pct] of [['shadow-clip','暗部',shadows],['highlight-clip','高光',highlights]]) {
        const pill=$(id);
        pill.textContent=label+' '+pct.toFixed(1)+'%';
        pill.classList.toggle('clipped',pct>.05);
        pill.setAttribute('aria-pressed',clipping);
    }
}

const zones = ['0','I','II','III','IV','V','VI','VII','VIII','IX','X'];
export function drawLoupe(renderer,uv,point,picking=false) {
    const graded=renderer.sampleAnalysis(picking?'picker':'graded',uv);
    const ctx=$('loupe-patch').getContext('2d'), image=ctx.createImageData(13,13);
    for (let y=0;y<13;y++) image.data.set(graded.data.subarray((12-y)*52,(13-y)*52),y*52);
    ctx.putImageData(image,0,0);
    const panel=$('spot-loupe'), meter=$('meter-readout'), stage=$('stage').getBoundingClientRect();
    const x=point[0]-stage.left, y=point[1]-stage.top;
    panel.style.left=x+'px';
    panel.style.top=y+'px';
    panel.hidden=false;
    meter.hidden=picking;
    if (picking) return;

    const baseline=renderer.sampleAnalysis('original',uv);
    for (const [id,label,buffer] of [['meter-original','原片',baseline],['meter-graded','当前',graded]]) {
        const rgb=buffer.data.slice(336,339), y=luma(...rgb)/255;
        const el=$(id);
        el.style.setProperty('--sample','rgb('+rgb.join(' ')+')');
        el.textContent=label+' RGB '+rgb.join(' · ')+' / '+Math.round(y*100)+'%';
        if (id==='meter-graded') {
            // Display-referred print zones: black 0, middle gray V, paper white X.
            const linear=Array.from(rgb,v=>v<=10.31475 ? v/3294.6 : ((v/255+.055)/1.055)**2.4);
            const luminance=luma(...linear);
            const lightness=luminance<=.008856 ? 903.3*luminance : 116*Math.cbrt(luminance)-16;
            const zone=clamp(Math.round(lightness/10),0,10);
            $('meter-zone').textContent='Zone '+zones[zone]+' · Luma '+Math.round(y*100)+'%';
        }
    }
    // Only the readout changes sides. The lens stays centered on the pointer.
    const gap=panel.firstElementChild.offsetWidth/2+12;
    const w=meter.offsetWidth, h=meter.offsetHeight;
    const side=x+gap+w<=stage.width-4 ? gap : -gap-w;
    const below=y+gap+h<=stage.height-4 ? gap : -gap-h;
    const fits=x+side>=4;
    meter.style.left=(fits ? side : clamp(x-w/2,4,stage.width-w-4)-x)+'px';
    meter.style.top=(fits ? clamp(y-h/2,4,stage.height-h-4)-y : below)+'px';
}
