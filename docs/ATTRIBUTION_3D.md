# 3D 모형 출처

## 장기 모형 (⑨ 건강 영향 화면)

HuBMAP CCF 3D Reference Object Library v1.2 — **CC BY 4.0**

> Browne, K., Schlehlein, H., Herr II, B. W., Quardokus, E., Bueckle, A., Börner, K. (2022).
> HuBMAP CCF 3D Reference Object Library, v1.2.
> https://hubmapconsortium.github.io/ccf/pages/ccf-3d-reference-library.html

라이선스 원문: "All CCF 3D reference objects are released under Attribution 4.0 International (CC BY 4.0)."
(https://creativecommons.org/licenses/by/4.0/)

대부분 Visible Human 데이터(미국 국립의학도서관)로 만든 모형이며, 제작은 Kristen Browne
(3D Printing and Biovisualization program, OCICB, NIAID)이 했다.

**뇌만 출처가 다르다.** Allen Human Reference Atlas–3D (2020), Allen Institute for Brain Science.
HuBMAP이 같은 CC BY 4.0으로 재배포하지만, 상업적으로 쓸 때는 Allen 쪽 조건을 따로 확인해야 한다.

| 장기 | 파일 | 원본 |
| --- | --- | --- |
| 뇌 | brain.glb | Allen_M_Brain.glb |
| 폐 | lung.glb | VH_M_Lung.glb |
| 피부 | skin.glb | VH_M_Skin.glb |
| 심장 | heart.glb | VH_F_Heart.glb |
| 신장 | kidney.glb | VH_F_Kidney_L.glb |
| 간 | liver.glb | VH_M_Liver.glb |
| 대장 | colon.glb | SBU_F_Intestine_Large.glb |
| 방광 | bladder.glb | VH_M_Urinary_Bladder.glb |

모형의 모양은 고치지 않았다. 화면에서 크기·위치·색만 바꿔 표시한다(장기별 IARC 분류를 색으로 구분).
파일은 `data/v2/organs3d/`에 두고, 화면에는 `static/organs/`에서 불러온다(용량이 커서 커밋하지 않음).

## 지형·영상 (⑦ 3D 타임랩스, 지도)

- 항공·위성영상: Esri, Maxar, Earthstar Geographics, and the GIS User Community
- 위성영상(대체): EOxCloudless (Sentinel-2, CC BY-NC-SA 4.0 — 비상업 이용)
- 지형: Terrain Tiles (Mapzen·AWS), SRTM·GMTED2010 courtesy of USGS

## 내려받아 두는 법 (원본을 다시 받고 싶을 때)

`static/organs/*.glb`는 이제 저장소에 들어 있어서 clone만 하면 바로 돌아간다.
아래는 원본을 다시 받아 `data/v2/organs3d/`에 두고 싶을 때의 절차다.

모형 파일은 용량(28.7 MB) 때문에 커밋하지 않는다. ⑨ 화면의 3D 인체가 비어 보이면 아직 없는 것이다.

1. 위 라이브러리 페이지에서 표의 **원본** 8개를 내려받는다.
2. `data/v2/organs3d/`에 표의 **파일** 이름으로 바꿔 넣는다 (예: `VH_M_Lung.glb` → `lung.glb`).
3. `python scripts/stage_organs.py` 를 돌리면 `static/organs/`로 복사된다 (Streamlit 정적 서빙 경로).

두 폴더 모두 `.gitignore`에 있다. 모양은 고치지 말고 그대로 쓴다 (CC BY 4.0, 출처 표시 유지).
