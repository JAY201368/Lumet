"""Recovered three demosaic kernels; host parameters are supplied explicitly.

preProcess consumes Bayer and emits seven uint16 fields. firstProcess emits
(Y uint16, Cb int16, Cr int16); secondProcess emits BGR uint16.
These labels describe original storage, not standardized video YCbCr encoding.
"""


def second_process(pixels, width, height):
    if not isinstance(width,int) or not isinstance(height,int) or min(width,height)<=0 or len(pixels)!=width*height:
        raise ValueError('Invalid dimensions')
    if any(len(p)!=3 or not all(isinstance(v,int) for v in p) or not 0<=p[0]<=65535
           or not all(-32768<=v<=32767 for v in p[1:]) for p in pixels):
        raise ValueError('Expected (uint16,int16,int16)')
    # Recovered asymmetric kernel; top-right is absent and center has weight 5.
    weights=((-1,-1,1),(0,-1,2),(-1,0,2),(0,0,5),(1,0,2),(-1,1,1),(0,1,2),(1,1,1))
    def coordinate(value,limit):
        # AIR uses unsigned arithmetic/clamp: -1 wraps before clamping.
        return min(value & 0xffffffff,limit-1)
    result=[]
    for y in range(height):
        for x in range(width):
            base=pixels[y*width+x][0]
            chroma=[]
            for channel in (1,2):
                total=sum(weight*pixels[coordinate(y+dy,height)*width+coordinate(x+dx,width)][channel]
                          for dx,dy,weight in weights)
                average=total//16 if total>=0 else -((-total)//16)
                chroma.append(max(0,min(65535,base+average)))
            result.append((chroma[0],base,chroma[1]))
    return result


def _coord(value, size):
    return min(value & 0xffffffff, size-1)


def _trunc_div(value, divisor):
    sign = -1 if (value < 0) != (divisor < 0) else 1
    return sign * (abs(value)//abs(divisor))


def pre_process(samples, width, height, color_address=0):
    """Original preProcess: seven uint16 fields per pixel, in original order."""
    if (not isinstance(width,int) or not isinstance(height,int) or min(width,height)<=0
            or len(samples)!=width*height or color_address not in range(4)):
        raise ValueError('Invalid Bayer dimensions/color address')
    if any(not isinstance(v,int) or not 0<=v<=65535 for v in samples):
        raise ValueError('Expected uint16 Bayer')
    def at(x,y):return samples[_coord(y,height)*width+_coord(x,width)]
    def interpolate(x,y,vertical):
        a,b,c,d = [at(x,y+k) if vertical else at(x+k,y) for k in (-3,-1,1,3)]
        value=_trunc_div(4*(b+c)+_trunc_div(c-a,2)+_trunc_div(d-b,-2),8)
        return max(0,min(65535,value))
    def error(x,y):
        eh=ev=0
        for dy,wy in zip(range(-3,4),(1,2,3,4,3,2,1)):
            yy=_coord(y+dy,height)
            for dx,wx in zip(range(-3,4),(1,2,3,4,3,2,1)):
                xx=_coord(x+dx,width)
                weight=wx*wy
                eh+=weight*abs(at(xx-1,yy)-at(xx+1,yy))
                ev+=weight*abs(at(xx,yy-1)-at(xx,yy+1))
        return min(65535,eh*16//256),min(65535,ev*16//256)
    output=[]
    for y in range(height):
        for x in range(width):
            value=at(x,y);h=interpolate(x,y,False);v=interpolate(x,y,True)
            eh,ev=error(x,y)
            selected,err=(v,ev) if ev<eh else (h,eh)
            site=((y%2)*2+x%2)^color_address
            if site==0:pixel=(value,value,selected,err,0,0,65535)
            elif site==1:pixel=(value,h,value,eh,v,value,ev)
            elif site==2:pixel=(value,v,value,ev,h,value,eh)
            else:pixel=(value,0,0,65535,value,selected,err)
            output.append(pixel)
    return output


def first_process(pixels, width, height, params):
    """Adaptive reconstruction + inverse-log. Explicit host parameters required."""
    import math
    from reference_frontend import f32
    if min(width,height)<=0 or len(pixels)!=width*height:
        raise ValueError('Invalid dimensions')
    if any(len(p)!=7 or any(not isinstance(v,int) or not 0<=v<=65535 for v in p) for p in pixels):
        raise ValueError('Expected seven uint16 fields')
    epsilon,log_epsilon,multiplier,color=params
    if color not in range(4) or not all(math.isfinite(v) for v in params[:3]):
        raise ValueError('Invalid inverse-log params')
    clamp=lambda v:max(0,min(65535,v))
    def at(x,y):return pixels[_coord(y,height)*width+_coord(x,width)]
    def difference(neighbors,base):
        minimum=min(p[base+2] for p in neighbors)
        threshold=333*minimum//256
        selected=[p[base]-p[base+1] for p in neighbors if p[base+2]<threshold]
        if selected:return _trunc_div(sum(selected),len(selected))
        # Strict improvement only; if every error is sentinel 65535 use zero.
        best=65535;value=0
        for p in neighbors:
            if p[base+2]<best:best=p[base+2];value=p[base]-p[base+1]
        return value
    def original(x,y,fallback):
        return pixels[y*width+x][0] if 0<=x<width and 0<=y<height else fallback
    def limit(value,x,y,green=False):
        offsets=((0,-1),(-1,0),(1,0),(0,1)) if green else tuple((dx,dy) for dy in (-1,0,1) for dx in (-1,0,1) if dx or dy)
        values=[original(x+dx,y+dy,value) for dx,dy in offsets]
        low,high=min(values),max(values)
        if green:
            spread=high-low
            low-=spread;high+=spread
        return max(low,min(high,value)) & 65535
    result=[]
    for y in range(height):
        for x in range(width):
            neighbors=[at(x+dx,y+dy) for dy in (-1,0,1) for dx in (-1,0,1)]
            dr,db=difference(neighbors,1),difference(neighbors,4)
            source=at(x,y)[0];site=((y%2)*2+x%2)^color
            if site==0:
                g=clamp(source-dr);b=clamp(g+db)
                channels=(limit(g,x,y,True),limit(b,x,y),source)
            elif site==3:
                g=clamp(source-db);r=clamp(g+dr)
                channels=(limit(g,x,y,True),source,limit(r,x,y))
            else:
                channels=(source,limit(clamp(source+db),x,y),limit(clamp(source+dr),x,y))
            # Original aggregate stores log B/R in signed 16-bit slots.
            g,b,r=channels
            signed=lambda v:v if v<32768 else v-65536
            linear=[]
            for value in (g,signed(b),signed(r)):
                exponent=f32(f32(value*multiplier)+log_epsilon)
                converted=f32(f32(math.exp(exponent))-epsilon)
                if not math.isfinite(converted) or not -2147483648<converted<2147483647:
                    raise ValueError('Inverse-log conversion outside audited int32 domain')
                linear.append(converted)
            g,b,r=linear
            result.append((clamp(math.floor(f32(g+.5))),
                           max(-32768,min(32767,int(b)-int(g))),
                           max(-32768,min(32767,int(r)-int(g)))))
    return result
