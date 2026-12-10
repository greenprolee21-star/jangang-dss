"""ESA WorldCover 2021 (10 m 토지피복)에서 분석 격자 범위만 잘라 data/v2/landcover_grid.npz로 저장한다.

- 원자료: ESA WorldCover 10m 2021 v200 (CC BY 4.0). AWS 공개 버킷의 Cloud Optimized GeoTIFF.
  © ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium
- 파일 전체(수백 MB)를 받지 않고, 필요한 타일만 HTTP Range 요청으로 읽는다. 새 패키지 없이 requests + zlib + numpy로 푼다.
- 저장값: 분석 격자(lib/field.load_grid) 칸마다 가장 가까운 WorldCover 화소의 분류 코드.
  10 수목, 20 관목, 30 초지, 40 농경지, 50 시가지, 60 나지, 80 물, 90 습지, 95 맹그로브, 100 이끼

실행: python scripts/fetch_landcover.py
"""
import struct
import sys
import zlib
from pathlib import Path

import numpy as np
import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from lib import field  # noqa: E402

URL = "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_{tile}_Map.tif"
UA = {"User-Agent": "Mozilla/5.0 (compatible; jangang-dss-student/0.2)"}
OUT = ROOT / "data" / "v2" / "landcover_grid.npz"


def get_range(url: str, start: int, length: int) -> bytes:
    r = requests.get(url, headers={**UA, "Range": f"bytes={start}-{start + length - 1}"}, timeout=60)
    r.raise_for_status()
    return r.content


class COG:
    """최소한의 GeoTIFF 타일 읽기 (리틀엔디언 TIFF/BigTIFF, Deflate, 첫 IFD만)."""

    TYPES = {1: "B", 2: "c", 3: "H", 4: "I", 12: "d", 16: "Q"}
    SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 12: 8, 16: 8}

    def __init__(self, url: str):
        self.url = url
        head = get_range(url, 0, 65536)
        assert head[:2] == b"II", "리틀엔디언 TIFF만 지원"
        self.big = struct.unpack_from("<H", head, 2)[0] == 43
        if self.big:
            ifd = struct.unpack_from("<Q", head, 8)[0]
            n = struct.unpack_from("<Q", head, ifd)[0]
            ent, esz, cfmt = ifd + 8, 20, "<Q"
        else:
            ifd = struct.unpack_from("<I", head, 4)[0]
            n = struct.unpack_from("<H", head, ifd)[0]
            ent, esz, cfmt = ifd + 2, 12, "<I"
        inline = 8 if self.big else 4
        self.tags = {}
        for i in range(n):
            p = ent + i * esz
            tag, typ = struct.unpack_from("<HH", head, p)
            if typ not in self.SIZES:
                continue
            cnt = struct.unpack_from(cfmt, head, p + 4)[0]
            vsize = self.SIZES[typ] * cnt
            vpos = p + 4 + inline
            if vsize <= inline:
                raw = head[vpos:vpos + vsize]
            else:
                off = struct.unpack_from(cfmt, head, vpos)[0]
                raw = head[off:off + vsize] if off + vsize <= len(head) else get_range(url, off, vsize)
            self.tags[tag] = raw if typ == 2 else struct.unpack("<" + self.TYPES[typ] * cnt, raw)
        t = self.tags
        self.w, self.h = t[256][0], t[257][0]
        self.tw, self.th = t[322][0], t[323][0]
        self.offsets, self.counts = t[324], t[325]
        self.comp = t[259][0]
        self.pred = t.get(317, (1,))[0]
        self.sx, self.sy = t[33550][0], t[33550][1]
        self.x0, self.y0 = t[33922][3], t[33922][4]      # 왼쪽 위 모서리 경도·위도
        assert self.comp in (8, 32946), f"압축 방식 {self.comp} 미지원"

    def tile(self, ti: int, tj: int) -> np.ndarray:
        k = tj * (-(-self.w // self.tw)) + ti
        buf = zlib.decompress(get_range(self.url, self.offsets[k], self.counts[k]))
        a = np.frombuffer(buf, np.uint8).reshape(self.th, self.tw).copy()
        if self.pred == 2:                                  # 가로 차분 예측자 되돌리기
            a = np.cumsum(a, axis=1, dtype=np.uint64).astype(np.uint8)
        return a

    def sample(self, lats: np.ndarray, lons: np.ndarray) -> np.ndarray:
        """격자점(위도·경도 1차원 배열의 곱)마다 가장 가까운 화소 값. 이 파일 범위 밖은 0."""
        LA, LO = np.meshgrid(lats, lons, indexing="ij")
        col = np.floor((LO - self.x0) / self.sx).astype(int)
        row = np.floor((self.y0 - LA) / self.sy).astype(int)
        out = np.zeros(LA.shape, np.uint8)
        inside = (col >= 0) & (col < self.w) & (row >= 0) & (row < self.h)
        cache = {}
        for r, c in zip(*np.nonzero(inside)):
            key = (col[r, c] // self.tw, row[r, c] // self.th)
            if key not in cache:
                cache[key] = self.tile(*key)
            out[r, c] = cache[key][row[r, c] % self.th, col[r, c] % self.tw]
        print(f"  {self.url.rsplit('/', 1)[-1]}: 타일 {len(cache)}개, 격자칸 {int(inside.sum())}개")
        return out


def tile_name(lat: float, lon: float) -> str:
    la, lo = int(np.floor(lat / 3) * 3), int(np.floor(lon / 3) * 3)
    return f"{'N' if la >= 0 else 'S'}{abs(la):02d}{'E' if lo >= 0 else 'W'}{abs(lo):03d}"


def main():
    lats, lons, _ = field.load_grid()
    lats, lons = np.asarray(lats), np.asarray(lons)
    names = sorted({tile_name(a, b) for a in (lats.min(), lats.max()) for b in (lons.min(), lons.max())})
    cls = np.zeros((len(lats), len(lons)), np.uint8)
    for nm in names:
        part = COG(URL.format(tile=nm)).sample(lats, lons)
        cls = np.where(part > 0, part, cls)
    assert (cls > 0).all(), "격자 일부가 비었다"
    np.savez_compressed(OUT, classes=cls, lats=lats, lons=lons)
    vals, cnt = np.unique(cls, return_counts=True)
    print("저장:", OUT.relative_to(ROOT), dict(zip(vals.tolist(), cnt.tolist())))


if __name__ == "__main__":
    main()
