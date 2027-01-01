"""Tests der Regel-Logik (ohne Home Assistant)."""

from datetime import timedelta

from custom_components.waermeregie import engine
from custom_components.waermeregie.engine import Observation, RoomObs, StoveObs

from .conftest import at, sample_config


def obs(now, wz=20.0, sz=18.5, **kw) -> Observation:
    rooms = {
        "wohnzimmer": RoomObs(temperature=wz, occupied=kw.pop("occupied", True)),
        "schlafzimmer": RoomObs(temperature=sz),
    }
    if "open_since" in kw:
        rooms["wohnzimmer"].open_since = kw.pop("open_since")
        rooms["wohnzimmer"].open_name = "Terrassentür"
        rooms["wohnzimmer"].open_entity = "binary_sensor.terrassentuer"
    if "empty_since" in kw:
        rooms["wohnzimmer"].occupied = False
        rooms["wohnzimmer"].empty_since = kw.pop("empty_since")
    stove = kw.pop("stove", StoveObs(available=True))
    return Observation(now=now, rooms=rooms, stove=stove, **kw)


def run(cfg, state, o):
    return engine.evaluate(cfg, state, o)


# --- Tagesart und Szene ----------------------------------------------------------


def test_scene_from_schedule_and_midnight_wrap():
    cfg = sample_config()
    # Montag 16.11.: Bürotag
    assert engine.scene_at(cfg, at(16, "06:30"), None) == ("komfort", "07:45")
    assert engine.scene_at(cfg, at(16, "12:00"), None) == ("abwesend", "17:00")
    # 02:00 Montag: vor dem ersten Abschnitt gilt der letzte vom Sonntag (Wochenende: nacht)
    assert engine.scene_at(cfg, at(16, "02:00"), None)[0] == "nacht"
    # nach dem letzten Abschnitt: nächster Wechsel ist der erste von morgen (Di Bürotag 06:00)
    assert engine.scene_at(cfg, at(16, "23:00"), None) == ("nacht", "06:00")


def test_holiday_uses_holiday_day_type():
    cfg = sample_config()
    dt, reason = engine.day_type_for(cfg, at(16, "09:00"), workday=False)
    assert dt["id"] == "wochenende"
    assert "Feiertag" in reason
    dt, _ = engine.day_type_for(cfg, at(18, "09:00"), workday=True)  # Mittwoch
    assert dt["id"] == "homeoffice"


# --- Heizblöcke ---------------------------------------------------------------


def test_block_starts_when_cold_enough():
    cfg = sample_config()
    r = run(cfg, engine.empty_state(), obs(at(16, "06:30"), wz=20.0, sz=18.5))
    # Wohnzimmer 1 K, Schlafzimmer 0,5 K unter Ziel, gewichtet 0,875 K
    assert ("stove_start",) in r.actions
    assert r.status["stove"]["phase"] == "block"
    assert r.status["stove"]["starts_today"] == 1


def test_no_start_when_almost_warm():
    cfg = sample_config()
    r = run(cfg, engine.empty_state(), obs(at(16, "06:30"), wz=20.8, sz=18.9))
    assert ("stove_start",) not in r.actions
    assert r.status["stove"]["phase"] == "idle"


def test_min_burn_then_stop_then_pause():
    cfg = sample_config()
    start = at(16, "17:00")  # Komfort bis 22:30
    r = run(cfg, engine.empty_state(), obs(start, wz=19.5, sz=18.0))
    assert ("stove_start",) in r.actions
    state = r.state
    # nach 30 min ist es warm, aber Mindestbrenndauer 90 min -> weiter
    r = run(cfg, state, obs(start + timedelta(minutes=30), wz=22.0, sz=20.0))
    assert ("stove_stop",) not in r.actions
    assert r.status["stove"]["phase"] == "block"
    # nach 90 min: Ziel erreicht -> aus
    r = run(cfg, r.state, obs(start + timedelta(minutes=91), wz=22.0, sz=20.0))
    assert ("stove_stop",) in r.actions
    assert r.status["stove"]["phase"] == "pause"
    # 30 min später wieder kalt: Pause (60 min) verhindert Neustart
    r2 = run(cfg, r.state, obs(start + timedelta(minutes=121), wz=19.0, sz=17.0))
    assert ("stove_start",) not in r2.actions
    assert r2.status["stove"]["phase"] == "pause"
    # nach der Pause darf er wieder
    r3 = run(cfg, r2.state, obs(start + timedelta(minutes=155), wz=19.0, sz=17.0))
    assert ("stove_start",) in r3.actions


def test_max_burn_stops_even_if_cold():
    cfg = sample_config()
    state = {**engine.empty_state(), "block_start": at(16, "06:00").isoformat()}
    r = run(cfg, state, obs(at(16, "11:01"), wz=18.0, sz=17.0))
    assert ("stove_stop",) in r.actions


def test_max_starts_per_day():
    cfg = sample_config()
    now = at(16, "18:00")
    state = {
        **engine.empty_state(),
        "starts": [(now - timedelta(hours=h)).isoformat() for h in (2, 5, 8, 11)],
    }
    r = run(cfg, state, obs(now, wz=19.0, sz=17.5))
    assert ("stove_start",) not in r.actions
    assert r.status["stove"]["phase"] == "blocked"
    assert "Starts" in r.status["stove"]["reason"]


def test_frost_overrides_max_starts_but_not_pause():
    cfg = sample_config()
    now = at(16, "18:00")
    state = {
        **engine.empty_state(),
        "starts": [(now - timedelta(hours=h)).isoformat() for h in (2, 5, 8, 11)],
    }
    r = run(cfg, state, obs(now, wz=11.0, sz=17.0))
    assert ("stove_start",) in r.actions
    state = {
        **engine.empty_state(),
        "last_stop": (now - timedelta(minutes=10)).isoformat(),
    }
    r = run(cfg, state, obs(now, wz=11.0, sz=17.0))
    assert ("stove_start",) not in r.actions


def test_frost_only_scene():
    cfg = sample_config()
    # 12:00 Montag = abwesend (nur Frostschutz, Untergrenze 16 °C)
    r = run(cfg, engine.empty_state(), obs(at(16, "12:00"), wz=17.0, sz=16.5))
    assert ("stove_start",) not in r.actions
    r = run(cfg, engine.empty_state(), obs(at(16, "12:00"), wz=15.5, sz=16.5))
    assert ("stove_start",) in r.actions


def test_deny_scene_stops_running_block():
    cfg = sample_config()
    cfg["scenes"][0]["stove"] = "deny"  # komfort
    state = {**engine.empty_state(), "block_start": at(16, "06:00").isoformat()}
    r = run(cfg, state, obs(at(16, "06:20"), wz=19.0))
    assert ("stove_stop",) in r.actions


def test_manual_pause_blocks_start():
    cfg = sample_config()
    now = at(16, "06:30")
    state = {
        **engine.empty_state(),
        "pause_until": (now + timedelta(hours=2)).isoformat(),
    }
    r = run(cfg, state, obs(now, wz=19.0, sz=18.0))
    assert ("stove_start",) not in r.actions
    assert r.status["stove"]["phase"] == "blocked"


# --- Öffnungen und Anwesenheit ---------------------------------------------------


def test_short_opening_is_ignored():
    cfg = sample_config()
    now = at(16, "06:30")
    r = run(
        cfg,
        engine.empty_state(),
        obs(now, wz=20.0, open_since=now - timedelta(minutes=1)),
    )
    room = r.status["rooms"][0]
    assert room["open"] is False
    assert r.status["alerts"] == []


def test_opening_closes_radiator_then_blocks_stove():
    cfg = sample_config()
    now = at(16, "06:30")
    r = run(
        cfg,
        engine.empty_state(),
        obs(now, wz=19.5, sz=18.0, open_since=now - timedelta(minutes=5)),
    )
    room = r.status["rooms"][0]
    assert room["open"] is True
    assert room["radiator_setpoint"] == cfg["parameters"]["frost_c"]
    assert ("radiator", "climate.heizung_wohnzimmer", 12.0) in r.actions
    r = run(
        cfg,
        engine.empty_state(),
        obs(now, wz=19.5, sz=17.0, open_since=now - timedelta(minutes=12)),
    )
    assert ("stove_start",) not in r.actions
    assert r.status["stove"]["phase"] == "blocked"
    assert r.status["alerts"][0]["minutes"] == 12
    assert "Terrassentür" in r.status["alerts"][0]["message"]


def test_opening_in_empty_room_alerts_early():
    """Niemand im Raum, Tür geht auf (z. B. der Hund): nach 1 Minute Hinweis."""
    cfg = sample_config()
    now = at(18, "10:00")
    o = obs(
        now,
        wz=19.5,
        open_since=now - timedelta(minutes=1),
        empty_since=now - timedelta(minutes=20),
    )
    r = run(cfg, engine.empty_state(), o)
    assert r.status["alerts"], "Hinweis erwartet"
    assert r.status["rooms"][0]["open"] is True


def test_empty_room_is_set_back():
    cfg = sample_config()
    now = at(16, "06:30")
    r = run(cfg, engine.empty_state(), obs(now, empty_since=now - timedelta(minutes=60)))
    assert r.status["rooms"][0]["target"] == 19.5  # 21 - 1,5


def test_radiators_open_during_block_and_only_on_change():
    cfg = sample_config()
    now = at(16, "06:30")
    r = run(cfg, engine.empty_state(), obs(now, wz=19.5, sz=18.0))
    assert ("radiator", "climate.heizung_wohnzimmer", 22.0) in r.actions  # 21 + 1
    r2 = run(cfg, r.state, obs(now + timedelta(minutes=1), wz=19.6, sz=18.0))
    assert not [a for a in r2.actions if a[0] == "radiator"]


# --- Betriebsarten und Übersteuerungen ------------------------------------------


def test_shadow_ignores_real_stove_state():
    cfg = sample_config()
    state = {**engine.empty_state(), "block_start": at(16, "06:00").isoformat()}
    r = run(
        cfg,
        state,
        obs(at(16, "06:20"), wz=19.0, stove=StoveObs(available=True, on=False)),
    )
    assert r.status["stove"]["phase"] == "block"


def test_active_adopts_manual_start_and_notices_stop():
    cfg = sample_config(mode="active")
    r = run(
        cfg,
        engine.empty_state(),
        obs(at(16, "06:30"), wz=21.0, stove=StoveObs(available=True, on=True)),
    )
    assert r.state["block_start"] is not None
    assert any("von Hand" in t for t in r.log)
    r = run(
        cfg,
        r.state,
        obs(at(16, "06:40"), wz=21.0, stove=StoveObs(available=True, on=False)),
    )
    assert r.state["block_start"] is None
    assert r.state["last_stop"] is not None


def test_active_needs_reachable_stove():
    cfg = sample_config(mode="active")
    r = run(
        cfg,
        engine.empty_state(),
        obs(at(16, "06:30"), wz=19.0, stove=StoveObs(available=False)),
    )
    assert ("stove_start",) not in r.actions
    assert r.status["stove"]["reason"].endswith("Ofen nicht erreichbar")


def test_override_and_expiry():
    cfg = sample_config()
    now = at(16, "12:00")
    state = {
        **engine.empty_state(),
        "override": {
            "scene": "komfort",
            "until": (now + timedelta(hours=1)).isoformat(),
        },
    }
    r = run(cfg, state, obs(now))
    assert r.status["scene"]["id"] == "komfort"
    assert r.status["scene"]["source"] == "override"
    r = run(cfg, r.state, obs(now + timedelta(hours=2)))
    assert r.status["scene"]["id"] == "abwesend"
    assert r.state["override"] is None


def test_boost_raises_targets():
    cfg = sample_config()
    now = at(16, "06:30")
    state = {
        **engine.empty_state(),
        "boost": {"delta": 1.0, "until": (now + timedelta(hours=1)).isoformat()},
    }
    r = run(cfg, state, obs(now))
    assert r.status["rooms"][0]["target"] == 22.0


def test_missing_temperatures_no_start():
    cfg = sample_config()
    o = Observation(now=at(16, "06:30"), rooms={}, stove=StoveObs(available=True))
    r = run(cfg, engine.empty_state(), o)
    assert ("stove_start",) not in r.actions
    assert r.status["house"]["deficit_k"] is None


# --- Ofen-Funktionen ---------------------------------------------------------------


def test_power_level_follows_demand_and_cold():
    cfg = sample_config()
    now = at(16, "17:00")
    stove = StoveObs(available=True, has_power=True)
    # knapp über Startschwelle -> kleine Stufe
    r = run(cfg, engine.empty_state(), obs(now, wz=20.4, sz=18.4, stove=stove))
    assert ("stove_power", 1) in r.actions
    # nächste Auswertung gleicher Bedarf: kein neuer Befehl
    r2 = run(cfg, r.state, obs(now + timedelta(minutes=1), wz=20.4, sz=18.4, stove=stove))
    assert not [a for a in r2.actions if a[0] == "stove_power"]
    # großer Bedarf -> höchste Stufe (3)
    r3 = run(cfg, engine.empty_state(), obs(now, wz=18.5, sz=17.0, stove=stove))
    assert ("stove_power", 3) in r3.actions
    # Frost draußen -> höchste Stufe auch bei kleinem Bedarf
    r4 = run(cfg, engine.empty_state(), obs(now, wz=20.4, sz=18.4, stove=stove, outdoor_c=-5))
    assert ("stove_power", 3) in r4.actions
    assert r4.status["stove"]["power_level"] == 3


def test_power_lowest_when_door_long_open():
    cfg = sample_config()
    now = at(16, "17:30")
    state = {**engine.empty_state(), "block_start": (now - timedelta(minutes=20)).isoformat()}
    stove = StoveObs(available=True, has_power=True)
    r = run(
        cfg, state, obs(now, wz=18.0, sz=17.0, stove=stove, open_since=now - timedelta(minutes=15))
    )
    assert ("stove_power", 1) in r.actions


def test_no_power_without_entity_or_outside_block():
    cfg = sample_config()
    r = run(cfg, engine.empty_state(), obs(at(16, "17:00"), wz=19.0, sz=18.0))
    assert not [a for a in r.actions if a[0] == "stove_power"]
    r = run(
        cfg,
        engine.empty_state(),
        obs(at(16, "17:00"), wz=22.0, stove=StoveObs(available=True, has_power=True)),
    )
    assert r.status["stove"]["power_level"] is None


def test_stove_error_blocks_and_stops():
    cfg = sample_config()
    now = at(16, "17:00")
    err = StoveObs(available=True, error=True)
    r = run(cfg, engine.empty_state(), obs(now, wz=19.0, sz=17.0, stove=err))
    assert ("stove_start",) not in r.actions
    assert r.status["stove"]["error"] is True
    assert "Störung" in r.status["stove"]["reason"]
    state = {**engine.empty_state(), "block_start": (now - timedelta(minutes=10)).isoformat()}
    r = run(cfg, state, obs(now, wz=19.0, sz=17.0, stove=err))
    assert ("stove_stop",) in r.actions


def test_chrono_and_eco_are_switched_off():
    cfg = sample_config()
    o = obs(at(16, "17:00"), wz=22.0, stove=StoveObs(available=True, eco_on=True), chrono_on=True)
    r = run(cfg, engine.empty_state(), o)
    assert ("chrono_off",) in r.actions
    assert ("eco_off",) in r.actions
    assert r.status["stove"]["chrono_warning"] and r.status["stove"]["eco_warning"]


def test_error_is_not_adopted_as_manual_start():
    """Störung bei „Ein“ (Ofen leer): kein Block, kein Befehl, kein Start gezählt."""
    cfg = sample_config(mode="active")
    state = engine.empty_state()
    for minute in ("06:30", "06:31", "06:32"):
        r = run(
            cfg,
            state,
            obs(at(16, minute), wz=21.0, stove=StoveObs(available=True, on=True, error=True)),
        )
        state = r.state
        assert r.state["block_start"] is None
        assert not [a for a in r.actions if a[0].startswith("stove")]
    assert r.state["starts"] == []
    assert not any("von Hand" in t for t in r.log)


def test_recovery_after_airing_delays_start():
    cfg = sample_config()
    now = at(16, "06:30")
    o = obs(now, wz=19.0, sz=19.0)
    # Wohnzimmer 10 min gelüftet, vor 5 min geschlossen: zählt noch nicht
    o.rooms["wohnzimmer"].closed_at = now - timedelta(minutes=5)
    o.rooms["wohnzimmer"].last_open_minutes = 10
    r = run(cfg, engine.empty_state(), o)
    assert ("stove_start",) not in r.actions
    wz = next(x for x in r.status["rooms"] if x["id"] == "wohnzimmer")
    assert wz["recover_until"] == (now + timedelta(minutes=15)).isoformat()
    # Heizkörper bleibt normal (nicht Frostschutz)
    assert wz["radiator_setpoint"] == 21.0
    # nach 20 min zählt der Raum wieder
    later = now + timedelta(minutes=16)
    o2 = obs(later, wz=19.0, sz=19.0)
    o2.rooms["wohnzimmer"].closed_at = now - timedelta(minutes=5)
    o2.rooms["wohnzimmer"].last_open_minutes = 10
    r = run(cfg, engine.empty_state(), o2)
    assert ("stove_start",) in r.actions


def test_short_opening_has_no_recovery():
    cfg = sample_config()
    now = at(16, "06:30")
    o = obs(now, wz=19.0, sz=19.0)
    o.rooms["wohnzimmer"].closed_at = now - timedelta(minutes=1)
    o.rooms["wohnzimmer"].last_open_minutes = 1  # kürzer als „kurz lüften erlaubt“
    r = run(cfg, engine.empty_state(), o)
    assert ("stove_start",) in r.actions


def test_recovery_can_be_switched_off():
    params = {**sample_config()["parameters"], "opening_recovery_min": 0}
    cfg = sample_config(parameters=params)
    now = at(16, "06:30")
    o = obs(now, wz=19.0, sz=19.0)
    o.rooms["wohnzimmer"].closed_at = now - timedelta(minutes=1)
    o.rooms["wohnzimmer"].last_open_minutes = 10
    assert ("stove_start",) in run(cfg, engine.empty_state(), o).actions


# --- 0.5.0: sanfter Start, Selbstabschaltung, Aufheizen -------------------------------


def soft_config(minutes=5, **kw):
    cfg = sample_config(**kw)
    cfg["parameters"]["soft_start_min"] = minutes
    return cfg


def test_soft_start_opens_radiators_before_ignition():
    cfg = soft_config()
    now = at(16, "06:30")
    r = run(cfg, engine.empty_state(), obs(now, wz=20.0, sz=18.5))
    assert ("stove_start",) not in r.actions
    assert r.status["stove"]["phase"] == "prepare"
    assert r.status["stove"]["start_at"] == (now + timedelta(minutes=5)).isoformat()
    # Heizkörper schon auf Block-Sollwert (Ziel + 1 K)
    assert ("radiator", "climate.heizung_wohnzimmer", 22.0) in r.actions
    r = run(cfg, r.state, obs(now + timedelta(minutes=3), wz=20.0, sz=18.5))
    assert ("stove_start",) not in r.actions
    assert r.status["stove"]["phase"] == "prepare"
    r = run(cfg, r.state, obs(now + timedelta(minutes=5), wz=20.0, sz=18.5))
    assert ("stove_start",) in r.actions
    assert r.status["stove"]["phase"] == "block"
    assert r.status["stove"]["starts_today"] == 1
    assert r.state["prepare_since"] is None


def test_soft_start_dropped_when_no_longer_needed():
    cfg = soft_config()
    now = at(16, "06:30")
    r = run(cfg, engine.empty_state(), obs(now, wz=20.0, sz=18.5))
    r = run(cfg, r.state, obs(now + timedelta(minutes=2), wz=21.5, sz=19.5))
    assert r.status["stove"]["phase"] == "idle"
    assert r.state["prepare_since"] is None
    # Heizkörper zurück auf Ziel
    assert ("radiator", "climate.heizung_wohnzimmer", 21.0) in r.actions


def test_own_start_is_not_mistaken_for_manual_stop():
    """19.11.2026: kurz nach dem Startbefehl meldete der Ofen noch 'aus'."""
    cfg = sample_config(mode="active")
    now = at(16, "06:30")
    r = run(cfg, engine.empty_state(), obs(now, wz=20.0, stove=StoveObs(available=True)))
    assert ("stove_start",) in r.actions
    r = run(cfg, r.state, obs(now + timedelta(seconds=5), wz=20.0, stove=StoveObs(available=True)))
    assert r.state["block_start"] is not None
    assert r.state["last_stop"] is None
    assert not any("Heizblock beendet" in t for t in r.log)
    r = run(
        cfg,
        r.state,
        obs(now + timedelta(seconds=15), wz=20.0, stove=StoveObs(available=True, on=True)),
    )
    assert r.status["stove"]["starts_today"] == 1  # nicht doppelt gezählt
    # bleibt er wirklich aus, endet der Block nach der Wartezeit
    r = run(cfg, r.state, obs(now + timedelta(minutes=10), wz=20.0, stove=StoveObs(available=True)))
    assert r.state["block_start"] is None


def test_never_started_stove_ends_block_after_confirm_time():
    cfg = sample_config(mode="active")
    now = at(16, "06:30")
    r = run(cfg, engine.empty_state(), obs(now, wz=20.0, stove=StoveObs(available=True)))
    r = run(cfg, r.state, obs(now + timedelta(minutes=4), wz=20.0, stove=StoveObs(available=True)))
    assert r.state["block_start"] is None


def _burning(water=40.0, on=True):
    return StoveObs(available=True, on=on, burning=on, water_c=water)


def test_self_off_with_hot_water_keeps_block_and_waits():
    """19.11.2026: Wasser in 6 min auf 61 °C, Ofen schaltet selbst ab und zündet neu."""
    cfg = sample_config(mode="active")
    start = at(16, "18:10")
    state = {
        **engine.empty_state(),
        "block_start": start.isoformat(),
        "starts": [start.isoformat()],
    }
    r = run(cfg, state, obs(start + timedelta(minutes=13), wz=20.0, stove=_burning(61.5, False)))
    assert r.state["block_start"] is not None
    assert r.status["stove"]["self_off"] is True
    assert r.status["stove"]["phase"] == "block"
    assert "wartet" in r.status["stove"]["reason"]
    assert ("stove_stop",) not in r.actions
    r = run(cfg, r.state, obs(start + timedelta(minutes=25), wz=20.5, stove=_burning(55.0)))
    assert r.status["stove"]["self_off"] is False
    assert r.status["stove"]["starts_today"] == 1
    assert any("wieder gezündet" in t for t in r.log)


def test_self_off_gives_up_after_wait():
    cfg = sample_config(mode="active")
    start = at(16, "18:10")
    off = start + timedelta(minutes=13)
    state = {**engine.empty_state(), "block_start": start.isoformat()}
    r = run(cfg, state, obs(off, wz=20.0, stove=_burning(61.5, False)))
    r = run(cfg, r.state, obs(off + timedelta(minutes=31), wz=20.0, stove=_burning(35.0, False)))
    assert r.state["block_start"] is None
    assert r.state["last_stop"] == off.isoformat()  # Pause zählt ab dem Abschalten
    # der Ofen ist innerlich noch "ein": ausdrücklich ausschalten (20.11.2026)
    assert ("stove_stop",) in r.actions
    assert r.state["reignite_watch"] is not None


def test_off_with_cold_water_ends_block_at_once():
    cfg = sample_config(mode="active")
    start = at(16, "18:10")
    state = {**engine.empty_state(), "block_start": start.isoformat()}
    r = run(cfg, state, obs(start + timedelta(minutes=30), wz=20.0, stove=_burning(35.0, False)))
    assert r.state["block_start"] is None


def test_self_off_wait_can_be_switched_off():
    cfg = sample_config(mode="active")
    cfg["parameters"]["self_off_wait_min"] = 0
    start = at(16, "18:10")
    state = {**engine.empty_state(), "block_start": start.isoformat()}
    r = run(cfg, state, obs(start + timedelta(minutes=13), wz=20.0, stove=_burning(61.5, False)))
    assert r.state["block_start"] is None


def _warmup(now, minutes=90, start_offset=0):
    return {
        "start_at": (now + timedelta(minutes=start_offset)).isoformat(),
        "until": (now + timedelta(minutes=start_offset + minutes)).isoformat(),
        "arrive": None,
        "started": False,
    }


def test_warmup_starts_when_below_normal_target_and_away():
    cfg = sample_config()
    now = at(16, "12:00")  # Bürotag: Abwesend (Ofen nur Frostschutz)
    state = {**engine.empty_state(), "warmup": _warmup(now)}
    r = run(cfg, state, obs(now, wz=17.0, sz=15.0, occupied=False))
    assert ("stove_start",) in r.actions
    assert r.status["warmup"]["active"] is True
    assert "Aufheizen" in r.status["stove"]["reason"]
    wz = next(x for x in r.status["rooms"] if x["id"] == "wohnzimmer")
    assert wz["target"] == 22.0  # Komfort 21 + 1 K
    # nach der Mindestbrenndauer warm genug: aus, und kein zweiter Start im Aufheizen
    r = run(cfg, r.state, obs(now + timedelta(minutes=91), wz=22.5, sz=20.5))
    assert ("stove_stop",) in r.actions
    r = run(cfg, r.state, obs(now + timedelta(minutes=85 + 70), wz=22.5, sz=20.5))
    assert ("stove_start",) not in r.actions


def test_warmup_ends_and_returns_to_schedule():
    cfg = sample_config()
    now = at(16, "12:00")
    state = {**engine.empty_state(), "warmup": _warmup(now, minutes=30)}
    r = run(cfg, state, obs(now + timedelta(minutes=31), wz=21.5, sz=19.5))
    assert r.state["warmup"] is None
    assert r.status["warmup"] is None
    assert any("Aufheizen beendet" in t for t in r.log)


def test_warmup_for_arrival_waits_for_start_time():
    cfg = sample_config()
    now = at(16, "16:00")
    state = {**engine.empty_state(), "warmup": _warmup(now, minutes=120, start_offset=30)}
    r = run(cfg, state, obs(now, wz=21.5, sz=19.5))
    assert ("stove_start",) not in r.actions
    assert r.status["warmup"]["active"] is False
    r = run(cfg, r.state, obs(now + timedelta(minutes=30), wz=21.5, sz=19.5))
    assert ("stove_start",) in r.actions


def test_warmup_respects_pause_and_open_door():
    cfg = sample_config()
    now = at(16, "12:00")
    state = {
        **engine.empty_state(),
        "warmup": _warmup(now),
        "last_stop": (now - timedelta(minutes=20)).isoformat(),
    }
    r = run(cfg, state, obs(now, wz=21.5, sz=19.5))
    assert ("stove_start",) not in r.actions
    assert r.status["stove"]["phase"] == "pause"


def test_house_average_temperature_and_target():
    cfg = sample_config()
    r = run(cfg, engine.empty_state(), obs(at(16, "06:30"), wz=20.0, sz=18.0))
    # Wichtigkeit 3 und 1: (3*20 + 18) / 4
    assert r.status["house"]["temperature_c"] == 19.5
    assert r.status["house"]["target_c"] == 20.5


# --- Selbstzündung ohne Bedarf (20.11.2026) ---------------------------------------


def test_reignition_without_demand_is_switched_off_not_adopted():
    """Block endet (Ziel erreicht), Hydro-Ofen zündet nach dem Abkühlen selbst wieder."""
    cfg = sample_config(mode="active")
    stop = at(16, "08:32")
    state = {**engine.empty_state(), "last_stop": stop.isoformat()}
    later = stop + timedelta(minutes=16)
    r = run(cfg, state, obs(later, wz=24.5, sz=23.5, stove=_burning(75.0)))
    assert r.state["block_start"] is None
    assert ("stove_stop",) in r.actions
    assert r.status["stove"]["starts_today"] == 0
    assert any("von selbst neu gezündet, kein Bedarf, ausgeschaltet" in t for t in r.log)
    assert not any("von Hand" in t for t in r.log)
    assert r.status["stove"]["reignitions_today"] == 1
    # eine Minute später brennt er noch: kein neuer Befehl, kein neuer Eintrag
    r = run(cfg, r.state, obs(later + timedelta(minutes=1), wz=24.5, sz=23.5, stove=_burning(75.0)))
    assert ("stove_stop",) not in r.actions
    assert not r.log
    # nach 5 min noch immer an: Befehl wiederholen
    r = run(cfg, r.state, obs(later + timedelta(minutes=6), wz=24.5, sz=23.5, stove=_burning(75.0)))
    assert ("stove_stop",) in r.actions
    # aus: Merker zurück
    r = run(
        cfg, r.state, obs(later + timedelta(minutes=8), wz=24.5, sz=23.5, stove=_burning(on=False))
    )
    assert r.state["reignite_stop"] is None


def test_ignition_during_manual_pause_is_switched_off():
    cfg = sample_config(mode="active")
    now = at(16, "11:00")
    state = {**engine.empty_state(), "pause_until": (now + timedelta(hours=3)).isoformat()}
    r = run(cfg, state, obs(now, wz=24.0, stove=_burning(70.0)))
    assert r.state["block_start"] is None
    assert ("stove_stop",) in r.actions
    assert r.state["starts"] == []


def test_manual_start_long_after_stop_is_still_adopted():
    cfg = sample_config(mode="active")
    cfg["parameters"]["hard_stop_above_k"] = 0  # Grenze "zu warm" aus (eigene Tests)
    stop = at(16, "08:00")
    state = {**engine.empty_state(), "last_stop": stop.isoformat()}
    r = run(cfg, state, obs(stop + timedelta(hours=4), wz=21.0, stove=_burning()))
    assert r.state["block_start"] is not None
    assert any("von Hand" in t for t in r.log)


def test_ignition_with_demand_shortly_after_stop_is_adopted():
    cfg = sample_config(mode="active")
    stop = at(16, "17:00")
    state = {**engine.empty_state(), "last_stop": stop.isoformat()}
    r = run(cfg, state, obs(stop + timedelta(minutes=40), wz=19.0, sz=17.5, stove=_burning()))
    assert r.state["block_start"] is not None


# --- Kesselschutz (20.11.2026: 92,5 °C bei zugedrehten Heizkörpern) -------------


def test_overheat_stops_block_and_opens_radiators():
    cfg = sample_config(mode="active")
    start = at(16, "07:00")
    state = {
        **engine.empty_state(),
        "block_start": start.isoformat(),
        "starts": [start.isoformat()],
    }
    r = run(cfg, state, obs(start + timedelta(minutes=10), wz=22.0, stove=_burning(91.0)))
    assert ("stove_stop",) in r.actions
    assert r.state["block_start"] is None
    assert r.status["stove"]["overheat"] is True
    assert "Kesselschutz" in r.status["stove"]["reason"]
    radiators = [a for a in r.actions if a[0] == "radiator"]
    assert radiators and all(a[2] == 26.0 for a in radiators)
    assert any("Kesselschutz" in t for t in r.log)


def test_overheat_blocks_start_until_cool_then_releases():
    cfg = sample_config(mode="active")
    now = at(16, "07:00")
    state = {**engine.empty_state(), "overheat_since": now.isoformat()}
    cold = dict(wz=18.0, sz=16.5)
    r = run(cfg, state, obs(now + timedelta(minutes=20), stove=_burning(80.0, False), **cold))
    assert ("stove_start",) not in r.actions
    assert r.status["stove"]["phase"] == "blocked"
    assert r.status["stove"]["overheat"] is True
    r = run(cfg, r.state, obs(now + timedelta(minutes=40), stove=_burning(74.0, False), **cold))
    assert r.status["stove"]["overheat"] is False
    assert any("Kesselschutz beendet" in t for t in r.log)
    assert ("stove_start",) in r.actions


def test_overheat_switches_off_self_ignition_and_is_not_adopted():
    cfg = sample_config(mode="active")
    now = at(16, "08:48")
    state = {**engine.empty_state(), "overheat_since": (now - timedelta(minutes=30)).isoformat()}
    r = run(cfg, state, obs(now, wz=24.0, stove=_burning(82.0)))
    assert ("stove_stop",) in r.actions
    assert r.state["block_start"] is None
    assert r.state["starts"] == []
    r = run(cfg, r.state, obs(now + timedelta(minutes=1), wz=24.0, stove=_burning(82.0)))
    assert ("stove_stop",) not in r.actions  # nicht jede Minute


def test_overheat_ends_when_water_sensor_gone_for_two_hours():
    cfg = sample_config(mode="active")
    now = at(16, "07:00")
    state = {**engine.empty_state(), "overheat_since": now.isoformat()}
    r = run(cfg, state, obs(now + timedelta(minutes=60), stove=_burning(None, False)))
    assert r.status["stove"]["overheat"] is True
    r = run(cfg, r.state, obs(now + timedelta(minutes=121), stove=_burning(None, False)))
    assert r.status["stove"]["overheat"] is False


def test_shadow_overheat_does_not_switch_stove():
    cfg = sample_config()
    now = at(16, "07:00")
    r = run(cfg, engine.empty_state(), obs(now, wz=24.0, stove=_burning(93.0)))
    assert r.status["stove"]["overheat"] is True
    assert ("stove_stop",) not in r.actions


# --- Ablauf vom 20.11.2026: Blockende während Selbstabschaltung --------------------

WARM = {"wz": 24.5, "sz": 23.5}  # Haus deutlich über Ziel


def _self_off(water=72.0):
    return StoveObs(available=True, on=False, burning=False, water_c=water)


def test_block_end_during_self_off_then_reignition_is_switched_off():
    """08:09 selbst abgeschaltet, 08:32 Ziel erreicht, 08:48 und 09:52 zündet er selbst."""
    cfg = sample_config(mode="active")
    cfg["parameters"]["hard_stop_above_k"] = 0  # wie am 20.11.: Block läuft bis 08:32
    # früheres Ende bei heißem Kessel (0.14.5) aus: hier geht es um den Ablauf vom 20.11.
    cfg["parameters"]["dump_start_c"] = 85
    start = at(16, "07:01")
    state = {
        **engine.empty_state(),
        "block_start": start.isoformat(),
        "starts": [start.isoformat()],
    }
    r = run(cfg, state, obs(at(16, "08:09"), **WARM, stove=_self_off()))
    assert r.status["stove"]["self_off"] is True
    assert ("stove_stop",) not in r.actions  # Mindestbrenndauer läuft noch
    # Block endet, während der Ofen wegen heißem Wasser pausiert: trotzdem Aus-Befehl
    r = run(cfg, r.state, obs(at(16, "08:32"), **WARM, stove=_self_off(66.0)))
    assert r.state["block_start"] is None
    assert ("stove_stop",) in r.actions
    assert r.state["reignite_watch"] is not None
    # der Ofen bleibt aus: kein weiterer Befehl
    r = run(cfg, r.state, obs(at(16, "08:40"), **WARM, stove=_self_off(58.0)))
    assert ("stove_stop",) not in r.actions
    # 08:48 meldet er "brennt": ausschalten statt übernehmen
    r = run(cfg, r.state, obs(at(16, "08:48"), **WARM, stove=_burning(52.0)))
    assert r.state["block_start"] is None
    assert ("stove_stop",) in r.actions
    assert ("stove_start",) not in r.actions
    assert r.log == ["Ofen hat von selbst neu gezündet, kein Bedarf, ausgeschaltet"]
    assert r.status["stove"]["starts_today"] == 1
    assert r.status["stove"]["reignitions_today"] == 1
    r = run(cfg, r.state, obs(at(16, "08:50"), **WARM, stove=_self_off(55.0)))
    # 09:52 noch einmal: wieder aus, eigener Protokolleintrag, eigene Zählung
    r = run(cfg, r.state, obs(at(16, "09:52"), **WARM, stove=_burning(45.0)))
    assert ("stove_stop",) in r.actions
    assert r.state["block_start"] is None
    assert not any("von Hand" in t for t in r.log)
    assert r.status["stove"]["starts_today"] == 1
    assert r.status["stove"]["reignitions_today"] == 2
    # die Start-Grenze ist nicht verbraucht: am Abend darf die Regel wieder heizen
    r = run(cfg, r.state, obs(at(16, "09:54"), **WARM, stove=_self_off(50.0)))
    r = run(cfg, r.state, obs(at(16, "17:30"), wz=19.0, sz=17.5))
    assert ("stove_start",) in r.actions


def test_block_given_up_during_self_off_sends_stop_and_catches_reignition():
    """08:56 selbst abgeschaltet, 09:26 Wartezeit um (früher ohne Aus-Befehl), 09:52 Zündung."""
    cfg = sample_config(mode="active")
    start = at(16, "08:48")
    state = {
        **engine.empty_state(),
        "block_start": start.isoformat(),
        "starts": [start.isoformat()],
    }
    r = run(cfg, state, obs(at(16, "08:56"), **WARM, stove=_self_off()))
    assert r.status["stove"]["self_off"] is True
    r = run(cfg, r.state, obs(at(16, "09:26"), **WARM, stove=_self_off(48.0)))
    assert r.state["block_start"] is None
    assert ("stove_stop",) in r.actions
    assert any("schaltet ihn ganz aus" in t for t in r.log)
    r = run(cfg, r.state, obs(at(16, "09:52"), **WARM, stove=_burning(40.0)))
    assert r.state["block_start"] is None
    assert ("stove_stop",) in r.actions
    assert any("von selbst neu gezündet, kein Bedarf" in t for t in r.log)
    assert r.status["stove"]["starts_today"] == 1


def test_reignition_after_self_off_with_demand_is_not_called_manual():
    cfg = sample_config(mode="active")
    end = at(16, "17:00")
    state = {
        **engine.empty_state(),
        "last_stop": end.isoformat(),
        "reignite_watch": end.isoformat(),
    }
    r = run(cfg, state, obs(end + timedelta(minutes=40), wz=19.0, sz=17.5, stove=_burning()))
    assert r.state["block_start"] is not None
    assert any("von selbst neu gezündet (nach Selbstabschaltung)" in t for t in r.log)
    assert not any("von Hand" in t for t in r.log)
    assert r.status["stove"]["starts_today"] == 1
    assert r.status["stove"]["reignitions_today"] == 1
    assert r.state["reignite_watch"] is None


def test_block_end_while_burning_sets_no_reignite_watch():
    """Normales Blockende bei brennendem Ofen: ein späterer Start gilt weiter als von Hand."""
    cfg = sample_config(mode="active")
    start = at(16, "07:01")
    state = {**engine.empty_state(), "block_start": start.isoformat()}
    r = run(cfg, state, obs(at(16, "08:32"), **WARM, stove=_burning(60.0)))
    assert ("stove_stop",) in r.actions
    assert r.state["reignite_watch"] is None


def test_shadow_mode_never_stops_reigniting_stove():
    cfg = sample_config()  # Schattenbetrieb
    end = at(16, "08:32")
    state = {
        **engine.empty_state(),
        "last_stop": end.isoformat(),
        "reignite_watch": end.isoformat(),
    }
    r = run(cfg, state, obs(at(16, "08:48"), **WARM, stove=_burning(52.0)))
    assert ("stove_stop",) not in r.actions


# --- Haus deutlich über Ziel: sofort aus (hard_stop_above_k) -----------------------


def test_block_ends_before_min_burn_when_house_far_above_target():
    """20.11.2026: Block lief 90 min Mindestbrenndauer, Haus am Ende 4,6 K über Ziel."""
    cfg = sample_config(mode="active")
    start = at(16, "07:01")
    state = {**engine.empty_state(), "block_start": start.isoformat()}
    # nach 20 min noch nicht: kürzeste erlaubte Brenndauer (gegen Takten)
    r = run(cfg, state, obs(start + timedelta(minutes=20), **WARM, stove=_burning()))
    assert r.state["block_start"] is not None
    r = run(cfg, r.state, obs(start + timedelta(minutes=31), **WARM, stove=_burning()))
    assert r.state["block_start"] is None
    assert ("stove_stop",) in r.actions
    assert any("deutlich zu warm" in t for t in r.log)
    assert r.notices == []  # eigener Block der Regel: keine Nachricht


def test_block_slightly_above_target_still_runs_min_burn():
    cfg = sample_config(mode="active")
    start = at(16, "06:10")  # Komfort: Ziele 21 / 19
    state = {**engine.empty_state(), "block_start": start.isoformat()}
    r = run(cfg, state, obs(start + timedelta(minutes=40), wz=22.0, sz=20.0, stove=_burning()))
    assert r.state["block_start"] is not None


def test_manual_start_in_warm_house_is_switched_off_with_notice():
    cfg = sample_config(mode="active")
    now = at(16, "14:00")  # kein Blockende in den letzten Stunden: echter Start von Hand
    r = run(cfg, engine.empty_state(), obs(now, **WARM, stove=_burning()))
    assert r.state["block_start"] is None
    assert ("stove_stop",) in r.actions
    assert r.status["stove"]["starts_today"] == 0
    assert any("über Ziel" in t for t in r.log)
    assert len(r.notices) == 1
    # eine Minute später: kein zweiter Befehl, keine zweite Nachricht
    r = run(cfg, r.state, obs(now + timedelta(minutes=1), **WARM, stove=_burning()))
    assert ("stove_stop",) not in r.actions
    assert r.notices == []


def test_manual_block_stopped_with_notice_when_house_gets_too_warm():
    cfg = sample_config(mode="active")
    now = at(16, "06:10")
    r = run(cfg, engine.empty_state(), obs(now, wz=20.8, sz=18.8, stove=_burning()))
    assert r.state["block_manual"] is True
    r = run(cfg, r.state, obs(now + timedelta(minutes=45), wz=23.0, sz=21.0, stove=_burning()))
    assert r.state["block_start"] is None
    assert ("stove_stop",) in r.actions
    assert len(r.notices) == 1
    assert r.state["block_manual"] is False


def test_hard_stop_can_be_switched_off():
    cfg = sample_config(mode="active")
    cfg["parameters"]["hard_stop_above_k"] = 0
    r = run(cfg, engine.empty_state(), obs(at(16, "14:00"), **WARM, stove=_burning()))
    assert r.state["block_start"] is not None
    assert r.notices == []


# --- Mir ist kalt -------------------------------------------------------------------


def _cold(now, minutes=60):
    return {**_warmup(now, minutes), "cold": True}


def _idle(water):
    return StoveObs(available=True, water_c=water)


def test_cold_uses_residual_heat_before_starting_stove():
    cfg = sample_config(mode="active")
    now = at(16, "06:10")  # Komfort 21 / 19, beim Aufheizen 1 K mehr
    state = {**engine.empty_state(), "warmup": _cold(now)}
    r = run(cfg, state, obs(now, wz=20.0, sz=18.5, stove=_idle(62.0)))
    assert ("stove_start",) not in r.actions
    assert r.status["stove"]["residual"] is True
    assert ("radiator", "climate.heizung_wohnzimmer", 23.0) in r.actions  # 21 + 1 + 1
    assert any("Kessel" in t for t in r.log)
    # nach 15 min ist das Haus wärmer geworden: weiter ohne Ofen
    r = run(cfg, r.state, obs(now + timedelta(minutes=15), wz=20.4, sz=18.7, stove=_idle(54.0)))
    assert ("stove_start",) not in r.actions
    assert r.status["stove"]["residual"] is True
    # Kessel unter der Schwelle: jetzt startet der Ofen
    r = run(cfg, r.state, obs(now + timedelta(minutes=20), wz=20.5, sz=18.8, stove=_idle(43.0)))
    assert ("stove_start",) in r.actions
    assert r.status["stove"]["residual"] is False


def test_cold_starts_stove_when_residual_heat_does_not_warm_house():
    cfg = sample_config(mode="active")
    now = at(16, "06:10")
    state = {**engine.empty_state(), "warmup": _cold(now)}
    r = run(cfg, state, obs(now, wz=20.0, sz=18.5, stove=_idle(62.0)))
    r = run(cfg, r.state, obs(now + timedelta(minutes=15), wz=20.0, sz=18.5, stove=_idle(60.0)))
    assert ("stove_start",) in r.actions
    assert any("reicht nicht" in t for t in r.log)


def test_cold_with_cold_boiler_starts_stove_at_once():
    cfg = sample_config(mode="active")
    now = at(16, "06:10")
    state = {**engine.empty_state(), "warmup": _cold(now)}
    r = run(cfg, state, obs(now, wz=20.0, sz=18.5, stove=_idle(30.0)))
    assert ("stove_start",) in r.actions


def test_cold_does_not_start_stove_when_sensors_say_warm_enough():
    """02.01.2027: "Mir ist kalt" zählt gegen das angehobene Ziel; darüber kein Start."""
    cfg = sample_config(mode="active")
    now = at(16, "06:10")
    state = {**engine.empty_state(), "warmup": _cold(now)}
    r = run(cfg, state, obs(now, wz=22.1, sz=20.1, stove=_idle(21.5)))
    assert ("stove_start",) not in r.actions
    assert any("Mir ist kalt: kein Start" in t for t in r.log)
    # unter dem angehobenen Ziel: Start
    r = run(
        cfg,
        engine.empty_state() | {"warmup": _cold(now)},
        obs(now, wz=20.9, sz=18.9, stove=_idle(21.5)),
    )
    assert ("stove_start",) in r.actions


def test_cold_residual_can_be_switched_off():
    cfg = sample_config(mode="active")
    cfg["parameters"]["cold_residual_c"] = 0
    now = at(16, "06:10")
    state = {**engine.empty_state(), "warmup": _cold(now)}
    r = run(cfg, state, obs(now, wz=20.0, sz=18.5, stove=_idle(62.0)))
    assert ("stove_start",) in r.actions


# --- Meldungen "Was die Heizung gerade tut" ------------------------------------------


def test_activity_sentences_for_start_and_stop():
    cfg = sample_config(mode="active")
    r = run(cfg, engine.empty_state(), obs(at(16, "06:30"), wz=20.0, sz=18.5))
    assert r.activity == ["Der Ofen startet jetzt. Grund: Wohnräume 0,9 K unter Ziel."]
    r = run(cfg, r.state, obs(at(16, "08:05"), wz=22.0, sz=20.0, stove=_burning()))
    assert len(r.activity) == 1
    assert r.activity[0].startswith("Der Ofen wird jetzt ausgeschaltet, er hat 95 Minuten geheizt.")
    assert "Grund:" in r.activity[0]
    # ohne Ereignis keine Nachricht
    r = run(cfg, r.state, obs(at(16, "08:06"), wz=22.0, sz=20.0))
    assert r.activity == []


# --- Weniger Überschießen (23.11.2026) -------------------------------------------------


def test_block_started_by_cold_ends_early_once_warmup_is_over_and_house_warm():
    """Start wegen "Mir ist kalt", das bald abläuft: nicht die volle Mindestbrenndauer."""
    cfg = sample_config(mode="active")
    cfg["parameters"]["hard_stop_above_k"] = 0  # nur die neue Regel prüfen
    now = at(16, "18:00")  # Komfort 21 / 19
    state = {**engine.empty_state(), "warmup": _cold(now, minutes=10)}
    r = run(cfg, state, obs(now, wz=20.5, sz=18.8, stove=_idle(30.0)))
    assert ("stove_start",) in r.actions
    assert r.state["block_warmup"] is True
    # "Mir ist kalt" vorbei, Haus über Ziel, aber noch keine 30 min: weiter
    r = run(cfg, r.state, obs(now + timedelta(minutes=20), wz=21.6, sz=19.6, stove=_burning(50)))
    assert r.state["block_start"] is not None
    # nach 30 min: Block endet, obwohl die Mindestbrenndauer (90 min) noch läuft
    r = run(cfg, r.state, obs(now + timedelta(minutes=31), wz=21.6, sz=19.6, stove=_burning(52)))
    assert r.state["block_start"] is None
    assert ("stove_stop",) in r.actions
    assert any("Aufheizen ist vorbei" in t for t in r.log)
    assert r.state["block_warmup"] is False


def test_normal_block_ends_early_when_water_hot_and_target_reached():
    cfg = sample_config(mode="active")
    cfg["parameters"]["hard_stop_above_k"] = 0
    now = at(16, "18:00")
    state = {**engine.empty_state(), "block_start": now.isoformat(), "starts": [now.isoformat()]}
    # Ziel erreicht, Wasser noch kühl: Mindestbrenndauer gilt weiter
    r = run(cfg, state, obs(now + timedelta(minutes=40), wz=21.6, sz=19.6, stove=_burning(60)))
    assert r.state["block_start"] is not None
    # Wasser über der Abfuhr-Schwelle: Block endet
    r = run(cfg, r.state, obs(now + timedelta(minutes=45), wz=21.6, sz=19.6, stove=_burning(72)))
    assert r.state["block_start"] is None
    assert any("Kessel schon heiß" in t for t in r.log)
    # Ziel noch nicht erreicht: heißes Wasser allein beendet nichts
    state = {**engine.empty_state(), "block_start": now.isoformat(), "starts": [now.isoformat()]}
    r = run(cfg, state, obs(now + timedelta(minutes=45), wz=20.6, sz=18.6, stove=_burning(75)))
    assert r.state["block_start"] is not None


# --- Raum mit Personen zu kühl (28.11.2026) ------------------------------------------
# Komfort Mo 06:10: Wohnzimmer 21 (Gewicht 3), Schlafzimmer 19 (Gewicht 1). Ein warmes
# Schlafzimmer darf ein kühles, bewohntes Wohnzimmer nicht "wegrechnen".


def test_cold_room_with_people_starts_stove_although_house_average_is_fine():
    cfg = sample_config(mode="active")
    r = run(cfg, engine.empty_state(), obs(at(16, "06:10"), wz=20.4, sz=21.0, stove=_idle(30.0)))
    assert r.status["house"]["deficit_k"] < cfg["parameters"]["start_below_k"]
    assert ("stove_start",) in r.actions
    assert any("Wohnzimmer 0,6 K unter Ziel" in t for t in r.log)
    need = r.status["stove"]["room_need"]
    assert need["room"] == "wohnzimmer" and need["deficit_k"] == 0.6
    assert need["rooms"] == ["wohnzimmer"] and need["need_k"] == 0.6


def test_cold_room_without_people_does_not_start_stove():
    cfg = sample_config(mode="active")
    o = obs(at(16, "06:10"), wz=20.4, sz=21.0, occupied=False, stove=_idle(30.0))
    r = run(cfg, engine.empty_state(), o)
    assert ("stove_start",) not in r.actions
    assert r.status["stove"]["room_need"] is None


def test_brief_presence_does_not_count():
    """29.11.2026: Melder im Studio 33 s an (Durchgehen) - kein Raumbedarf."""
    cfg = sample_config(mode="active")
    now = at(16, "06:10")
    o = obs(now, wz=20.4, sz=21.0, stove=_idle(30.0))
    o.rooms["wohnzimmer"].occupied_since = now - timedelta(minutes=1)
    r = run(cfg, engine.empty_state(), o)
    assert r.status["stove"]["room_need"] is None
    # wer bleibt, zählt
    o = obs(now, wz=20.4, sz=21.0, stove=_idle(30.0))
    o.rooms["wohnzimmer"].occupied_since = now - timedelta(minutes=6)
    r = run(cfg, engine.empty_state(), o)
    assert ("stove_start",) in r.actions


def test_room_left_recently_no_longer_counts():
    cfg = sample_config(mode="active")
    now = at(16, "06:10")
    o = obs(now, wz=20.4, sz=21.0, empty_since=now - timedelta(minutes=10), stove=_idle(30.0))
    r = run(cfg, engine.empty_state(), o)
    assert r.status["stove"]["room_need"] is None


def test_room_demand_can_be_switched_off():
    cfg = sample_config(mode="active")
    cfg["parameters"]["room_start_below_k"] = 0
    r = run(cfg, engine.empty_state(), obs(at(16, "06:10"), wz=20.4, sz=21.0, stove=_idle(30.0)))
    assert ("stove_start",) not in r.actions


def test_room_demand_only_when_scene_allows_stove():
    cfg = sample_config(mode="active")
    # 23:00 Nacht: nur Frostschutz
    r = run(cfg, engine.empty_state(), obs(at(16, "23:00"), wz=15.5, sz=19.0, stove=_idle(30.0)))
    assert r.status["stove"]["room_need"] is None


def test_cold_room_uses_boiler_heat_when_enough_then_starts_if_room_stays_cold():
    cfg = sample_config(mode="active")
    now = at(16, "06:10")
    # 50 °C: 10 K über der Untergrenze 40 °C, gebraucht 0,6 K x 6 = 3,6 K -> reicht
    r = run(cfg, engine.empty_state(), obs(now, wz=20.4, sz=21.0, stove=_idle(50.0)))
    assert ("stove_start",) not in r.actions
    assert r.status["stove"]["residual"] is True
    assert ("radiator", "climate.heizung_wohnzimmer", 22.0) in r.actions  # 21 + 1
    assert not any(a[0] == "radiator" and a[2] == 20.0 for a in r.actions)  # Schlafzimmer zu
    assert any("das reicht" in t for t in r.log)
    # 15 min später kein Anstieg im Raum: der Ofen startet
    r = run(cfg, r.state, obs(now + timedelta(minutes=15), wz=20.4, sz=21.0, stove=_idle(48.0)))
    assert ("stove_start",) in r.actions
    assert any("reicht nicht" in t for t in r.log)


def test_cold_room_starts_stove_at_once_when_boiler_heat_is_too_little():
    cfg = sample_config(mode="active")
    # 43 °C: nur 3 K nutzbar, gebraucht 3,6 K
    r = run(cfg, engine.empty_state(), obs(at(16, "06:10"), wz=20.4, sz=21.0, stove=_idle(43.0)))
    assert ("stove_start",) in r.actions


def test_boiler_heat_runs_out_starts_stove_without_waiting():
    cfg = sample_config(mode="active")
    now = at(16, "06:10")
    r = run(cfg, engine.empty_state(), obs(now, wz=20.4, sz=21.0, stove=_idle(50.0)))
    assert ("stove_start",) not in r.actions
    r = run(cfg, r.state, obs(now + timedelta(minutes=5), wz=20.4, sz=21.0, stove=_idle(42.0)))
    assert ("stove_start",) in r.actions


def test_residual_heat_factor_is_learned_when_room_warms():
    cfg = sample_config(mode="active")
    now = at(16, "06:10")
    r = run(cfg, engine.empty_state(), obs(now, wz=20.4, sz=21.0, stove=_idle(60.0)))
    assert r.status["stove"]["residual"] is True
    # Raum 0,5 K wärmer, Wasser 5 K kälter: 10 K Kessel je K Raum
    r = run(cfg, r.state, obs(now + timedelta(minutes=10), wz=20.9, sz=21.0, stove=_idle(55.0)))
    assert r.state["room_residual"] is None
    assert r.state["learn"]["values"]["residual_k_per_k"] == 10.0
    assert r.state["learn"]["samples"]["residual_k_per_k"] == 1
    assert any("Restwärme" in t and "Gelernt" in t for t in r.log)


def test_block_continues_while_room_with_people_is_below_target():
    cfg = sample_config(mode="active")
    start = at(16, "06:10")
    r = run(cfg, engine.empty_state(), obs(start, wz=20.4, sz=21.0, stove=_idle(30.0)))
    assert ("stove_start",) in r.actions
    burning = StoveObs(available=True, on=True, burning=True, water_c=60.0)
    # nach 91 min: Haus im Mittel über Ziel (Schlafzimmer warm), Wohnzimmer noch 0,2 K zu kalt
    later = start + timedelta(minutes=91)
    r = run(cfg, r.state, obs(later, wz=20.8, sz=22.0, stove=burning))
    assert r.status["house"]["deficit_k"] <= -cfg["parameters"]["stop_above_k"]
    assert ("stove_stop",) not in r.actions
    # Wohnzimmer hat sein Ziel: jetzt ist das Ziel erreicht
    r = run(cfg, r.state, obs(later + timedelta(minutes=10), wz=21.0, sz=22.0, stove=burning))
    assert ("stove_stop",) in r.actions


def test_too_warm_stop_waits_while_room_with_people_is_cold():
    cfg = sample_config(mode="active")
    start = at(16, "06:10")
    r = run(cfg, engine.empty_state(), obs(start, wz=20.4, sz=21.0, stove=_idle(30.0)))
    burning = StoveObs(available=True, on=True, burning=True, water_c=60.0)
    # Schlafzimmer sehr warm, Haus im Mittel 1,5 K über Ziel, Wohnzimmer aber 0,6 K zu kalt
    r = run(cfg, r.state, obs(start + timedelta(minutes=40), wz=20.4, sz=26.8, stove=burning))
    assert r.status["house"]["deficit_k"] <= -cfg["parameters"]["hard_stop_above_k"]
    assert ("stove_stop",) not in r.actions


def test_room_felt_cold_counts_even_without_people():
    """Rückmeldung "zu kalt" für einen Raum: er braucht Wärme, auch ohne Melder."""
    cfg = sample_config(mode="active")
    now = at(16, "06:10")
    state = {
        **engine.empty_state(),
        "room_boost": {
            "schlafzimmer": {"delta": 1.0, "until": (now + timedelta(hours=1)).isoformat()}
        },
    }
    # Wohnzimmer leer und warm, Schlafzimmer 18,5 bei Ziel 19 + 1
    o = obs(now, wz=22.0, sz=18.5, occupied=False, stove=_idle(30.0))
    r = run(cfg, state, o)
    assert r.status["stove"]["room_need"]["room"] == "schlafzimmer"
    assert ("stove_start",) in r.actions


def test_boiler_heat_is_compared_with_what_all_cold_rooms_need():
    cfg = sample_config(mode="active")
    now = at(16, "06:10")
    state = {
        **engine.empty_state(),
        "room_boost": {
            "schlafzimmer": {"delta": 1.0, "until": (now + timedelta(hours=1)).isoformat()}
        },
    }
    # Wohnzimmer 0,6 K + Schlafzimmer 1,5 K = 2,1 K x 6 = 12,6 K; 50 °C gibt nur 10 K
    r = run(cfg, state, obs(now, wz=20.4, sz=18.5, stove=_idle(50.0)))
    assert r.status["stove"]["room_need"]["need_k"] == 2.1
    assert ("stove_start",) in r.actions
    # 55 °C gibt 15 K: reicht für beide, beide Heizkörper auf, Ofen bleibt aus
    state = {**engine.empty_state(), "room_boost": state["room_boost"]}
    r = run(cfg, state, obs(now, wz=20.4, sz=18.5, stove=_idle(55.0)))
    assert ("stove_start",) not in r.actions
    assert ("radiator", "climate.heizung_wohnzimmer", 22.0) in r.actions
    assert ("radiator", "climate.heizung_schlafzimmer", 21.0) in r.actions


def test_block_steers_heat_away_from_rooms_already_warm():
    cfg = sample_config(mode="active")
    # Wohnzimmer kalt, Schlafzimmer schon 2 K über Ziel: dort kein Zuschlag
    r = run(cfg, engine.empty_state(), obs(at(16, "06:10"), wz=20.0, sz=21.0, stove=_idle(30.0)))
    assert ("stove_start",) in r.actions
    assert ("radiator", "climate.heizung_wohnzimmer", 22.0) in r.actions
    assert ("radiator", "climate.heizung_schlafzimmer", 19.0) in r.actions


def test_cold_checks_boiler_heat_against_whole_house_need_first():
    cfg = sample_config(mode="active")
    now = at(16, "06:10")
    state = {**engine.empty_state(), "warmup": _cold(now)}
    # Ziele 22 / 20: Bedarf 2 + 1,5 = 3,5 K x 6 = 21 K; 50 °C gibt nur 10 K -> gleich Ofen
    r = run(cfg, state, obs(now, wz=20.0, sz=18.5, stove=_idle(50.0)))
    assert ("stove_start",) in r.actions


def test_house_too_cold_uses_boiler_heat_first_when_enough():
    cfg = sample_config(mode="active")
    now = at(16, "06:10")
    # Haus im Mittel 0,9 K zu kalt: Bedarf 1 + 0,5 = 1,5 K x 6 = 9 K; 52 °C gibt 12 K
    r = run(cfg, engine.empty_state(), obs(now, wz=20.0, sz=18.5, stove=_idle(52.0)))
    assert r.status["house"]["deficit_k"] >= cfg["parameters"]["start_below_k"]
    assert ("stove_start",) not in r.actions
    assert r.status["stove"]["residual"] is True
    assert "Restwärme" in r.status["stove"]["reason"]
    # Kessel abgekühlt: jetzt der Ofen
    r = run(cfg, r.state, obs(now + timedelta(minutes=10), wz=20.1, sz=18.6, stove=_idle(45.0)))
    assert ("stove_start",) in r.actions


# --- 0.16.1: nur Haupträume starten allein, Block wartet nicht ewig (29.11.2026) ----------


def test_side_room_with_people_does_not_start_stove_alone():
    cfg = sample_config(mode="active")
    now = at(16, "06:10")
    # Schlafzimmer (Wichtigkeit 1) besetzt und 1 K zu kalt, Wohnzimmer leer und warm
    rooms = {
        "wohnzimmer": RoomObs(temperature=22.5, occupied=False),
        "schlafzimmer": RoomObs(temperature=18.0, occupied=True),
    }
    o = Observation(now=now, rooms=rooms, stove=_idle(30.0))
    r = run(cfg, engine.empty_state(), o)
    assert r.status["stove"]["room_need"] is None
    assert ("stove_start",) not in r.actions


def test_block_stops_when_house_well_over_target_even_if_room_still_below():
    cfg = sample_config(mode="active")
    start = at(16, "06:10")
    r = run(cfg, engine.empty_state(), obs(start, wz=20.4, sz=21.0, stove=_idle(30.0)))
    assert ("stove_start",) in r.actions
    burning = StoveObs(available=True, on=True, burning=True, water_c=60.0)
    # nach 91 min: Wohnzimmer noch 0,2 K zu kalt, Haus im Mittel aber über 1 K über Ziel
    r = run(cfg, r.state, obs(start + timedelta(minutes=91), wz=20.8, sz=24.0, stove=burning))
    assert r.status["house"]["deficit_k"] <= -1.0
    assert ("stove_stop",) in r.actions


# --- Nicht überheizen (Besitzer 01.01.2027) -----------------------------------------


def test_warmup_does_not_start_when_house_already_warm():
    """22:13 "Haus aufheizen" bei 0,7 K über Ziel: kein Start, später doch, wenn es kühler wird."""
    cfg = sample_config(mode="active")
    now = at(16, "12:00")
    state = {**engine.empty_state(), "warmup": _warmup(now)}
    r = run(cfg, state, obs(now, wz=23.0, sz=21.0, stove=_idle(47.0)))
    assert ("stove_start",) not in r.actions
    assert r.state["block_start"] is None
    assert any("schon warm genug" in t for t in r.log)
    assert r.activity and "schon warm genug" in r.activity[0]
    # nächste Runde: nicht noch einmal melden
    r = run(cfg, r.state, obs(now + timedelta(minutes=1), wz=23.0, sz=21.0, stove=_idle(47.0)))
    assert not any("schon warm genug" in t for t in r.log)
    # wird es kühler als das Aufheiz-Ziel, startet der Ofen noch
    r = run(cfg, r.state, obs(now + timedelta(minutes=30), wz=20.8, sz=18.8, stove=_idle(40.0)))
    assert ("stove_start",) in r.actions


def test_warmup_block_ends_when_target_reached_and_water_hot():
    cfg = sample_config(mode="active")
    cfg["parameters"]["hard_stop_above_k"] = 0
    now = at(16, "18:00")
    state = {**engine.empty_state(), "warmup": _warmup(now, minutes=120)}
    r = run(cfg, state, obs(now, wz=21.0, sz=19.0, stove=_idle(30.0)))
    assert ("stove_start",) in r.actions
    r = run(cfg, r.state, obs(now + timedelta(minutes=35), wz=22.6, sz=20.6, stove=_burning(80)))
    assert r.state["block_start"] is None
    assert ("stove_stop",) in r.actions


def test_overheat_opens_radiators_above_actual_temperature():
    cfg = sample_config(mode="active")
    start = at(16, "07:00")
    state = {
        **engine.empty_state(),
        "block_start": start.isoformat(),
        "starts": [start.isoformat()],
    }
    r = run(cfg, state, obs(start + timedelta(minutes=10), wz=27.3, sz=24.8, stove=_burning(91.0)))
    sets = {a[1]: a[2] for a in r.actions if a[0] == "radiator"}
    assert sets and all(v >= 26.0 for v in sets.values())
    assert max(sets.values()) == 28.5  # 27,3 + 1 K, auf 0,5 gerundet
    assert max(sets.values()) <= 30.0


def test_cold_heats_above_normal_target_and_ends_at_raised_target():
    """18:19-Fall: über dem normalen, aber 0,6 K unter dem angehobenen Ziel: heizt und endet."""
    cfg = sample_config(mode="active")
    cfg["parameters"]["hard_stop_above_k"] = 0
    now = at(16, "18:19")  # Komfort 21 / 19, beim Aufheizen 1 K mehr
    state = {**engine.empty_state(), "warmup": _cold(now, minutes=120)}
    r = run(cfg, state, obs(now, wz=21.4, sz=19.4, stove=_idle(30.0)))
    assert ("stove_start",) in r.actions
    r = run(cfg, r.state, obs(now + timedelta(minutes=35), wz=22.4, sz=20.4, stove=_burning(80)))
    assert r.state["block_start"] is None
    assert ("stove_stop",) in r.actions
