"""토양환경보전법에 따른 정화 경로의 조건과 의무 (2026-12-07).

정화 경로 (사용자가 사이드바에서 고른다):
- 우려기준 정화 (원칙): 오염토양은 우려기준(비소 1지역 25 mg/kg, 총농도)까지 그 부지에서 정화한다
  (법 제15조의3①③, 시행령 제10조①). 총농도를 낮추지 않는 안정화는 기준 달성으로 보지 않는다.
- 위해성평가 기반 정화목표 (법 제15조의5, RISK_BASED_OK): 위해성평가 결과를 정화 범위·시기·수준에 반영한다.
  * 정화목표치는 대책기준(비소 1지역 75 mg/kg, 시행규칙 별표 7)을 넘을 수 없다 (위해성평가 지침 제3장 5)
    → 안정화는 구역의 모든 칸이 대책기준 이하일 때만 '기준 달성'으로 본다 (b_allowed).
  * 착공 전 절차: 계획서 검토 → 위해성평가 → 공고·공람 20일 이상 → 장관 검증(검증위원회) → 수정 (시행규칙 제19조의3·4).
    기한이 정해진 것은 공람 20일뿐이라 그 최소값만 공기에 넣는다. 나머지 기간은 [미확인].
  * 사후관리: 위해도 초과지역 관리대장, 장관이 위해성이 없다고 인정할 때까지 관리 (지침 제5장 5 나).
    정화 시기를 늦추면 매년 모니터링·재검증 (시행규칙 제19조의5). 비용은 근거가 없어 미산정.
- 반출정화 (법 제15조의3③ 단서, OFFSITE_OK): 시행규칙 제19조 사유가 인정될 때만. 반출정화계획서 적정통보 10일 이내
  (시행규칙 제19조의2②), 인수인계서 입력(법 제15조의3⑥), 반입시설 용량 초과 보관 금지(⑦2).
모든 경로: 정화과정·완료 검증 (법 제15조의6), 오염토양정화계획 착공 7일 전 제출 (시행규칙 제19조의6),
다른 흙을 섞어 농도를 낮추는 행위 금지 (법 제15조의3⑦1).
계수: data/v2/general_params.csv (AS_COUNTER_STD, RISK_NOTICE_DAYS, OFFSITE_REVIEW_DAYS, RISK_BASED_OK, OFFSITE_OK).
"""
import numpy as np

DAYS_PER_MONTH = 365.25 / 12


def b_allowed(zone_conc, opts: dict) -> bool:
    """안정화(총농도 불변)가 그 구역에서 '기준 달성'인가: 위해성 기반 경로이고, 구역의 모든 칸이 대책기준 이하."""
    if not bool(opts.get("RISK_BASED_OK", 0)):
        return False
    return float(np.max(zone_conc)) <= float(opts.get("AS_COUNTER_STD", np.inf))


def admin_days(methods, opts: dict) -> float:
    """착공 전 법정 절차 기간(달력일)의 근거 있는 최소값. 두 절차는 따로 진행할 수 있어 긴 쪽만 더한다(가정)."""
    m = set(methods)
    d = []
    if "B" in m and opts.get("RISK_BASED_OK"):
        d.append(float(opts.get("RISK_NOTICE_DAYS", 0)))
    if "F" in m and opts.get("OFFSITE_OK"):
        d.append(float(opts.get("OFFSITE_REVIEW_DAYS", 0)))
    return max(d) if d else 0.0


def admin_months(methods, opts: dict) -> float:
    return admin_days(methods, opts) / DAYS_PER_MONTH


def obligations(methods, opts: dict) -> list[dict]:
    """고른 공정(공법 집합)에 따르는 법정 절차·의무. kind: 'time'(공기에 반영) | 'cond'(계산 조건) | 'unpriced'(미산정)."""
    m = set(methods)
    out = [{"title": "정화과정·완료 검증", "law": "법 제15조의6",
            "what": "토양오염조사기관이 정화 단계별로 검증한다. 세척토는 검증 결과가 나온 뒤 되메운다",
            "kind": "time", "note": "검증 대기 기간 반영 · 검증수수료는 미산정"}]
    if m & {"D", "F", "B"}:
        out.append({"title": "오염토양정화계획 제출", "law": "시행규칙 제19조의6",
                    "what": "정화공사 착공 7일 전까지 관할 시·군·구에 제출", "kind": "time", "note": "착수·준비 기간 안"})
    if "B" in m:
        out += [
            {"title": "위해성평가·검증", "law": "법 제15조의5 · 시행규칙 제19조의3·4",
             "what": "위해성평가기관이 평가 → 20일 이상 공고·공람(주민 의견) → 장관 검증(검증위원회) → 수정",
             "kind": "time", "note": f"공람 {opts.get('RISK_NOTICE_DAYS', 20):g}일만 착공 전에 더함 · 나머지 기간 [미확인]"},
            {"title": "정화목표 상한 = 대책기준", "law": "위해성평가 지침 제3장 5 · 시행규칙 별표 7",
             "what": f"대책기준(비소 {opts.get('AS_COUNTER_STD', 75):g} mg/kg)을 넘는 흙은 승인을 받아도 총농도를 낮춰야 함",
             "kind": "cond", "note": "넘는 칸이 있는 구역은 안정화로 기준 달성 불가"},
            {"title": "사후관리", "law": "위해성평가 지침 제5장 5",
             "what": "위해도 초과지역 관리대장 작성, 장관이 위해성이 없다고 인정할 때까지 관리. 정화를 미루면 매년 모니터링·재검증",
             "kind": "unpriced", "note": "기간·비용 근거 없음 (미산정)"},
            {"title": "토지이용 고정", "law": "위해성평가 지침 제3장 2 · 제5장 5",
             "what": "평가에 쓴 토지이용·노출경로가 바뀌면(예: 숲 → 주거) 다시 평가해야 함",
             "kind": "cond", "note": "부지 활용 계획을 정해 둬야 함"},
        ]
    if "F" in m:
        out += [
            {"title": "반출정화 사유·계획 적정통보", "law": "법 제15조의3③④ · 시행규칙 제19조·제19조의2",
             "what": "반출 사유(제19조) 증명, 반출정화계획서 제출 후 적정통보(10일 이내)",
             "kind": "time", "note": f"{opts.get('OFFSITE_REVIEW_DAYS', 10):g}일 착공 전에 더함"},
            {"title": "인수인계서·반입시설 용량", "law": "법 제15조의3⑥⑦",
             "what": "반출·운반·정화 때마다 인수인계서 입력, 반입시설 등록 용량을 넘겨 보관 금지",
             "kind": "cond", "note": "반입시설 용량 [미확인] (하루 반출 상한은 민감도로만)"},
        ]
    return out
