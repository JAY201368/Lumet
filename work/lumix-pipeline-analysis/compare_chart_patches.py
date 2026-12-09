"""Fixed chart ROIs for the daylight ISO800 phone reference pair only."""
import argparse,json
from pathlib import Path
import cv2,numpy as np


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--rendered',type=Path,required=True)
    p.add_argument('--standard',type=Path,required=True)
    p.add_argument('--natural',type=Path,required=True)
    p.add_argument('--report',type=Path,required=True)
    args=p.parse_args();out={}
    for style in ('standard','natural'):
        a=cv2.imread(str(args.rendered/(style+'.png')))
        b=cv2.imread(str(getattr(args,style)))
        if a is None or b is None or a.shape!=(4000,6000,3) or a.shape!=b.shape:
            raise ValueError('Expected aligned 6000x4000 images of the specified chart')
        rows=[]
        for row,y in enumerate((92,119,147,175)):
            for col,x in enumerate((380,408,436,464,492,520)):
                cx,cy=round(x*6000/900),round(y*4000/600)
                aa=a[cy-25:cy+25,cx-25:cx+25].mean((0,1));bb=b[cy-25:cy+25,cx-25:cx+25].mean((0,1))
                rows.append(dict(row=row,column=col,center=[cx,cy],side=50,
                    independent_rgb=aa[::-1].tolist(),phone_rgb=bb[::-1].tolist(),delta_rgb=(aa-bb)[::-1].tolist()))
        out[style]=dict(patches=rows,mean_abs_patch_channel_error=float(np.abs([r['delta_rgb'] for r in rows]).mean()),max_abs_patch_channel_error=float(np.abs([r['delta_rgb'] for r in rows]).max()))
    args.report.write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps({s:{k:v for k,v in r.items() if k!='patches'} for s,r in out.items()},indent=2))


if __name__=='__main__':main()
