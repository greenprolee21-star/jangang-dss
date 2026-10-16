"""AWS Terrain Tiles(terrarium, 키 불필요)에서 지점 표고(m)를 읽는다. 표준 라이브러리만 사용."""
import math, io, urllib.request, struct, zlib
def tile(lat, lon, z):
    n = 2**z; xf = (lon+180)/360*n
    yf = (1-math.log(math.tan(math.radians(lat))+1/math.cos(math.radians(lat)))/math.pi)/2*n
    return int(xf), int(yf), int((xf % 1)*256), int((yf % 1)*256)
cache = {}
def png_rgb(data):
    # minimal PNG decoder for 8-bit RGB/RGBA, filter types 0-4
    pos = 8; idat = b""; w = h = ct = None
    while pos < len(data):
        ln = struct.unpack(">I", data[pos:pos+4])[0]; typ = data[pos+4:pos+8]; body = data[pos+8:pos+8+ln]; pos += 12+ln
        if typ == b"IHDR": w, h, bd, ct = struct.unpack(">IIBB", body[:10])
        elif typ == b"IDAT": idat += body
    raw = zlib.decompress(idat); bpp = 4 if ct == 6 else 3; stride = w*bpp
    rows = []; prev = bytearray(stride); i = 0
    for _ in range(h):
        f = raw[i]; line = bytearray(raw[i+1:i+1+stride]); i += 1+stride
        for x in range(stride):
            a = line[x-bpp] if x >= bpp else 0; b = prev[x]; c = prev[x-bpp] if x >= bpp else 0
            if f == 1: line[x] = (line[x]+a) & 255
            elif f == 2: line[x] = (line[x]+b) & 255
            elif f == 3: line[x] = (line[x]+(a+b)//2) & 255
            elif f == 4:
                p = a+b-c; pa, pb, pc = abs(p-a), abs(p-b), abs(p-c)
                line[x] = (line[x]+(a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(line); prev = line
    return rows, bpp
def elev(lat, lon, z=15):
    x, y, px, py = tile(lat, lon, z)
    if (x, y) not in cache:
        d = urllib.request.urlopen(f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png", timeout=30).read()
        cache[(x, y)] = png_rgb(d)
    rows, bpp = cache[(x, y)]; r, g, b = rows[py][px*bpp:px*bpp+3]
    return r*256 + g + b/256 - 32768
