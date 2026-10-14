import glob, sys, re
from PIL import Image
sys.stdout.reconfigure(encoding='utf-8')

for p in glob.glob('projects/metro-omr/uploads/*.jpg'):
    img = Image.open(p)
    xmp = img.info.get('xmp', b'')
    if isinstance(xmp, bytes):
        xmp_str = xmp.decode('utf-8', errors='ignore')
    else:
        xmp_str = str(xmp)
    
    tags = {}
    pattern = re.compile(r'(?:drone-dji|Camera|tiff|exif):([a-zA-Z0-9_]+)=["\']([^"\']+)["\']')
    for m in pattern.finditer(xmp_str):
        tags[m.group(1)] = m.group(2)
        
    print(p)
    for k in ['GimbalYawDegree', 'GimbalPitchDegree', 'GimbalRollDegree', 
              'FlightYawDegree', 'FlightPitchDegree', 'FlightRollDegree', 
              'RelativeAltitude', 'AbsoluteAltitude', 'LRFTargetDistance',
              'LRFTargetLat', 'LRFTargetLon']:
        print(f'   {k}: {tags.get(k)}')
