"""Independent sharpPreProcess reconstruction; final sharpening remains separate."""
from reference_chroma import _validate


def sharp_preprocess(pixels, width, height):
    """Return BGR plus three signed int16 high-pass residuals.

    The 5x5 footprint excludes corners and its center from the mean.
    Negative coordinates wrap to uint32 before clamping, as in the kernel.
    """
    _validate(pixels, width, height)
    offsets = [(dx, dy) for dy in range(-2, 3) for dx in range(-2, 3)
               if (dx or dy) and not (abs(dx) == abs(dy) == 2)]
    def at(x, y):
        return pixels[min(y & 0xffffffff, height-1)*width + min(x & 0xffffffff, width-1)]
    result = []
    for y in range(height):
        for x in range(width):
            center = pixels[y*width+x]
            neighbors = [at(x+dx, y+dy) for dx, dy in offsets]
            residual = []
            for channel in range(3):
                delta = center[channel] - sum(p[channel] for p in neighbors)//20
                residual.append((delta+32768) % 65536-32768)
            result.append(tuple(center)+tuple(residual))
    return result


def _trunc_div(value, divisor):
    return (1 if value >= 0 else -1)*(abs(value)//divisor)


def sharp_process(pixels, width, height, *, pixel_max, factor):
    """Apply recovered residual limiter and piecewise gain; output clamps to 4095.

    pixel_max sets thresholds, not the final clipping ceiling. Bounds here are
    an audited research domain, not an assertion about the Lab user interface.
    """
    import math
    from reference_frontend import f32
    if not all(isinstance(v,int) and v>0 for v in (width,height)) or len(pixels)!=width*height:
        raise ValueError('Invalid dimensions')
    if any(len(p)!=6 or any(not isinstance(v,int) for v in p)
           or any(not 0<=v<=65535 for v in p[:3])
           or any(not -32768<=v<=32767 for v in p[3:]) for p in pixels):
        raise ValueError('Expected BGR uint16 and signed int16 residuals')
    if not math.isfinite(pixel_max) or not 1<=pixel_max<=65535 or not math.isfinite(factor) or not -4<=factor<=4:
        raise ValueError('Outside audited sharpening domain')
    pixel_max=f32(pixel_max)
    gain=int(f32(f32(factor)*1024))
    low=int(f32(pixel_max/512))
    high=int(f32(pixel_max*22/1024))
    limit=int(f32(pixel_max*20/1024))
    base=_trunc_div((high-low)*gain,256)
    def at(x,y):
        return pixels[min(y & 0xffffffff,height-1)*width+min(x & 0xffffffff,width-1)]
    result=[]
    for y in range(height):
        for x in range(width):
            center=pixels[y*width+x];out=[]
            for c in range(3):
                delta=center[c+3];magnitude=abs(delta)
                if magnitude>low:
                    neighbors=sorted(at(x+dx,y+dy)[c+3] for dy in (-1,0,1) for dx in (-1,0,1) if dx or dy)
                    if delta>0:
                        bound=neighbors[-2]
                        if bound<delta:
                            gap=delta-bound
                            delta=bound if gap<limit else max(-delta,bound+limit-gap)
                        magnitude=delta
                    else:
                        bound=neighbors[1]
                        if bound>delta:
                            gap=bound-delta
                            delta=bound if gap<limit else min(-delta,bound-limit+gap)
                        magnitude=-delta
                if magnitude>0:
                    sign=-1 if delta<0 else 1
                    if magnitude<=low:
                        delta=max(-magnitude,min(magnitude,sign*_trunc_div(magnitude-low,2)))
                    elif magnitude<=high:
                        delta=sign*_trunc_div((magnitude-low)*gain,256)
                    else:
                        delta=sign*max(0,(magnitude-high)//4+base)
                out.append(max(0,min(4095,center[c]+delta)))
            result.append(tuple(out))
    return result
