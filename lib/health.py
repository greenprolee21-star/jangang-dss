"""단계별 토양 비소 노출량 계산과 장기별 연구 정리 (노출 수준 비교. 건강 상태 판정이 아니다).

계산하는 것
- 단계별(정화 전 / 공사 중 / 복원 후) 주민의 토양 비소 노출량 (mg/kg-day)
  섭취 경로: 토양 섭취량 × 농도 × 생물학적접근성 ÷ 체중 (환경부 토양 위해성평가 지침 별지 제3호서식 식)
  흡입 경로: 농도 ÷ 입자 배출계수 × 호흡량. 공사 중에는 배출계수를 EPA 공사 시나리오 값으로 바꾼다
- 기준 대비 비율: 비발암 지수(노출량 ÷ 참고치)와 발암 위해도(노출량 × 발암계수). 한국 지침값과 EPA 2025 값 둘 다
- 소변 비소 환산: 섭취량 × 배설 비율 ÷ 하루 소변량. 장항 주민 실측값과 비교하기 위한 거친 환산이다

계산하지 않는 것 (근거가 없어서)
- 장기별 건강 점수. 사람 간·신장 오가노이드 비소 연구가 없고, 실험 농도를 사람 몸의 변화로 바꾸는 검증된 모형도 없다
- 특정 개인·집단의 질병 발생 예측

중요한 사실 (화면에 함께 보여준다)
- 장항 주변 주민 소변 비소는 대조지역과 거의 같았다 (노출군 9.13 vs 대조군 8.36 µg/g cr, Kim 외 2016). 토양 비소가 주민 몸에서 뚜렷이 보이지 않는다
- 소변 비소는 단위를 섞으면 안 된다. µg/L와 µg/g 크레아티닌은 서로 비교할 수 없다
- 오가노이드 실험 농도(0.05~37 µM ≈ 4~2,800 µg/L)는 사람에게서 측정된 혈중 농도보다 훨씬 높다
"""
from pathlib import Path

import pandas as pd

DATA = Path(__file__).resolve().parent.parent / "data" / "v2"
PHASES = ("정화 전", "공사 중", "복원 후")
AS_MOLAR = 74.922          # 비소 원자량 (g/mol) — µM ↔ µg/L 환산용 정의값
INH_RATE = 20.0            # 성인 하루 호흡량 (m³/day). 근거 없는 가정 (지침은 실외 체류시간을 쓴다)


def load() -> dict:
    p = pd.read_csv(DATA / "health_params.csv").set_index("param_id")["value"]
    return {k: float(v) for k, v in p.items()}


def organs() -> pd.DataFrame:
    return pd.read_csv(DATA / "organ_evidence.csv")


def um_to_ugl(um: float) -> float:
    """µM → µg/L (1 µM = 74.922 µg/L)."""
    return um * AS_MOLAR


def intake(conc_mgkg: float, p: dict, child: bool = False, phase: str = "정화 전") -> dict:
    """토양 비소 농도(mg/kg) → 하루 노출량 (mg/kg-day). 생물학적접근성은 장항 측정 범위의 중간값을 쓴다."""
    crs = p["CRS_CHILD"] if child else p["CRS_ADULT"]
    bw = p["BW_CHILD"] if child else p["BW_ADULT"]
    ivba = (p["IVBA_LOW"] + p["IVBA_HIGH"]) / 2 / 100      # 구역 대표값(상위 90%) 범위의 중간
    ef = p["EF_RESID"] / 365
    ing = conc_mgkg * crs * 1e-6 * ivba / bw * ef
    pef = p["PEF_CONST"] if phase == "공사 중" else p["PEF_BASE"]
    inh = conc_mgkg * 1e-6 / pef * 1e3 * INH_RATE / bw * ef      # mg/kg ÷ (m³/kg) → mg/m³, × m³/day ÷ kg
    return {"ingestion": ing, "inhalation": inh, "total": ing + inh}


def phase_conc(conc_before: float, conc_after: float) -> dict:
    """단계별 대표 토양 농도. 공사 중에는 아직 파지 않은 흙이 남아 있어 전후의 중간으로 둔다 (가정)."""
    return {"정화 전": conc_before, "공사 중": (conc_before + conc_after) / 2, "복원 후": conc_after}


def assess(conc_mgkg: float, p: dict, basis: str = "KR", child: bool = False, phase: str = "정화 전") -> dict:
    """basis = KR(한국 지침) 또는 EPA(미국 IRIS 2025). 반환: 노출량, 비발암 지수, 발암 위해도."""
    rfd = p["RFD_KR"] if basis == "KR" else p["RFD_EPA"]
    sf = p["SF_KR"] if basis == "KR" else p["SF_EPA"]
    i = intake(conc_mgkg, p, child, phase)
    lifetime = i["total"] * p["ED_CANCER"] * 365 / p["AT_CANCER"]
    return {**i, "hq": i["total"] / rfd, "risk": lifetime * sf, "rfd": rfd, "sf": sf}


def table(conc_before: float, conc_after: float, p: dict, basis: str = "KR", child: bool = False) -> pd.DataFrame:
    rows = []
    for ph, c in phase_conc(conc_before, conc_after).items():
        a = assess(c, p, basis, child, ph)
        rows.append({"단계": ph, "토양 비소 (mg/kg)": c, "하루 노출량 (mg/kg-day)": a["total"],
                     "비발암 지수 (HQ)": a["hq"], "발암 위해도": a["risk"],
                     "소변 비소 환산 (µg/L)": urine(a["ingestion"], p, child)})
    return pd.DataFrame(rows)


def urine(ing_mgkg_day: float, p: dict, child: bool = False) -> float:
    """섭취량 → 소변 농도 (µg/L). 거친 환산이며, 실제 소변 비소는 음식(해조류·어패류)에서 오는 양이 훨씬 많다."""
    bw = p["BW_CHILD"] if child else p["BW_ADULT"]
    ug_day = ing_mgkg_day * bw * 1000
    return ug_day * (p["URINE_EXCR"] / 100) / p["URINE_VOL"]


def scale_note(p: dict) -> str:
    return (f"장항 주변 주민 실측 소변 비소는 9.13, 대조지역은 {p['URINE_CTRL']:g} µg/g cr로 거의 같았어요 "
            "(2009년 주민건강영향조사). 토양 비소가 주민 몸에서 뚜렷이 보이지 않는다는 뜻이에요.")
