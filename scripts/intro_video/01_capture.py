"""영상 소재 캡처 (v5, 화면 8개). 정지 화면은 2배 해상도로, 3D는 실제 움직임을 프레임으로."""
import sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
(OUT / "seq_tl").mkdir(exist_ok=True); (OUT / "seq_body").mkdir(exist_ok=True)
BASE = "http://localhost:8502"

# v5 화면: 0 정화 대상·최적 공정 / 1 상세 시뮬레이션 / 2 공법별 기준 달성 / 3 조합 비교
#          4 원가·공기·입찰가 / 5 공정 중 주의사항 / 6 정화 결과 / 7 근거·가정
STILLS = [("00_opt", "?page=0", 26), ("02_eff", "?page=2", 18), ("03_combo", "?page=3", 20),
          ("04_cost", "?page=4", 18), ("05_caution", "?page=5", 20), ("06_rec", "?page=6", 20),
          ("07_src", "?page=7", 18)]


def settle(pg, sec):
    try:
        pg.wait_for_selector('[data-testid="stMain"]', timeout=60_000)
    except Exception:
        pass
    pg.wait_for_timeout(sec * 1000)


def click_tab(pg, text):
    """Streamlit 탭을 글자로 찾아 누른다."""
    try:
        tab = pg.locator(f'button[role="tab"]:has-text("{text}")').first
        tab.click(timeout=10_000)
        pg.wait_for_timeout(1200)
        return True
    except Exception as e:
        print("tab miss", text, e, flush=True)
        return False


with sync_playwright() as p:
    b = p.chromium.launch(channel="chrome", args=["--hide-scrollbars"])
    pg = b.new_page(viewport={"width": 1366, "height": 768}, device_scale_factor=2)

    for name, q, wait in STILLS:
        pg.goto(BASE + q, wait_until="load", timeout=120_000)
        settle(pg, wait)
        pg.screenshot(path=str(OUT / f"{name}.png"))
        print(name, flush=True)

    # ⑦ 정화 결과 → 건강 영향 탭: 3D 인체가 도는 동안 연속 캡처
    pg.goto(BASE + "?page=6", wait_until="load", timeout=120_000)
    settle(pg, 22)
    click_tab(pg, "건강 영향")
    pg.wait_for_timeout(9000)
    pg.screenshot(path=str(OUT / "06_health.png"))
    t0 = time.time()
    for i in range(70):
        pg.screenshot(path=str(OUT / "seq_body" / f"f{i:03d}.png"), scale="css")
    print("body seq", len(list((OUT / "seq_body").glob("*.png"))), f"{time.time()-t0:.1f}s", flush=True)

    # ② 상세 시뮬레이션: 3D 타임랩스를 재생시키고 연속 캡처
    pg.goto(BASE + "?page=1", wait_until="load", timeout=120_000)
    settle(pg, 34)
    pg.screenshot(path=str(OUT / "01_sim.png"))
    for fr in pg.frames:
        try:
            if fr.locator("#play").count():
                fr.locator("#play").click()
                break
        except Exception:
            pass
    t0 = time.time()
    for i in range(70):
        pg.screenshot(path=str(OUT / "seq_tl" / f"f{i:03d}.png"), scale="css")
    print("tl seq", len(list((OUT / "seq_tl").glob("*.png"))), f"{time.time()-t0:.1f}s", flush=True)
    b.close()
