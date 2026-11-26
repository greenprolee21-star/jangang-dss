"""2012 정화계획 고시 보도자료의 비소 오염분포도를 분석 격자(10 m)의 범주로 옮긴다 → data/v2/plan2012_as_class.npz

원본: 환경부 보도자료 「구.장항제련소 주변 오염토양에 새 생명을..정화계획 고시」(2012-03-07) 붙임 지도
「舊)장항제련소 주변지역 오염분포 현황(As 등)」, 이미지 4847×3394 px (KDI 경제교육·정보센터 첨부 HWP에서 추출).
원본 이미지는 저장소에 넣지 않는다(이용 조건 [미확인]). 이 스크립트에 경로를 주어 다시 만든다.

위치 맞추기: 지도에 그려진 굴뚝 중심 동심원(100 m 간격 5개, 0.5 km 간격 6개)으로 중심과 축척을 정한다.
  - 중심 = 굴뚝 표시(자홍색 점) 픽셀 평균 → OSM 굴뚝 좌표
  - 축척 = 원 반지름 / 실제 반지름. 0.5·1.0·1.5·2.0·2.5·3.0 km 원이 598·1192·1792·2390·2988·3585 px → 1.195 px/m
  - 회전 0 (지도 북쪽 = 진북으로 봄. 장항의 TM 자오선 수렴각은 약 0.2°). OSM 해안선·도로를 겹쳐 눈으로 확인
색: 빨강 = 대책기준 초과, 노랑 = 우려기준 초과, 나머지 = 0 (기준 미만이거나 조사하지 않은 곳, 구분 불가)
격자 칸(10 m ≈ 12 px)마다 ±5 px 창에서 빨강 또는 노랑이 40% 이상이면 그 범주로 둔다.

주의: 2008~09 정밀조사는 1N HCl 용출법(당시 비소 우려 6, 대책 15 mg/kg)이라 왕수법 값과 바로 비교할 수 없다.
이 범주는 '어디가 더 진한가'의 순서 검증에만 쓴다 (lib/plan2012.py).

실행: python scripts/digitize_plan2012.py <BIN0003.jpg 경로>
"""
import math
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import field, plume  # noqa: E402

Image.MAX_IMAGE_PIXELS = None
RING_KM = (0.5, 1.0, 1.5, 2.0, 2.5, 3.0)
RING_PX = (598, 1192, 1792, 2390, 2988, 3585)     # 원 픽셀 반지름 (원 위 파란 픽셀의 거리 분포 봉우리)
FRAME = (565, 5, 4285, 3389)                       # 지도 틀 안쪽 (x0, y0, x1, y1)
HALF = 5


def main(path: str):
    im = np.asarray(Image.open(path).convert("RGB")).astype(int)
    R, G, B = im[..., 0], im[..., 1], im[..., 2]
    mag = (R > 180) & (B > 180) & (G < 80)
    ys, xs = np.nonzero(mag)
    near = (abs(xs - 1297) < 120) & (abs(ys - 2963) < 120)     # 굴뚝 표시 점 (원 이름 글자 제외)
    cx, cy = xs[near].mean(), ys[near].mean()
    k = float(np.polyfit(np.array(RING_KM) * 1000, RING_PX, 1)[0])
    cls = np.zeros(R.shape, np.int8)
    cls[(R > 200) & (G > 200) & (B < 110)] = 1
    cls[(R > 190) & (G < 90) & (B < 90)] = 2
    lats, lons, _ = field.load_grid()
    lat0, lon0 = plume.stack_janghang()
    kx = plume.M_PER_DEG * math.cos(math.radians(lat0))
    LON, LAT = np.meshgrid(lons, lats)
    X = cx + (LON - lon0) * kx * k
    Y = cy - (LAT - lat0) * plume.M_PER_DEG * k
    g = np.full(LAT.shape, -1, np.int8)
    inside = (X > FRAME[0]) & (X < FRAME[2]) & (Y > FRAME[1]) & (Y < FRAME[3])
    for i, j in zip(*np.nonzero(inside)):
        x, y = int(round(X[i, j])), int(round(Y[i, j]))
        w = cls[y - HALF:y + HALF + 1, x - HALF:x + HALF + 1].ravel()
        n = np.bincount(w, minlength=3)
        g[i, j] = 2 if n[2] >= 0.4 * w.size else (1 if n[1] >= 0.4 * w.size else 0)
    meta = (f"center_px=({cx:.1f},{cy:.1f}) px_per_m={k:.4f} rotation=0 source=환경부 보도자료 2012-03-07 붙임 오염분포도; "
            "classes: -1 지도 밖, 0 색 없음(기준 미만 또는 미조사), 1 우려기준 초과, 2 대책기준 초과 (1N HCl, 2008~09 정밀조사)")
    out = plume.V2 / "plan2012_as_class.npz"
    np.savez_compressed(out, cls=g, lats=lats, lons=lons, meta=np.array(meta))
    print("saved", out, "| 빨강", int((g == 2).sum()), "노랑", int((g == 1).sum()), "칸 |", meta)


if __name__ == "__main__":
    main(sys.argv[1])
