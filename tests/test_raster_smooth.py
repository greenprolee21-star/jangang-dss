"""구역 색칠 경계 다듬기(lib/raster.smooth_classes) 테스트. 화면 표시용이라 원래 칸의 구역을 바꾸면 안 된다."""
import numpy as np

from lib import raster


def _grid():
    rng = np.random.default_rng(0)
    g = rng.integers(0, 4, size=(30, 40))
    g[10, 10] = 7                                    # 외딴 칸 하나
    return g


def test_cell_centres_keep_their_zone():
    g, up = _grid(), 4
    s = raster.smooth_classes(g, up)
    assert s.shape == (g.shape[0] * up, g.shape[1] * up)
    c = up // 2                                       # 각 칸 가운데 픽셀
    assert (s[c::up, c::up] == g).all()
    assert (s == 7).any()                             # 외딴 칸도 남는다


def test_area_share_is_kept_roughly():
    g = np.zeros((40, 40), int)
    g[8:30, 5:25] = 1
    g[15:22, 25:33] = 2
    s = raster.smooth_classes(g, 4)
    for k in (1, 2):
        assert abs((s == k).mean() - (g == k).mean()) < 0.01


def test_class_image_is_upsampled_png():
    import base64, io
    from PIL import Image
    url = raster.class_image_url(_grid(), {1: (255, 0, 0)}, up=4)
    img = Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1])))
    assert img.size == (40 * 4, 30 * 4)
