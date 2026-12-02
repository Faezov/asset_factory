"""Assemble labelled rows from the unedited render PNGs."""
from pathlib import Path
import argparse
from PIL import Image, ImageDraw, ImageFont

root = Path(__file__).resolve().parent
p = argparse.ArgumentParser()
p.add_argument('output')
p.add_argument('rows',nargs='+',help='relative render directory')
a = p.parse_args()
width, height = 294, 315
views = ['front','side','back','three_quarter']
im = Image.new('RGB',(width*4,(height+32)*len(a.rows)),(31,34,37))
d = ImageDraw.Draw(im)
font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',16)
for i, row in enumerate(a.rows):
    for j,view in enumerate(views):
        tile = Image.open(root/row/(view+'.png')).convert('RGB')
        tile.thumbnail((width,height), Image.Resampling.LANCZOS)
        x, y = j*width, i*(height+32)
        im.paste(tile,(x,y+32))
        d.text((x+8,y+6),row+'   '+view.replace('_',' '),font=font,fill='white')
im.save(root/a.output)
