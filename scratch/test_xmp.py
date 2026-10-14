import re
from PIL import Image

def get_xmp_text(img, path):
    xmp = img.info.get('xmp') or img.info.get('XML:com.adobe.xmp')
    if isinstance(xmp, bytes):
        return xmp.decode('utf-8', errors='ignore')
    if isinstance(xmp, str):
        return xmp
    try:
        with open(path, 'rb') as f:
            chunk = f.read(131072)
            idx = chunk.find(b'<x:xmpmeta')
            if idx != -1:
                end_idx = chunk.find(b'</x:xmpmeta>', idx)
                if end_idx != -1:
                    return chunk[idx:end_idx+12].decode('utf-8', errors='ignore')
    except Exception:
        pass
    return ''

for path in ['projects/metro-omr/uploads/CMRL_Image_11_.jpg', 'projects/metro-omr/uploads/CMRL_Image_2_.jpg']:
    img = Image.open(path)
    txt = get_xmp_text(img, path)
    print(path, 'XMP len:', len(txt))
    m_yaw = re.search(r'GimbalYawDegree=["\']([+-]?\d+(?:\.\d+)?)["\']', txt) or re.search(r'FlightYawDegree=["\']([+-]?\d+(?:\.\d+)?)["\']', txt)
    m_pitch = re.search(r'GimbalPitchDegree=["\']([+-]?\d+(?:\.\d+)?)["\']', txt) or re.search(r'FlightPitchDegree=["\']([+-]?\d+(?:\.\d+)?)["\']', txt)
    m_roll = re.search(r'GimbalRollDegree=["\']([+-]?\d+(?:\.\d+)?)["\']', txt) or re.search(r'FlightRollDegree=["\']([+-]?\d+(?:\.\d+)?)["\']', txt)
    print('  Yaw:', m_yaw.group(1) if m_yaw else None)
    print('  Pitch:', m_pitch.group(1) if m_pitch else None)
    print('  Roll:', m_roll.group(1) if m_roll else None)
