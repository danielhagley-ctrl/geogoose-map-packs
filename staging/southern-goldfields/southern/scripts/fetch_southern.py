"""Download the verified government rasters for the Southern Goldfields region."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen
import json
import time
from osgeo import gdal


ROOT = Path(__file__).resolve().parents[1]
DEM = 'https://services.ga.gov.au/gis/services/DEM_SRTM_1Second_2024/MapServer/WCSServer'
MAG = 'https://services.slip.wa.gov.au/public/rest/services/SLIP_Public_Services/DMIRS_Imagery_Service/MapServer'
SURFACE = 'https://services.ga.gov.au/gis/rest/services/GA_Surface_Geology/MapServer/11'

def url(endpoint, **params):
    return endpoint + '?' + urlencode(params)

def fetch(endpoint):
    for attempt in range(3):
        try:
            request = Request(endpoint, headers={'User-Agent': 'GeoGoose GIS preparation'})
            with urlopen(request, timeout=60) as response:
                return response.read()
        except OSError:
            if attempt == 2:
                raise
            time.sleep(attempt + 1)

def js(endpoint):
    payload = json.loads(fetch(endpoint))
    if 'error' in payload:
        raise RuntimeError(payload['error'])
    return payload

def save(path, data):
    pending = path.with_suffix(path.suffix + '.part')
    pending.write_bytes(data)
    pending.replace(path)


BOUNDS = (119.0,-33.0,122.85,-31.0)
RAW = ROOT/'raw'/'southern-goldfields'
RAW.mkdir(parents=True,exist_ok=True)
gdal.UseExceptions()

def exported(key, service, layer):
    path=RAW/f'{key}.png'
    if path.exists() and (RAW/f'{key}.json').is_file():
        return
    query=url(service+'/export',f='json',bbox=','.join(map(str,BOUNDS)),bboxSR=4326,imageSR=4326,
              size='3260,1695',layers=f'show:{layer}',format='png32',transparent='true')
    result=js(query)
    png=fetch(urljoin(query,result['href']))
    assert png.startswith(b'\x89PNG\r\n\x1a\n')
    result['request']=query
    save(path,png)
    save(RAW/f'{key}.json',json.dumps(result).encode())
    assert gdal.Open(str(path)).RasterXSize==3260
    print(key,len(png),flush=True)

def elevation(index,bounds):
    path=RAW/f'dem-{index}.tif'
    if path.is_file():
        return
    bounds=[v+(-.015 if i<2 else .015) for i,v in enumerate(bounds)]
    req=url(DEM,service='WCS',version='1.0.0',request='GetCoverage',coverage='1',CRS='EPSG:4326',
            response_crs='EPSG:4326',bbox=','.join(map(str,bounds)),resx=1/1500,resy=1/1500,format='GeoTIFF')
    contents=fetch(req)
    assert contents[:4] in (b'II*\x00',b'MM\x00*',b'II+\x00',b'MM\x00+'),contents[:300]
    save(path,contents)
    save(path.with_suffix('.url'),req.encode())
    assert gdal.Open(str(path)).RasterXSize>1000
    print(path.name,len(contents),flush=True)

if __name__=='__main__':
    w,s,e,n=BOUNDS
    x,y=(w+e)/2,(s+n)/2
    areas=[(w,s,x,y),(x,s,e,y),(w,y,x,n),(x,y,e,n)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        tasks=[pool.submit(exported,'magnetics',MAG,13),pool.submit(exported,'surface',SURFACE.rsplit('/',1)[0],11)]
        tasks.extend(pool.submit(elevation,i,area) for i,area in enumerate(areas))
        for task in tasks:
            task.result()
