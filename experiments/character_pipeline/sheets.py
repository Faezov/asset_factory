"""Assemble unretouched comparisons from the stage review PNGs."""
import argparse
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parent

def render(output,rows,columns,width=264):
    canvas=Image.new('RGB',(width*len(columns),(width+31)*len(rows)),'#212529')
    font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',14)
    d=ImageDraw.Draw(canvas)
    for i,label in enumerate(rows):
        for j,name in enumerate(columns):
            im=Image.open(ROOT/label/(name+'.png')).convert('RGB')
            im=im.resize((width,width),Image.Resampling.LANCZOS)
            x,y=j*width,i*(width+31)
            canvas.paste(im,(x,y+31))
            d.text((x+6,y+7),label+'  /  '+name.replace('_',' '),font=font,fill='white')
    canvas.save(ROOT/output,quality=93)

def bones(label):
    root=ROOT/label
    layout=json.loads((root/'projected_joints.json').read_text())
    for view,items in layout.items():
        im=Image.open(root/('rest_'+view+'.png')).convert('RGB')
        d=ImageDraw.Draw(im)
        for name,(head,tail) in items.items():
            if 'Hand' in name and not name.endswith('Hand'): continue
            color='#60e2ef' if 'Left' in name else '#ffb24d' if 'Right' in name else '#e4f67a'
            d.line((tuple(head),tuple(tail)),fill=color,width=3)
            x,y=head
            d.ellipse((x-3,y-3,x+3,y+3),fill=color,outline='black')
        im.save(root/('joints_'+view+'.png'))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('output');p.add_argument('--rows',nargs='+',required=True)
    p.add_argument('--columns',nargs='+',required=True);p.add_argument('--bones',action='store_true')
    a=p.parse_args()
    if a.bones:
        for label in a.rows: bones(label)
    render(a.output,a.rows,a.columns)
