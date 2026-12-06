"""Check exact catalogue bounds, native map tiles and hillshade transparency."""
import hashlib,io,json
from pathlib import Path
import sqlite3, sys
from PIL import Image,ImageDraw
import numpy as np
from package_eastern import mercator,WORLD
places={'Coolgardie':(121.16,-30.95),'Kalgoorlie':(121.47,-30.75),
        'Menzies':(121.0297,-29.6947),'Leonora':(121.33,-28.89),'Laverton':(122.4,-28.63)}
root=Path(__file__).resolve().parents[1]/'publish'
p=Path(sys.argv[1]) if len(sys.argv)>1 else root/'eastern-goldfields.ggresearch'
manifest=root/'research-pack-catalog.json'
r=json.loads(manifest.read_text())['packs'][0]
assert p.stat().st_size==r['bytes'] and hashlib.sha256(p.read_bytes()).hexdigest()==r['sha256']

def coord(lon,lat,z):
    x,y=mercator(lon,lat)
    scale=256*(1<<z)/(2*WORLD)
    return (x+WORLD)*scale,(WORLD-y)*scale

def image(db,layer,z,tx,ty):
    row=db.execute('select tile_data from tiles where layer=? and zoom_level=? and tile_column=? and tile_row=?',
                   (layer,z,tx,ty)).fetchone()
    return None if row is None else Image.open(io.BytesIO(row[0])).convert('RGBA')

with sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True) as db:
    assert db.execute('pragma quick_check').fetchone()==('ok',)
    entries=dict(db.execute('select id,maxzoom from layers'))
    assert set(entries)=={'bedrock','surface','magnetics','hillshade','watercourses'}
    assert dict(db.execute('select layer,count(*) from tiles group by layer'))==r['counts']
    for layer,z,x,y,b in db.execute('select * from tiles'):
        assert 0<=x<(1<<z) and 0<=y<(1<<z)
        with Image.open(io.BytesIO(b)) as img:
            assert img.size==(256,256) and img.format=='PNG'
            img.verify()
    for label,(lon,lat) in places.items():
        for layer,z in entries.items():
            x,y=coord(lon,lat,z)
            tx,ty=int(x)//256,int(y)//256
            tile=image(db,layer,z,tx,ty)
            assert tile and tile.getbbox(),(label,layer)
            if layer=='hillshade':
                alpha=np.asarray(tile)[:,:,3]
                assert np.count_nonzero(alpha)==np.count_nonzero(alpha>0)
                assert 0.01<np.mean(alpha==0)<0.99, (label,float(np.mean(alpha==0)))
                assert alpha.max()>80,(label,alpha.max())
        print(label,'all 5 layers found',flush=True)
    if len(sys.argv)==1:
        from PIL import ImageFont
        montage=Image.new('RGB',(1300,800),'#f2efea')
        draw=ImageDraw.Draw(montage)
        title=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',25)
        body=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',16)
        draw.text((32,24),'Eastern Goldfields  |  Offline research pack',font=title,fill='#212429')
        draw.text((32,65),'Kalgoorlie to Leonora and Laverton · rendered from the downloadable tiles',font=body,fill='#393d40')
        box=r['bounds']
        z=10
        left,top=map(int,coord(box[0],box[3],z))
        right,bottom=map(int,coord(box[2],box[1],z))
        canvases={}
        for layer in ['bedrock','surface','magnetics','hillshade','watercourses']:
            pane=Image.new('RGBA',(right-left,bottom-top),(0,0,0,0))
            for tx in range(left//256,right//256+1):
                for ty in range(top//256,bottom//256+1):
                    tile=image(db,layer,z,tx,ty)
                    if tile:pane.paste(tile,(tx*256-left,ty*256-top))
            canvases[layer]=pane
        for i,(heading,layers) in enumerate([('Bedrock fallback + Watercourses',['bedrock','watercourses']),
          ('Surface + Hillshade',['surface','hillshade']),('Magnetics',['magnetics'])]):
            pane=Image.new('RGBA',(right-left,bottom-top),'#d6c7ac')
            for layer in layers:
                source=canvases[layer]
                if layer=='hillshade':
                    source=source.copy();source.putalpha(source.getchannel('A').point(lambda a:round(a*.65)))
                pane.alpha_composite(source)
            pane.thumbnail((388,630),Image.Resampling.LANCZOS)
            px=32+i*422
            montage.paste(pane,(px,120))
            draw.text((px,95),heading,font=body,fill='#212429')
            for label,(lon,lat) in places.items():
                x,y=coord(lon,lat,z)
                xi=(x-left)*pane.width/(right-left)+px
                yi=(y-top)*pane.height/(bottom-top)+120
                draw.ellipse((xi-3,yi-3,xi+3,yi+3),fill='white',outline='#1a1a1a')
                draw.text((xi+5,yi-9),label,font=body,fill='white',stroke_width=2,stroke_fill='#222222')
        draw.text((32,775),'Government source data · CC BY 4.0 · Modifications and attribution in the catalogue',font=body,fill='#393d40')
        montage.save(root/'Eastern-Goldfields-Research-Preview.png')
print(r['bytes'], r['sha256'], sum(r['counts'].values()))
