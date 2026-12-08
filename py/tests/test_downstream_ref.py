import numpy as np

from golden.downstream_ref import bg_iir_rtl, ccl_rtl, matched5_rtl


def test_ccl_rtl_caps_records_at_top_four():
    score = np.zeros((32, 64), dtype=np.int64)
    peaks = [600, 580, 560, 540, 520, 500]
    for i, peak in enumerate(peaks):
        score[2 + 4 * (i // 3), 4 + 8 * (i % 3)] = peak

    count, packed, overflow = ccl_rtl(score, thresh=100)

    assert count == len(peaks)
    assert overflow == 0
    assert len(packed) == 4
    assert [rec & ((1 << 27) - 1) for rec in packed] == peaks[:4]


def test_ccl_rtl_top8_is_prefix_of_top4():
    score = np.zeros((48, 64), dtype=np.int64)
    peaks = [800, 760, 720, 680, 640, 600, 560, 520]
    for i, peak in enumerate(peaks):
        score[4 + 8 * (i // 4), 4 + 12 * (i % 4)] = peak

    count8, packed8, ov8 = ccl_rtl(score, thresh=100, n_roi=8)
    count4, packed4, _ = ccl_rtl(score, thresh=100, n_roi=4)

    assert count8 == count4 == len(peaks)
    assert ov8 == 0
    assert len(packed8) == 8 and len(packed4) == 4
    assert [rec & ((1 << 27) - 1) for rec in packed8] == peaks
    # The top-4 output is exactly the leading prefix of the top-8 output.
    assert packed8[:4] == packed4


def test_bg_iir_first_score_frame_is_nine_but_t8_updates():
    rng = np.random.default_rng(7)
    frames = rng.integers(0, 1000, size=(12, 8, 8), dtype=np.int64)
    scores = bg_iir_rtl(frames)

    # No output before frame 9 (the RTL suppresses out_valid there too).
    assert np.all(scores[:9] == 0)
    # The t=8 IIR update still happens, so the frame-9 score uses bg_8.
    bg7 = frames[7].copy()
    diff8 = frames[8] - bg7
    bg8 = frames[8] - ((diff8 * 13) >> 8)
    np.clip(bg8, 0, 65535, out=bg8)
    assert np.array_equal(scores[9], frames[9] - bg8)
    # And the score stream differs from starting at frame 8.
    early = bg_iir_rtl(frames, first_score_frame=8)
    assert np.any(early[8] != 0)
    assert np.array_equal(early[9:], scores[9:])


def test_matched5_rtl_retains_two_pixel_dead_border():
    rng = np.random.default_rng(11)
    s = rng.integers(-500, 500, size=(32, 40), dtype=np.int64)
    m = matched5_rtl(s)
    # S4-MF-BORDER: the 2-px dead border (centres 0..1 and W-2..W-1) stays.
    assert np.all(m[:4, :] == 0)
    assert np.all(m[:, :4] == 0)
    assert np.any(m[4:, 4:] != 0)
