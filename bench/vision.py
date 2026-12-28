"""Fixed rig and generic RGB region suggestions. No knowledge of the goal or simulator."""
import io,math
import numpy as np
import cv2
from PIL import Image,ImageDraw,ImageFont
from scipy.spatial.transform import Rotation

# Static calibration of the published floor scene. Measured pixel u is mirrored
# relative to OpenGL x, because both raw image axes have already been reversed.
CAM=np.array([.8965773716836134,5.216182733499864e-7,.65])
ROT=Rotation.from_quat([.3432307541370392,.3432314395904541,
                        .6182177066802979,.6182166934013367]).as_matrix()
SPAN=2*math.tan(math.pi/8)

def ray(u,v):
    return ROT @ np.array([(.5-u/999)*SPAN,(.5-v/999)*SPAN,-1.])

def locate(u,v,height):
    d=ray(u,v)
    return CAM + d*((height/1000-CAM[2])/d[2])

def regions(rgb):
    # A simple high-contrast foreground detector on light work surfaces.
    # No labels, depth, object IDs, stored templates, or queried camera matrices.
    sat=cv2.cvtColor(rgb,cv2.COLOR_RGB2HSV)[:,:,1]
    gray=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
    mask=((sat>70) | (gray < cv2.GaussianBlur(gray,(41,41),0).astype(float)-22))
    mask=cv2.morphologyEx(mask.astype(np.uint8),cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
    boxes=[]
    for contour in cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]:
        x,y,w,h=cv2.boundingRect(contour)
        if (min(w,h)<5 or max(w,h)>100 or not x*y or x+w>=256 or y+h>=256
            or cv2.contourArea(contour)<40):continue
        u,v=(x+w/2)*999/256,(y+h/2)*999/256
        # Estimate center height by assuming the silhouette stands on a plane
        # and has comparable base width and depth. A hint, never a binding.
        d=ray(u,v)
        dz=-d[2]/np.linalg.norm(d)
        half_base=min(.45*h,w*dz*.5)
        foot=locate(u,(y+h-half_base)*999/256,0)
        estimate=CAM[2]+d[2]*(foot[0]-CAM[0])/d[0]
        boxes.append(dict(u=round(u),v=round(v),width_px=w,height_px=h,
                          z_hint_mm=round(np.clip(1000*estimate,16,165))))
    return sorted(boxes,key=lambda b:b["u"])

def render(rgb,boxes=None):
    pic=Image.fromarray(rgb).resize((768,768),Image.Resampling.BICUBIC)
    if boxes is not None:
        pen=ImageDraw.Draw(pic)
        font=ImageFont.load_default(size=17)
        for n in range(100,1000,100):
            p=n*768//999
            for a,b in ((p,3),(2,p)):
                pen.text((a,b),str(n),fill="white",font=font,stroke_width=1,stroke_fill="black")
        for i,b in enumerate(boxes):
            x,y=b["u"]*768/999,b["v"]*768/999
            pen.ellipse((x-4,y-4,x+4,y+4),outline="#35fff2",width=2)
            pen.text((x+6,y-10),str(i+1),font=font,fill="#35fff2",stroke_width=2,stroke_fill="black")
    out=io.BytesIO()
    pic.save(out,format="PNG")
    return out.getvalue()
