"""Rebuild the published two-shirt comparison from the saved measurements and renders."""
from pathlib import Path
import json
from PIL import Image,ImageDraw

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'experiments/shirt_cage'
read=lambda path:json.loads(path.read_text())


def peaks(views):
    return {pose:max(v['peak_px'] for v in cameras.values()) for pose,cameras in views.items()}


def row_metrics(candidate,visibility):
    fit=read(candidate/'fit.json')
    geometry=read(candidate/'metrics.json')
    return dict(triangles=geometry['triangles'],openings=fit['fitted_apertures'],topology=geometry['topology'],
                p95_fit_distortion_pct=fit['fit_distortion']['p95_abs_relative_pct'],
                worst_inside_pct=max(t['inside_pct'] for t in geometry['frames'].values()),
                worst_signed_mm=min(t['min_mm'] for t in geometry['frames'].values()),
                outline_peak_mm=visibility['outline_local_peak_mm'],
                pose_peak_visible_pixels=peaks(visibility['summary']),
                regional_p99_abs_strain_pct={pose:{joint:max((v[joint] or 0) for k,v in visibility['strain_p99'].items()
                    if k.split('_')[0]==pose) for joint in ('shoulder','elbow')} for pose in visibility['summary']},
                reimport=geometry['reimport'])


def sheet(path,rows):
    size=270
    page=Image.new('RGB',(size*5, (size+25)*len(rows)), '#292b2d')
    draw=ImageDraw.Draw(page)
    for j,(tag,files) in enumerate(rows):
        for i,(label,file) in enumerate(files):
            image=Image.open(file).convert('RGB')
            image.thumbnail((size,size),Image.Resampling.LANCZOS)
            x=i*size;y=j*(size+25)
            draw.text((x+7,y+6),tag+' / '+label,fill='white')
            page.paste(image,(x+(size-image.width)//2,y+25))
    page.save(path,quality=92)


def main():
    report={};rows=[]
    for n,key in [('linen','cage'),('belted','belted')]:
        def candidate(suffix):
            d=ROOT/'experiments/equipment'/f'{n}_shirt_{suffix}'/'shirt'/'release.json'
            return Path(read(d)['candidate'])
        base=candidate('cage');final=candidate('refined')
        old=OUT/'validation'/key;extra=OUT/'validation'/(n+'_extra')
        original=read(old/'visibility.json');more=read(extra/'visibility.json')
        for field in ['summary','strain_p99']:original[field].update(more[field])
        review=final/'pose_review'
        refined=read(review/'visibility.json');masked=read(review/'masked/visibility.json')
        report[n]=dict(previous=row_metrics(base,original),refined=row_metrics(final,refined),
                       equipped_peak_visible_pixels=peaks(masked['summary']),body_mask=read(review/'mask.json'),
                       godot=read(review/'godot.json'),states=len(refined['frames']),cameras=4)
        if n=='linen':
            control=OUT/'validation/linen_mask_control'
            report[n]['previous_same_mask_policy']=peaks(read(control/'masked/visibility.json')['summary'])
        poses=[('Run','run_quarter'),('Raised','raised_quarter'),('Reach','reach_quarter'),('Elbow','elbow_quarter')]
        for tag,engine,art in [('previous',old,extra),('equipped',review,review)]:
            rows.append((n+' '+tag,[('Godot walk',engine/'godot.png')]+[(label,art/(fname+'.png')) for label,fname in poses]))
    (OUT/'comparison.json').write_text(json.dumps(report,indent=2)+'\n')
    sheet(OUT/'comparison.jpg',rows)


if __name__=='__main__':main()
