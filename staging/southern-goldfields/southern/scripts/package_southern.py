"""Build the Southern Goldfields offline pack from government raster and vector sources."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import sqlite3
import struct

import numpy as np
from osgeo import gdal, ogr, osr
from PIL import Image, ImageDraw

from fetch_southern import BOUNDS, RAW, ROOT

gdal.UseExceptions()
SOURCES={
 'bedrock':'© State of Western Australia (DMPE) 2026 · GSWA interpreted bedrock 1:500 000 · Data and Software Centre',
 'surface':'© Commonwealth of Australia (Geoscience Australia) 2016 · Surface Geology of Australia 1:1 000 000',
 'magnetics':'© State of Western Australia (GSWA) · Brett JW 2023, 40 m magnetic RTP merged grid of WA, 2023 version 1 (DMIRS-100)',
 'hillshade':'© Commonwealth of Australia (Geoscience Australia) · northwest-lit hillshade derived from SRTM DEM',
 'watercourses':'© Commonwealth of Australia (Geoscience Australia) 2016 and AusHydro contributors · Surface Hydrology Regional (83107)',
}

PACK_ID = 'southern-goldfields'
VERSION = '2026-12-06.004'
TITLE = 'Southern Goldfields'
WORLD = math.pi * 6378137
SETTINGS = {
    'bedrock': (11, 24),
    'surface': (11, 48),
    'magnetics': (10, 80),
    'hillshade': (11, 36),
    'watercourses': (11, 22),
}
PNG = b'\x89PNG\r\n\x1a\n'

def mercator(lon, lat):
    return WORLD * lon / 180, 6378137 * math.asinh(math.tan(math.radians(lat)))

def lonlat(x, y):
    return x * 180 / WORLD, math.degrees(math.atan(math.sinh(y / 6378137)))

def extent(z):
    w, s, e, n = BOUNDS
    x1, y1 = mercator(w, n)
    x2, y2 = mercator(e, s)
    tile_step = 2 * WORLD / (1 << z)
    box = (math.floor((x1 + WORLD) / tile_step), math.floor((WORLD - y1) / tile_step),
           math.ceil((x2 + WORLD) / tile_step), math.ceil((WORLD - y2) / tile_step))
    x, y, xr, yr = box
    bounds = (x * tile_step - WORLD, WORLD - yr * tile_step,
              xr * tile_step - WORLD, WORLD - y * tile_step)
    return box, bounds, tile_step / 256

def blank(bounds,res,bands=1):
    west,south,east,north=bounds
    width,height=round((east-west)/res),round((north-south)/res)
    dst=gdal.GetDriverByName('MEM').Create('',width,height,bands,gdal.GDT_Byte)
    dst.SetGeoTransform((west,res,0,north,0,-res))
    crs=osr.SpatialReference(); crs.ImportFromEPSG(3857)
    dst.SetProjection(crs.ExportToWkt())
    return dst

def raster(name,bounds,res):
    raw=RAW/(name+'.png')
    details=json.loads((RAW/(name+'.json')).read_text())
    e=details['extent']
    src=gdal.Translate('',str(raw),format='MEM',outputSRS='EPSG:4326',
        outputBounds=(e['xmin'],e['ymax'],e['xmax'],e['ymin']))
    ds=gdal.Warp('',src,format='MEM',dstSRS='EPSG:3857',outputBounds=bounds,
                 xRes=res,yRes=res,resampleAlg='bilinear',dstAlpha=True)
    return Image.fromarray(np.moveaxis(ds.ReadAsArray(),0,-1)).convert('RGBA')

def bedrock(path,bounds,res):
    src=ogr.Open(f'/vsizip/{path}/ESRI/SHAPEFILES/500k_interpgeop.shp')
    layer=src.GetLayer()
    w,s,e,n=BOUNDS
    layer.SetSpatialFilterRect(w,s,e,n)
    holder=ogr.GetDriverByName('Memory').CreateDataSource('')
    local=holder.CopyLayer(layer,'clipped')
    local.CreateField(ogr.FieldDefn('style_id',ogr.OFTInteger))
    for feature in local:
        digest=hashlib.sha256(str(feature.GetField('CODE')).encode()).digest()
        feature.SetField('style_id',1+digest[0]%8)
        assert not local.SetFeature(feature)
    mask=blank(bounds,res)
    assert not gdal.RasterizeLayer(mask,[1],local,options=['ATTRIBUTE=style_id'])
    lut=np.array([(0,0,0,0),(172,128,114,255),(199,139,89,255),(139,181,164,255),
                  (188,201,138,255),(164,154,196,255),(236,212,139,255),(126,156,165,255),
                  (219,200,160,255)],dtype=np.uint8)
    return Image.fromarray(lut[mask.ReadAsArray()])

def relief(bounds,res):
    vrt=gdal.BuildVRT('',[str(RAW/f'dem-{i}.tif') for i in range(4)])
    w,s,e,n=BOUNDS
    dem=gdal.Warp('',vrt,format='MEM',dstSRS='EPSG:32751',outputBoundsSRS='EPSG:4326',
        outputBounds=(w-.035,s-.035,e+.035,n+.035),xRes=65,yRes=65,resampleAlg='bilinear')
    hill=gdal.DEMProcessing('',dem,'hillshade',
        options=gdal.DEMProcessingOptions(format='MEM',alg='Horn',altitude=38,azimuth=315,zFactor=1.9,computeEdges=True))
    warped=gdal.Warp('',hill,format='MEM',dstSRS='EPSG:3857',outputBounds=bounds,
                     xRes=res,yRes=res,resampleAlg='bilinear',dstAlpha=True)
    intensity,valid=warped.ReadAsArray()
    delta=intensity.astype(np.int16)-round(255*math.sin(math.radians(38)))
    # Leave flat ground transparent. Use dark shadow and light highlights over the underlying map.
    alpha=np.clip((np.abs(delta)-3)*10,0,224)
    alpha=((alpha+4)//8)*8
    alpha=np.where(valid>0,alpha,0).astype(np.uint8)
    dark=delta<0
    result=np.stack((np.where(dark,9,255),np.where(dark,12,247),np.where(dark,18,221),alpha),
                    axis=-1).astype(np.uint8)
    assert np.count_nonzero(alpha)>20000 and np.count_nonzero(alpha==0)>20000
    return Image.fromarray(result)

def line_features(folder):
    for lon in range(119,123):
        for lat in range(-33,-31):
            data=gzip.decompress((folder/f'{lon}_{lat}.bin.gz').read_bytes())
            magic,count=struct.unpack_from('>II',data)
            assert magic==0x47475731
            at=8
            for _ in range(count):
                major,length,x,y=struct.unpack_from('>BIii',data,at)
                at+=13
                coords=[(x/1e6,y/1e6)]
                for _ in range(1,length):
                    deltas=[]
                    for axis in range(2):
                        val=shift=0
                        while True:
                            b=data[at]; at+=1
                            val|=(b&127)<<shift
                            shift+=7
                            if b<128: break
                        deltas.append((val>>1)^-(val&1))
                    x+=deltas[0]; y+=deltas[1]
                    coords.append((x/1e6,y/1e6))
                yield major,coords
            assert at==len(data)

def water(folder,bounds,res):
    west,south,east,north=bounds
    image=Image.new('RGBA',(round((east-west)/res),round((north-south)/res)))
    draw=ImageDraw.Draw(image)
    for major,path in line_features(folder):
        points=[((x-west)/res,(north-y)/res) for lon,lat in path for x,y in [mercator(lon,lat)]]
        draw.line(points,fill=(18,66,104,207),width=3 if major else 2)
        draw.line(points,fill=(75,211,255,245),width=2 if major else 1)
    return image

def build_layer(layer,paths):
    maxzoom,colors=SETTINGS[layer]
    _,bounds,res=extent(maxzoom)
    if layer=='hillshade': image=relief(bounds,res)
    elif layer=='bedrock': image=bedrock(paths.bedrock,bounds,res)
    elif layer=='watercourses': image=water(paths.water,bounds,res)
    else: image=raster(layer,bounds,res)
    west,south,east,north=BOUNDS
    x0,y0=mercator(west,north)
    x1,y1=mercator(east,south)
    inset=tuple(round(v/res) for v in (x0-bounds[0],bounds[3]-y0,x1-bounds[0],bounds[3]-y1))
    masked=Image.new('RGBA',image.size)
    masked.paste(image.crop(inset),inset[:2])
    image.close()
    image=masked
    for z in range(8,maxzoom+1):
        (x0,y0,x1,y1),_,at=extent(z)
        left=x0*256-bounds[0]/at-WORLD/at
        top=y0*256+bounds[3]/at-WORLD/at
        ratio=at/res
        dest=image.transform(((x1-x0)*256,(y1-y0)*256),Image.Transform.AFFINE,
            (ratio,0,left*ratio,0,ratio,top*ratio),
            resample=Image.Resampling.NEAREST if z==maxzoom else Image.Resampling.BILINEAR)
        for x in range(x0,x1):
            for y in range(y0,y1):
                dx,dy=(x-x0)*256,(y-y0)*256
                tile=dest.crop((dx,dy,dx+256,dy+256))
                if not tile.getbbox(): continue
                result=io.BytesIO()
                if layer=='hillshade':
                    rgba=np.asarray(tile)
                    steps=np.minimum(14,(rgba[:,:,3].astype('uint16')+8)//16).astype('uint8')
                    shade=np.where(steps>0,steps+14*(rgba[:,:,0]>128),0).astype('uint8')
                    indexed=Image.fromarray(shade,'P')
                    palette=[0,0,0]+[9,12,18]*14+[255,247,221]*14
                    indexed.putpalette(palette+[0]*(768-len(palette)))
                    indexed.save(result,format='PNG',transparency=bytes([0]+list(range(16,225,16))*2))
                else:
                    tile.quantize(colors=colors,method=Image.Quantize.FASTOCTREE).save(result,format='PNG',optimize=False)
                data=result.getvalue()
                assert data.startswith(PNG)
                yield layer,z,x,y,data
    image.close()

def main():
    parser=ArgumentParser()
    parser.add_argument('--bedrock',type=lambda v:Path(v).resolve(),required=True)
    parser.add_argument('--water',type=lambda v:Path(v).resolve(),required=True)
    args=parser.parse_args()
    out=ROOT/'publish'
    out.mkdir(exist_ok=True)
    p=out/f'{PACK_ID}.ggresearch'
    p.unlink(missing_ok=True)
    with sqlite3.connect(p) as db:
        db.execute('PRAGMA page_size=1024')
        db.executescript('CREATE TABLE metadata(name TEXT PRIMARY KEY,value TEXT NOT NULL);'
            'CREATE TABLE layers(id TEXT PRIMARY KEY,maxzoom INTEGER NOT NULL,attribution TEXT NOT NULL);'
            'CREATE TABLE tiles(layer TEXT,zoom_level INTEGER,tile_column INTEGER,tile_row INTEGER,tile_data BLOB NOT NULL,'
            'PRIMARY KEY(layer,zoom_level,tile_column,tile_row)) WITHOUT ROWID;')
        db.executemany('INSERT INTO metadata VALUES (?,?)',[('schema','geogoose-research-v1'),('region',PACK_ID),
            ('licence','CC BY 4.0'),('version',VERSION),('bounds',','.join(map(str,BOUNDS))),('scheme','xyz')])
        counts={}
        for key,(z,_) in SETTINGS.items():
            db.execute('INSERT INTO layers VALUES (?,?,?)',(key,z,SOURCES[key]))
            db.executemany('INSERT INTO tiles VALUES (?,?,?,?,?)',build_layer(key,args))
            counts[key]=db.execute('SELECT count(*) FROM tiles WHERE layer=?',(key,)).fetchone()[0]
            assert counts[key]>50
            print(key,counts[key],p.stat().st_size,flush=True)
        assert db.execute('pragma quick_check').fetchone()[0]=='ok'
    entry={'id':PACK_ID,'version':VERSION,'title':TITLE,'filename':p.name,'bytes':p.stat().st_size,
           'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bounds':BOUNDS,'counts':counts,
           'licence':'CC BY 4.0','attribution':SOURCES}
    (out/'research-pack-catalog.json').write_text(json.dumps({'schema':'geogoose-research-catalog-v1','packs':[entry]},indent=2)+'\n')
    print(entry['bytes'],entry['sha256'],flush=True)

if __name__=='__main__':
    main()
