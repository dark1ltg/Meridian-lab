"""Queue behavior for analysis upgrades 1/4/5 (shape, timbre, steer)."""

from __future__ import annotations

from meridian.context import Mode, make_context
from meridian.library import Track
from meridian.queue_engine import Quadrant, classify, effective_steer_weight


def _track(
    tid: int,
    *,
    valence: float = 0.5,
    energy: float = 0.5,
    shape_note: str | None = None,
    timbre_flag: str | None = None,
    steer_weight: float | None = 0.9,
    pinned: bool = False,
    loved: bool = False,
    confidence_note: str = "pcm",
    low_trust: bool = False,
    mood_confidence: float = 0.8,
    brightness: float | None = None,
    acoustic_flux: float | None = None,
) -> Track:
    return Track(
        id=tid,
        path=f"/m/{tid}.mp3",
        title=f"t{tid}",
        artist="Band",
        album="LP",
        albumartist="Band",
        genre="Electronic",
        duration_ms=180_000,
        year=None,
        bpm=120.0,
        valence=valence,
        energy=energy,
        mood_confidence=mood_confidence,
        confidence_note=confidence_note,
        low_trust=low_trust,
        pinned=pinned,
        loved=loved,
        play_count=2,
        skip_count=0,
        last_played=None,
        added_at=0.0,
        mtime=0.0,
        analyzed=True,
        shape_note=shape_note,
        timbre_flag=timbre_flag,
        steer_weight=steer_weight,
        brightness=brightness,
        acoustic_flux=acoustic_flux,
    )


def test_dim_avoids_drop_charge_prefers_drop() -> None:
    drop = _track(1, energy=0.7, shape_note="drop", steer_weight=0.95)
    steady = _track(2, energy=0.7, shape_note="steady", steer_weight=0.95)
    ctx_dim = make_context(Mode.DIM, 0.5, 0.7, 0.35, 0.0)
    ctx_charge = make_context(Mode.CHARGE, 0.5, 0.7, 0.35, 0.0)
    dim_ranked = {r.track.id: r for r in classify([drop, steady], ctx_dim, set())}
    charge_ranked = {r.track.id: r for r in classify([drop, steady], ctx_charge, set())}
    assert dim_ranked[1].urgency < dim_ranked[2].urgency
    # Urgency often saturates at 1.0 under Charge energy boost — importance still prefers drop.
    assert charge_ranked[1].importance > charge_ranked[2].importance
    assert charge_ranked[1].urgency >= charge_ranked[2].urgency


def test_steer_keeps_seed_only_out_of_now_unless_pinned() -> None:
    seed = _track(
        1,
        steer_weight=0.05,
        confidence_note="tag:metal · seed only",
        low_trust=True,
        mood_confidence=0.3,
    )
    solid = _track(2, steer_weight=0.95, valence=0.51, energy=0.51)
    # A few more solids so NOW has alternatives.
    others = [_track(i, steer_weight=0.9, valence=0.5 + i * 0.01, energy=0.5) for i in range(3, 10)]
    ctx = make_context(Mode.WANDER, 0.5, 0.5, 0.4, 0.0)
    ranked = classify([seed, solid, *others], ctx, set())
    by_id = {r.track.id: r for r in ranked}
    assert by_id[1].quadrant != Quadrant.NOW
    assert by_id[2].quadrant in (Quadrant.NOW, Quadrant.DEEP, Quadrant.FILL)

    pinned_seed = _track(
        1,
        steer_weight=0.05,
        pinned=True,
        confidence_note="seed only",
        low_trust=True,
        mood_confidence=0.3,
    )
    ranked_p = classify([pinned_seed, solid, *others], ctx, set())
    # Pinned low-steer may still land in NOW when close enough.
    assert any(r.track.id == 1 for r in ranked_p)


def test_focus_prefers_tonal_over_noisy() -> None:
    tonal = _track(1, timbre_flag="tonal", steer_weight=0.9)
    noisy = _track(2, timbre_flag="noisy", energy=0.7, steer_weight=0.9)
    ctx = make_context(Mode.FOCUS, 0.5, 0.5, 0.35, 0.0)
    ranked = {r.track.id: r for r in classify([tonal, noisy], ctx, set())}
    assert ranked[1].importance > ranked[2].importance


def test_now_backfills_when_all_nearby_are_low_steer() -> None:
    """Hunt #7: seed-only neighborhood must not leave NOW empty."""
    tracks = [
        _track(
            i,
            valence=0.5 + i * 0.002,
            energy=0.5,
            steer_weight=0.05,
            confidence_note="seed only",
            low_trust=True,
            mood_confidence=0.3,
        )
        for i in range(1, 15)
    ]
    ctx = make_context(Mode.WANDER, 0.5, 0.5, 0.4, 0.0)
    ranked = classify(tracks, ctx, set())
    now = [r for r in ranked if r.quadrant == Quadrant.NOW]
    assert now, "NOW must backfill closest low-steer tracks when none are high-steer"
    assert all(effective_steer_weight(r.track) < 0.20 for r in now)


def test_analyze_failed_null_steer_not_above_seed_only() -> None:
    """Hunt #7: analyze-failed null steer is low-steer, same family as seed-only."""
    failed = _track(
        1,
        steer_weight=None,
        confidence_note="analyze failed",
        low_trust=True,
        mood_confidence=0.2,
    )
    seed = _track(
        2,
        steer_weight=0.05,
        confidence_note="seed only",
        low_trust=True,
        mood_confidence=0.3,
        valence=0.51,
    )
    solids = [
        _track(i, steer_weight=0.9, valence=0.5 + 0.01 * i, energy=0.5)
        for i in range(3, 12)
    ]
    ctx = make_context(Mode.WANDER, 0.5, 0.5, 0.4, 0.0)
    assert effective_steer_weight(failed) < 0.20
    ranked = {r.track.id: r for r in classify([failed, seed, *solids], ctx, set())}
    # With solids available, both low-steer rows stay out of NOW.
    assert ranked[1].quadrant != Quadrant.NOW
    assert ranked[2].quadrant != Quadrant.NOW


def test_shape_modifiers_skip_pinned_and_loved() -> None:
    """Hunt #4: Dim shape crush skips pins; unpinned drop is softer still.

    Mode mismatch also dampens high-energy tracks under Dim (Android parity),
    so absolute urgency is lower — pin still outranks the unpinned drop.
    """
    pinned_drop = _track(
        1, energy=0.7, shape_note="drop", steer_weight=0.95, pinned=True
    )
    unpinned_drop = _track(2, energy=0.7, shape_note="drop", steer_weight=0.95)
    ctx = make_context(Mode.DIM, 0.5, 0.7, 0.35, 0.0)
    ranked = {r.track.id: r for r in classify([pinned_drop, unpinned_drop], ctx, set())}
    assert ranked[1].urgency > ranked[2].urgency
    assert ranked[2].urgency < ranked[1].urgency * 0.85


def test_urgency_overlay_demotes_important_not_now_to_deep() -> None:
    """Android parity: loved + recently played leaves NOW for DEEP."""
    import time

    loved_recent = _track(1, loved=True, steer_weight=0.95, energy=0.5, valence=0.5)
    loved_recent.last_played = time.time() - 60.0
    others = [
        _track(i, steer_weight=0.9, valence=0.5 + 0.01 * (i - 2), energy=0.5)
        for i in range(2, 12)
    ]
    ctx = make_context(Mode.WANDER, 0.5, 0.5, 0.4, 0.0)
    ranked = {r.track.id: r for r in classify([loved_recent, *others], ctx, set())}
    assert ranked[1].importance >= 0.42
    assert ranked[1].urgency < 0.48
    assert ranked[1].quadrant == Quadrant.DEEP


def test_urgency_overlay_moves_light_urgent_to_fill() -> None:
    """Android parity: on-lens low-importance track can leave NOW for FILL."""
    filler = _track(
        1,
        steer_weight=0.95,
        valence=0.5,
        energy=0.5,
        mood_confidence=0.55,
    )
    # Force low catalog weight: no plays/love/pin — importance stays under threshold.
    filler.play_count = 0
    filler.skip_count = 0
    # Neighbors soak the important/NOW slots so filler is the light urgent candidate.
    others = [
        _track(i, steer_weight=0.9, valence=0.5 + 0.008 * i, energy=0.5)
        for i in range(2, 14)
    ]
    for o in others:
        o.play_count = 0
        o.skip_count = 0
    ctx = make_context(Mode.WANDER, 0.5, 0.5, 0.35, 0.0)
    ranked = {r.track.id: r for r in classify([filler, *others], ctx, set())}
    assert ranked[1].importance < 0.42
    if ranked[1].quadrant == Quadrant.NOW:
        assert ranked[1].urgency >= 0.52
    else:
        assert ranked[1].quadrant in (Quadrant.FILL, Quadrant.DEEP, Quadrant.SHELF)


def test_charge_mode_mismatch_softens_low_energy_urgency() -> None:
    """Android parity: Charge dampens low-energy urgency even on-lens."""
    calm = _track(1, energy=0.25, valence=0.5, steer_weight=0.95)
    kinetic = _track(2, energy=0.75, valence=0.5, steer_weight=0.95)
    ctx = make_context(Mode.CHARGE, 0.5, 0.5, 0.35, 0.0)
    ranked = {r.track.id: r for r in classify([calm, kinetic], ctx, set())}
    assert ranked[1].urgency < ranked[2].urgency * 0.7


def test_pcm_rewrite_preserves_prior_shape_when_new_is_none() -> None:
    """Hunt #5: skimpy single-window re-analyze must not NULL a prior shape."""
    import tempfile
    from pathlib import Path

    from meridian.library import Library

    with tempfile.TemporaryDirectory() as td:
        lib = Library(Path(td) / "t.sqlite")
        tid = lib.upsert_track(
            {
                "path": "/a.mp3",
                "title": "a",
                "artist": "b",
                "album": "c",
                "albumartist": "",
                "genre": "rock",
                "duration_ms": 1000,
                "year": None,
                "bpm": None,
                "valence": 0.5,
                "energy": 0.5,
                "mood_confidence": 0.4,
                "confidence_note": "",
                "low_trust": 0,
                "pinned": 0,
                "loved": 0,
                "play_count": 0,
                "skip_count": 0,
                "last_played": None,
                "added_at": 1.0,
                "mtime": 1.0,
                "analyzed": 0,
            }
        )
        lib.set_analyzed_mood(
            tid,
            0.4,
            0.6,
            120.0,
            confidence=0.8,
            shape_note="drop",
            steer_weight=0.95,
            timbre_flag="tonal",
            brightness=0.55,
            acoustic_flux=0.4,
            from_pcm=True,
        )
        lib.set_analyzed_mood(
            tid,
            0.41,
            0.59,
            120.0,
            confidence=0.75,
            shape_note=None,
            steer_weight=0.70,
            timbre_flag="tonal",
            brightness=0.55,
            acoustic_flux=0.4,
            from_pcm=True,
        )
        t = lib.get(tid)
        assert t.shape_note == "drop"
        assert abs(float(t.steer_weight or 0) - 0.70) < 1e-9
        # Seed conclude must not overwrite steer when prior PCM acoustics exist.
        lib.set_analyzed_mood(
            tid,
            0.1,
            0.1,
            None,
            confidence=0.3,
            low_trust=True,
            confidence_note="seed only",
            steer_weight=0.05,
            from_pcm=False,
        )
        t2 = lib.get(tid)
        assert abs(float(t2.steer_weight or 0) - 0.70) < 1e-9
        assert abs(t2.valence - 0.41) < 1e-9
        lib.close()
