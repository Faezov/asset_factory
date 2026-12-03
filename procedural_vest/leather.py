"""Seeded leather grain and stitched panels in independent front/back pattern space."""
import math
import random

BUCKLES = (.22, .48, .74)
SIZE = 1024
GUTTER = 12


def uv(panel, s, t):
    u = (GUTTER + (s+1)*.5*(SIZE-2*GUTTER))/SIZE
    v = (GUTTER + t*(SIZE-2*GUTTER))/SIZE
    return ((panel+u)/2, v)


def textures(folder):
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps
    rng = random.Random(37)
    size = (SIZE*2, SIZE)
    def field(width, height):
        return Image.frombytes('L', (width,height), rng.randbytes(width*height)).resize(size, Image.Resampling.BICUBIC)
    coarse = Image.blend(field(27, 16), field(90, 54), .48)
    grain = Image.blend(field(680, 420), field(*size), .4)
    field_mix = Image.blend(coarse, grain, .60)
    colors = ImageOps.colorize(field_mix, '#291811', '#804628')
    paint = Image.new('RGBA', size)
    d = ImageDraw.Draw(paint)
    relief = Image.new('L',size,80)
    ridges = ImageDraw.Draw(relief)
    def xy(panel, s, t):
        u,v = uv(panel, s,t)
        return (round(u*size[0]), round((1-v)*SIZE))
    def stroke(points, width=12, stitch=True):
        d.line(points, fill=(30,15,8,255), width=width+4, joint='curve')
        d.line(points, fill=(127,78,45,252), width=width, joint='curve')
        d.line(points, fill=(68,36,20,255), width=max(1,width-4), joint='curve')
        ridges.line(points,fill=230,width=max(4,width-4),joint='curve')
        if not stitch: return
        phase=0.
        for (x,y),(xx,yy) in zip(points,points[1:]):
            dx,dy=xx-x,yy-y
            length=math.hypot(dx,dy)
            if not length: continue
            along=phase
            while along<length:
                end=min(length,along+4)
                d.line([(x+dx*along/length,y+dy*along/length),(x+dx*end/length,y+dy*end/length)],
                       fill=(160,110,68,230),width=2)
                along+=9
            phase=along-length
    for panel in (0,1):
        def line(coords,width=12):
            stroke([xy(panel,s,t) for s,t in coords],width)
        outlines=[]
        for sign in (-1,1):
            def path(fn, start=0., end=1.):
                return [(sign*(start+(end-start)*i/32), fn(start+(end-start)*i/32)) for i in range(33)]
            seams=[path(lambda s:.71-.14*math.sin(math.pi*s*.95)+.08*s),
                   path(lambda s:.36+.10*(1-s)**2+.07*s),
                   path(lambda s:.54+.065*(1-s)**2+.055*s),
                   path(lambda s:.86+.07*s, .26,1)]
            if panel:
                seams=[path(lambda s:.73+.06*s-.09*math.sin(math.pi*s)),path(lambda s:.19+.055*s)]
            for idx,curve in enumerate(seams):
                pts=[xy(panel,s,t) for s,t in curve]
                d.polygon([*pts,xy(panel,curve[-1][0],1),xy(panel,curve[0][0],1)],
                          fill=(125,78,52,22+idx*5))
                outlines.append((pts,12 if idx else 18))
            line([(sign*.982,.015),(sign*.982,.988)],18)
        for pts,width in outlines: stroke(pts,width)
        line([(-1,.026),(1,.026)],18)
        line([(-1,.987),(1,.987)],16)
        if panel:
            line([(0,.027),(0,.985)],7)
            continue
        for s in (-.034,.034):
            line([(s,.02),(s,.985)],8)
        for t in BUCKLES:
            tab=[(-.29,t-.022),(.26,t-.022),(.31,t),(.26,t+.022),(-.29,t+.022)]
            pts=[xy(panel,s,v) for s,v in tab]
            d.polygon(pts,fill=(75,40,22,255))
            stroke(pts+[pts[0]],5)
            for s in (.105,.16,.215):
                x,y=xy(panel,s,t); d.ellipse((x-3,y-3,x+3,y+3),fill='#3a241a')
    colors = Image.alpha_composite(colors.convert('RGBA'),paint).convert('RGB')
    colors.save(folder/'Leather.png')
    emboss = Image.blend(grain,field(206,108),.18).filter(ImageFilter.GaussianBlur(.5))
    emboss = ImageChops.add(emboss,relief.filter(ImageFilter.GaussianBlur(2.0)),scale=1.3,offset=-32)
    def component(x,y):
        slope=ImageChops.subtract(ImageChops.offset(emboss,x,y),ImageChops.offset(emboss,-x,-y),scale=2.3,offset=128)
        return slope
    Image.merge('RGB',(component(1,0),component(0,-1),Image.new('L',size,253))).save(folder/'Grain.png')
