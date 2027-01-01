"""Regel-Logik der Wärmeregie (ohne Home Assistant, vollständig testbar).

Eingabe: Einstellungen, gespeicherter Laufzustand, Beobachtungen (Messwerte).
Ausgabe: Entscheidung (Status für Oberfläche), Aktionen, neuer Laufzustand.

Grundidee: wenige lange Heizblöcke. Ein Block startet nur, wenn das Haus
spürbar zu kalt ist, läuft mindestens min_burn_min und endet, wenn das Ziel
erreicht ist. Danach mindestens min_pause_min Pause.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from . import fuzzy, learning
from .const import (
    COLD_RESIDUAL_CHECK_MIN,
    COLD_RESIDUAL_RISE_K,
    HOT_WATER_C,
    MIN_RADIATOR_STEP_K,
    MODE_ACTIVE,
    OVERHEAT_C,
    OVERHEAT_CLEAR_C,
    OVERHEAT_RADIATOR_C,
    OVERHEAT_RADIATOR_MAX_C,
    OVERHEAT_RADIATOR_OVER_K,
    PARAMETER_LIMITS,
    REIGNITE_RESEND_MIN,
    REIGNITE_WINDOW_MIN,
    ROOM_TARGET_LIMITS,
    START_CONFIRM_MIN,
    STOVE_ALLOW,
    STOVE_DENY,
    STOVE_FROST_ONLY,
    WEEKDAYS,
)

PRESENCE_SETBACK_K = 1.5  # leerer Raum: so viel kühler
# Raumbedarf (0.16.1, 29.11.2026: Start nur für Studio und Bad heizte das Haus 1,9 K über
# Ziel): allein starten dürfen nur Haupträume (Wichtigkeit ab ROOM_DEMAND_MIN_IMPORTANCE)
# und Räume mit Rückmeldung "zu kalt"; ein Block wartet nicht mehr auf den letzten Raum,
# wenn das Haus im Mittel schon ROOM_HOLD_MAX_OVER_K über Ziel ist
ROOM_DEMAND_MIN_IMPORTANCE = 2
ROOM_HOLD_MAX_OVER_K = 1.0
# ... und nur, wenn jemand schon so lange im Raum ist: am 29.11. reichte ein Melder, der
# 33 s anschlug (Durchgehen), damit das Studio 45 min als bewohnt galt
ROOM_DEMAND_MIN_STAY_MIN = 5
DUMP_MAX_OVER_K = 2.0  # Wärmeabfuhr dreht einen Raum, der so viel über Ziel ist, nicht weiter auf


@dataclass
class RoomObs:
    """Messwerte eines Raums."""

    temperature: float | None = None
    sensors_missing: int = 0
    open_since: datetime | None = None  # seit wann (irgend)eine Öffnung offen ist
    open_entity: str | None = None
    open_name: str | None = None
    closed_at: datetime | None = None  # wann zuletzt alles wieder zu war
    last_open_minutes: float = 0.0  # wie lange es davor offen war
    occupied: bool | None = None  # None = keine Melder
    empty_since: datetime | None = None
    occupied_since: datetime | None = None  # seit wann jemand da ist (None = unbekannt)
    humidity: float | None = None  # höchste Luftfeuchte im Raum (%)
    ventilating: bool = False  # Fenster offen wegen hoher Feuchte: noch nicht melden
    alert_from: datetime | None = None  # Feuchte wieder unten: Meldung zählt ab hier


@dataclass
class StoveObs:
    """Zustand des Ofens."""

    available: bool = False
    on: bool = False  # eingeschaltet (hvac_mode != off)
    burning: bool = False  # brennt gerade (hvac_action heating)
    error: bool = False  # Störung gemeldet
    eco_on: bool | None = None  # Eco des Ofens (None = nicht zugeordnet)
    has_power: bool = False  # Leistungsstufe zugeordnet
    water_c: float | None = None
    ignitions: int | None = None


@dataclass
class Observation:
    """Alles, was die Regel zum Zeitpunkt now weiß."""

    now: datetime
    rooms: dict[str, RoomObs] = field(default_factory=dict)
    stove: StoveObs = field(default_factory=StoveObs)
    workday: bool | None = None
    outdoor_c: float | None = None
    chrono_on: bool | None = None
    # Wirkung der Regeln des Besitzers (rules.evaluate): Szene, Ziel-Verschiebung, Vorlauf
    rule_scene: str | None = None
    rule_delta_k: float = 0.0
    rule_lead_min: int = 0


@dataclass
class Result:
    """Ergebnis einer Auswertung."""

    status: dict[str, Any]
    # ("stove_start",), ("stove_stop",), ("stove_power", stufe), ("chrono_off",),
    # ("eco_off",), ("radiator", entity, sollwert)
    actions: list[tuple]
    state: dict[str, Any]
    log: list[str]
    notices: list[str] = field(default_factory=list)  # Nachrichten aufs Handy (Art too_warm)
    # Was die Heizung gerade tut, in ganzen Sätzen für das Handy (Art activity)
    activity: list[str] = field(default_factory=list)


def empty_state() -> dict[str, Any]:
    """Laufzustand beim allerersten Start."""
    return {
        "override": None,  # {"scene": id, "until": iso}
        "pause_until": None,
        "boost": None,  # {"delta": k, "until": iso}
        "room_boost": {},  # je Raum-ID {"delta": k, "until": iso} (Rückmeldung zu kalt/zu warm)
        "block_start": None,
        "block_warmup": False,  # Block wurde wegen Aufheizen / "Mir ist kalt" gestartet
        "last_stop": None,
        "starts": [],  # iso-Zeitpunkte der Starts (letzte 2 Tage)
        "radiators": {},  # zuletzt gesetzter Sollwert je Heizkörper
        "power": None,  # zuletzt gesetzte Leistungsstufe
        # Aufheizen: {"start_at", "until", "arrive", "started"}
        "warmup": None,
        # Raum mit Personen zu kühl: erst Restwärme über seine Heizkörper, dann Ofen
        "room_residual": None,
        "prepare_since": None,  # sanfter Start: seit wann die Heizkörper vorlaufen
        "start_cmd": None,  # eigener Startbefehl, noch nicht vom Ofen bestätigt
        "self_off_since": None,  # Ofen hat im Block selbst abgeschaltet (Wasser heiß)
        "reignite_stop": None,  # Ofen hat ohne Bedarf selbst gezündet: letzter Aus-Befehl
        # Block endete, während der Ofen wegen heißem Wasser selbst abgeschaltet hatte:
        # er zündet nach dem Abkühlen womöglich von selbst wieder (Zeitpunkt des Blockendes)
        "reignite_watch": None,
        "reignitions": [],  # iso-Zeitpunkte der Selbstzündungen (letzte 2 Tage)
        "block_manual": False,  # laufender Block stammt von einem Start von Hand
        "overheat_since": None,  # Kesselschutz aktiv (Wasser zu heiß)
        "overheat_stop": None,  # Kesselschutz: letzter Aus-Befehl
        "dump_active": False,  # Wärmeabfuhr läuft (Heizkörper als Puffer)
        "learn": learning.empty(),  # gelerntes Zusammenspiel Kessel/Heizkörper
    }


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _fmt_c(value: float | None) -> str:
    return "?" if value is None else f"{value:.0f}"


def _unwanted_ignition(
    state: dict,
    now: datetime,
    p: dict,
    house_deficit,
    warmup_active: bool,
    frost_need: bool,
    room_need: bool = False,
) -> bool:
    """Ofen brennt ohne Block: von selbst gezündet statt von Hand eingeschaltet?

    Gilt, wenn von Hand pausiert ist, oder wenn die Regel den letzten Block erst vor
    kurzem beendet hat und kein Wärmebedarf besteht (kein Aufheizen, kein Frostschutz).
    """
    pause = _dt(state.get("pause_until"))
    if pause is not None and pause > now:
        return True
    last_stop = _dt(state.get("last_stop"))
    if last_stop is None or now - last_stop >= timedelta(minutes=REIGNITE_WINDOW_MIN):
        return False
    if warmup_active or frost_need or room_need:
        return False
    return house_deficit is not None and house_deficit < p["start_below_k"]


def _reignite_expected(state: dict, now: datetime) -> bool:
    """Endete der letzte Block während einer Selbstabschaltung (Wasser heiß)?

    Dann ist ein Einschalten in den nächsten REIGNITE_WINDOW_MIN kein Start von Hand,
    sondern der Ofen, der nach dem Abkühlen von selbst weitermacht.
    """
    watch = _dt(state.get("reignite_watch"))
    return watch is not None and now - watch < timedelta(minutes=REIGNITE_WINDOW_MIN)


def _fmt_k(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def _clamp_target(value: float) -> float:
    lo, hi = ROOM_TARGET_LIMITS
    return max(lo, min(hi, round(value * 2) / 2))


# --- Tagesart und Szene --------------------------------------------------------


def day_type_for(config: dict, day: datetime, workday: bool | None) -> tuple[dict, str]:
    """Tagesart für einen Tag und kurze Begründung."""
    weekday = day.weekday()
    key = WEEKDAYS[weekday]
    names = (
        "Montag",
        "Dienstag",
        "Mittwoch",
        "Donnerstag",
        "Freitag",
        "Samstag",
        "Sonntag",
    )
    reason = names[weekday]
    if workday is False and weekday < 5:
        key = "holiday"
        reason = f"{names[weekday]}, Feiertag"
    dt_id = config["week"][key]
    day_type = next(d for d in config["day_types"] if d["id"] == dt_id)
    return day_type, reason


def scene_at(config: dict, now: datetime, workday: bool | None) -> tuple[str, str | None]:
    """Szene laut Zeitplan und Uhrzeit des nächsten Wechsels (HH:MM)."""
    day_type, _ = day_type_for(config, now, workday)
    hhmm = now.strftime("%H:%M")
    slots = day_type["slots"]
    current = None
    next_change = None
    for slot in slots:
        if slot["start"] <= hhmm:
            current = slot["scene"]
        elif next_change is None:
            next_change = slot["start"]
    if current is None:
        # vor dem ersten Abschnitt: letzter Abschnitt des Vortags gilt weiter
        yesterday, _ = day_type_for(config, now - timedelta(days=1), None)
        current = yesterday["slots"][-1]["scene"]
    if next_change is None:
        tomorrow, _ = day_type_for(config, now + timedelta(days=1), None)
        next_change = tomorrow["slots"][0]["start"]
    return current, next_change


# --- Auswertung ---------------------------------------------------------------


def evaluate(config: dict, state: dict, obs: Observation) -> Result:
    """Eine Auswertung: was soll jetzt passieren?"""
    now = obs.now
    p = config["parameters"]
    state = {**empty_state(), **state}
    log: list[str] = []
    notices: list[str] = []
    activity: list[str] = []
    actions: list[tuple] = []
    active = config["mode"] == MODE_ACTIVE

    # Abgelaufene Übersteuerungen entfernen
    if state["override"] and _dt(state["override"]["until"]) <= now:
        state["override"] = None
        log.append("Übersteuerung abgelaufen, wieder nach Zeitplan")
    if state["pause_until"] and _dt(state["pause_until"]) <= now:
        state["pause_until"] = None
    if state["boost"] and _dt(state["boost"]["until"]) <= now:
        state["boost"] = None
    state["room_boost"] = {
        rid: b for rid, b in (state.get("room_boost") or {}).items() if _dt(b["until"]) > now
    }
    cutoff = now - timedelta(days=2)
    state["starts"] = [s for s in state["starts"] if _dt(s) > cutoff]

    # Tagesart und Szene
    day_type, day_reason = day_type_for(config, now, obs.workday)
    sched_scene, next_change = scene_at(config, now, obs.workday)
    scenes = {s["id"]: s for s in config["scenes"]}
    if state["override"] and state["override"]["scene"] in scenes:
        scene_id, source, until = (
            state["override"]["scene"],
            "override",
            state["override"]["until"],
        )
    elif obs.rule_scene in scenes:
        # Regel des Besitzers (z. B. niemand zu Hause); eine Auswahl von Hand geht vor
        scene_id, source, until = obs.rule_scene, "rule", None
    else:
        scene_id, source, until = sched_scene, "schedule", None
        if obs.rule_lead_min > 0:
            # Vorlauf: den nächsten wärmeren Abschnitt des Zeitplans früher beginnen
            ahead, _ = scene_at(config, now + timedelta(minutes=obs.rule_lead_min), obs.workday)
            if scenes[ahead]["default_target"] > scenes[scene_id]["default_target"]:
                scene_id, source = ahead, "lead"
    scene = scenes[scene_id]
    policy = scene["stove"]
    boost = (state["boost"]["delta"] if state["boost"] else 0.0) + obs.rule_delta_k

    # Aufheizen: Ofen darf (einmal) starten, auch wenn es warm genug ist;
    # Ziele der Aufheiz-Szene plus warmup_extra_k
    warmup = state["warmup"]
    if warmup and _dt(warmup["until"]) <= now:
        state["warmup"] = warmup = None
        log.append("Aufheizen beendet, wieder nach Zeitplan")
    warmup_active = bool(warmup) and _dt(warmup["start_at"]) <= now
    target_scene = scene
    if warmup_active:
        if not warmup.get("announced"):
            warmup["announced"] = True
            if not warmup.get("cold"):  # "Mir ist kalt" steht schon im Protokoll
                log.append("Aufheizen beginnt")
        target_scene = scenes.get(config.get("warmup_scene") or "") or next(
            (s for s in config["scenes"] if s["stove"] == STOVE_ALLOW), scene
        )
        policy = STOVE_ALLOW
        boost += p["warmup_extra_k"]

    # Räume
    room_status = []
    weighted_sum = 0.0
    weight_total = 0.0
    normal_sum = 0.0  # Abweichung vom normalen Ziel der laufenden Szene, ohne Aufheiz-Zuschlag
    frost_need = False
    floor = p["night_floor_c"] if policy == STOVE_FROST_ONLY else p["frost_c"]
    alerts = []
    long_opening = False
    temp_sum = target_sum = temp_weight = 0.0
    # Räume, in denen gerade jemand ist (oder vor kurzem war), mit ihrer Abweichung vom Ziel:
    # der Durchschnitt des Hauses darf ein kaltes Wohnzimmer nicht wegrechnen (28.11.2026)
    lived: list[dict] = []
    house_need = 0.0  # Summe der Abweichungen aller Räume unter Ziel (K), für die Restwärme
    below: list[dict] = []  # alle Räume unter Ziel (nicht offen)
    for room in config["rooms"]:
        ro = obs.rooms.get(room["id"], RoomObs())
        target = room["targets"].get(target_scene["id"], target_scene["default_target"])
        if (
            not warmup_active  # beim Aufheizen ist noch niemand da
            and ro.occupied is False
            and ro.empty_since
            and (now - ro.empty_since >= timedelta(minutes=p["presence_empty_min"]))
        ):
            target = max(target - PRESENCE_SETBACK_K, p["frost_c"])
        room_boost = state["room_boost"].get(room["id"])
        target = _clamp_target(target + boost + (room_boost["delta"] if room_boost else 0.0))

        open_min = (now - ro.open_since).total_seconds() / 60 if ro.open_since else 0.0
        has_presence = bool(room["presence"])
        grace = p["opening_grace_min"]
        alert_after = p["opening_stop_min"]
        if has_presence and ro.occupied is False:
            # Öffnung in leerem Raum (z. B. Hund stößt Tür auf): früher reagieren
            grace = min(grace, p["opening_empty_room_min"])
            alert_after = min(alert_after, max(p["opening_empty_room_min"], 1))
        is_open = ro.open_since is not None and open_min >= grace
        # Lüften wegen Feuchte: keine Meldung; danach zählt die Zeit ab "wieder trocken"
        alert_min = open_min
        if ro.open_since is not None and ro.alert_from and ro.alert_from > ro.open_since:
            alert_min = (now - ro.alert_from).total_seconds() / 60
        if ro.open_since is not None and not ro.ventilating and alert_min >= alert_after:
            alerts.append(
                {
                    "kind": "opening",
                    "room": room["id"],
                    "entity": ro.open_entity,
                    "minutes": int(alert_min),
                    "message": (
                        f"{ro.open_name or 'Öffnung'} ({room['name']}) "
                        f"seit {int(open_min)} min offen"
                    ),
                }
            )
        if ro.open_since is not None and open_min >= p["opening_stop_min"]:
            long_opening = True

        # Nach dem Lüften: Raum eine Weile nicht für den Ofenstart zählen,
        # die Luft erwärmt sich schnell wieder (Fühler beim Fenster misst zu kalt)
        recover_until = None
        if (
            ro.open_since is None
            and ro.closed_at is not None
            and ro.last_open_minutes >= grace
            and p["opening_recovery_min"] > 0
        ):
            until = ro.closed_at + timedelta(minutes=p["opening_recovery_min"])
            if now < until:
                recover_until = until
        deficit = None
        if ro.temperature is not None:
            deficit = round(target - ro.temperature, 2)
            if ro.temperature < floor:
                frost_need = True
            if not is_open and recover_until is None:
                weighted_sum += room["importance"] * deficit
                normal_target = room["targets"].get(scene["id"], scene["default_target"])
                normal_target = _clamp_target(
                    normal_target + boost - (p["warmup_extra_k"] if warmup_active else 0.0)
                )
                normal_sum += room["importance"] * (normal_target - ro.temperature)
                weight_total += room["importance"]
            temp_sum += room["importance"] * ro.temperature
            target_sum += room["importance"] * target
            temp_weight += room["importance"]
            staying = bool(ro.occupied) and (
                ro.occupied_since is None
                or now - ro.occupied_since >= timedelta(minutes=ROOM_DEMAND_MIN_STAY_MIN)
            )
            # "zu kalt" für diesen Raum gemeldet: zählt wie ein Raum mit Personen
            felt = bool(room_boost and room_boost["delta"] > 0)
            if not is_open and recover_until is None:
                house_need += max(0.0, deficit)
                if deficit > 0:
                    below.append({"id": room["id"], "temp": ro.temperature})
                main_room = room["importance"] >= ROOM_DEMAND_MIN_IMPORTANCE
                if (staying and main_room) or felt:
                    lived.append(
                        {
                            "id": room["id"],
                            "name": room["name"],
                            "deficit": deficit,
                            "temp": ro.temperature,
                        }
                    )
        room_status.append(
            {
                "id": room["id"],
                "name": room["name"],
                "temperature": ro.temperature,
                "target": target,
                "deficit_k": deficit,
                "radiator_setpoint": None,  # unten ergänzt
                "open": is_open,
                "open_minutes": int(open_min),
                "recover_until": recover_until.isoformat() if recover_until else None,
                "occupied": ro.occupied,
                "sensors_missing": ro.sensors_missing,
                "humidity": ro.humidity,
                "ventilating": bool(ro.ventilating and ro.open_since is not None),
            }
        )
    house_deficit = round(weighted_sum / weight_total, 2) if weight_total else None
    normal_deficit = round(normal_sum / weight_total, 2) if weight_total else None
    room_k = p.get("room_start_below_k", 0) or 0
    # bewohnte (oder als kalt gemeldete) Räume, die so weit unter Ziel sind, dass sie Wärme
    # brauchen; cold_room = der kälteste, need_k = was alle zusammen brauchen
    needy: list[dict] = []
    if room_k and policy == STOVE_ALLOW:
        needy = sorted((r for r in lived if r["deficit"] >= room_k), key=lambda r: -r["deficit"])
    cold_room = needy[0] if needy else None
    need_k = round(sum(r["deficit"] for r in needy), 2)
    # bewohnte Räume noch unter Ziel: ein Block endet noch nicht als "Ziel erreicht"
    lived_below = (
        bool(room_k)
        and any(r["deficit"] > 0 for r in lived)
        and not (house_deficit is not None and house_deficit <= -ROOM_HOLD_MAX_OVER_K)
    )

    # Kesselschutz: Wasser zu heiß, Wärme kann nicht weg
    water = obs.stove.water_c
    overheat_since = _dt(state.get("overheat_since"))
    if water is not None and water >= OVERHEAT_C and overheat_since is None:
        overheat_since = now
        state["overheat_since"] = now.isoformat()
        log.append(
            f"Kesselschutz: Wasser {_fmt_c(water)} °C, Ofen bleibt aus und alle "
            f"Heizkörper öffnen, bis es unter {_fmt_c(OVERHEAT_CLEAR_C)} °C ist"
        )
    elif water is not None and water <= OVERHEAT_CLEAR_C and overheat_since is not None:
        overheat_since = None
        state["overheat_since"] = None
        log.append(f"Kesselschutz beendet: Wasser {_fmt_c(water)} °C")
    if water is None and overheat_since and now - overheat_since >= timedelta(minutes=120):
        overheat_since = None  # Fühler weg: nicht ewig alle Heizkörper offen lassen
        state["overheat_since"] = None
        log.append("Kesselschutz beendet: Wassertemperatur seit 2 Stunden unbekannt")
    overheat = overheat_since is not None
    if overheat and obs.stove.on and active:
        last = _dt(state.get("overheat_stop"))
        if last is None or now - last >= timedelta(minutes=REIGNITE_RESEND_MIN):
            state["overheat_stop"] = now.isoformat()
            if state["block_start"] is None:
                actions.append(("stove_stop",))
    if not obs.stove.on:
        state["overheat_stop"] = None

    # Wärmeabfuhr ohne Puffer: unscharf, je heißer der Kessel, desto weiter die Heizkörper
    learn = state["learn"] = learning.ensure(state.get("learn"))
    stove_cfg = config["stove"]
    dump_start = p["dump_start_c"]
    if stove_cfg.get("dump_learn", True):
        dump_start = learning.effective_start(
            learn, p["dump_start_c"], PARAMETER_LIMITS["dump_start_c"][0], OVERHEAT_C
        )
    dump_level = 0.0
    if not stove_cfg.get("has_buffer"):
        dump_level = fuzzy.mu_hot(
            water, dump_start, p["dump_ramp_low_k"], p["dump_ramp_high_k"], p["dump_end_c"]
        )
    dump_active = bool(state.get("dump_active"))
    if not dump_active and dump_level > 0:
        dump_active = True
        log.append(f"Wärmeabfuhr: Wasser {_fmt_c(water)} °C, Heizkörper öffnen weiter")
    elif dump_active and (stove_cfg.get("has_buffer") or water is None or water <= p["dump_end_c"]):
        dump_active = False
        dump_level = 0.0
        log.append(
            "Wärmeabfuhr beendet" + (f": Wasser {_fmt_c(water)} °C" if water is not None else "")
        )
    state["dump_active"] = dump_active
    learning.track_dump(learn, now, dump_active, water)

    # Haus deutlich über Ziel: kein Block soll weiterlaufen, auch kein von Hand gestarteter
    hard = p["hard_stop_above_k"]
    too_warm = (
        bool(hard) and house_deficit is not None and house_deficit <= -hard and cold_room is None
    )

    # Ofen: externe Änderungen übernehmen (nur aktiv, im Schatten ist alles gedacht)
    in_block = state["block_start"] is not None
    start_cmd = _dt(state["start_cmd"])
    confirming = start_cmd is not None and now - start_cmd < timedelta(minutes=START_CONFIRM_MIN)
    if obs.stove.on or not confirming:
        state["start_cmd"] = None
    self_off_since = _dt(state["self_off_since"])
    if active and obs.stove.available:
        hot = obs.stove.water_c is not None and obs.stove.water_c >= HOT_WATER_C
        if in_block and not obs.stove.on and confirming:
            pass  # eigener Start, der Ofen meldet sich gleich als "an"
        elif in_block and not obs.stove.on:
            wait = timedelta(minutes=p["self_off_wait_min"])
            if self_off_since is None and hot and not obs.stove.error and wait:
                # Ohne Puffer wird das Wasser schnell heiß, der Ofen schaltet selbst
                # ab und zündet nach dem Abkühlen wieder: das ist kein Ende des Blocks
                state["self_off_since"] = now.isoformat()
                self_off_since = now
                log.append("Ofen hat selbst abgeschaltet (Wasser heiß), Heizblock wartet")
            elif self_off_since is None or now - self_off_since >= wait or obs.stove.error:
                state["block_start"] = None
                state["block_manual"] = False
                state["last_stop"] = (self_off_since or now).isoformat()
                in_block = False
                if self_off_since is not None or hot:
                    # 20.11.2026: Der Ofen hat wegen heißem Wasser selbst abgeschaltet und
                    # bleibt dabei innerlich "ein": er zündet nach dem Abkühlen wieder.
                    # Der Block ist vorbei, also ausdrücklich ausschalten und aufpassen.
                    state["reignite_watch"] = now.isoformat()
                    actions.append(("stove_stop",))
                    log.append(
                        "Ofen hat selbst abgeschaltet und nicht wieder gezündet, Heizblock "
                        "beendet, Wärmeregie schaltet ihn ganz aus"
                    )
                else:
                    log.append("Ofen ist aus (von Hand oder vom Ofen selbst), Heizblock beendet")
                    activity.append(
                        "Der Ofen ist ausgegangen (von Hand oder von selbst). "
                        "Die Wärmeregie startet ihn wieder, wenn es zu kühl wird."
                    )
                state["self_off_since"] = self_off_since = None
        elif in_block and obs.stove.on and self_off_since is not None:
            state["self_off_since"] = self_off_since = None
            log.append("Ofen hat wieder gezündet, Heizblock läuft weiter")
        elif not in_block and obs.stove.on and overheat:
            pass  # Kesselschutz schaltet ihn oben aus, kein Handstart
        elif (
            not in_block
            and obs.stove.on
            and not obs.stove.error
            and _unwanted_ignition(
                state, now, p, house_deficit, warmup_active, frost_need, cold_room is not None
            )
        ):
            # 20.11.2026: Hydro-Ofen zündet nach dem Abkühlen von selbst wieder, obwohl die
            # Regel den Block beendet hat. Nicht als Handstart übernehmen (das hielt ihn
            # mindestens min_burn_min am Brennen), sondern wieder ausschalten.
            last = _dt(state.get("reignite_stop"))
            if last is None:
                state["reignitions"].append(now.isoformat())  # je Selbstzündung einmal
                activity.append(
                    "Der Ofen wollte von selbst wieder anlaufen. Im Haus ist es warm genug, "
                    "deshalb hat ihn die Wärmeregie gleich wieder ausgeschaltet."
                )
            if last is None or now - last >= timedelta(minutes=REIGNITE_RESEND_MIN):
                state["reignite_stop"] = now.isoformat()
                actions.append(("stove_stop",))
                log.append(
                    "Ofen hat von selbst neu gezündet, kein Bedarf, ausgeschaltet"
                    if last is None
                    else "Ofen ist nach der Selbstzündung noch an, Aus-Befehl wiederholt"
                )
        elif (
            not in_block
            and obs.stove.on
            and not obs.stove.error
            and too_warm
            and not warmup_active
            and not frost_need
        ):
            # Start von Hand, das Haus ist aber schon deutlich zu warm: nicht übernehmen
            last = _dt(state.get("reignite_stop"))
            if last is None or now - last >= timedelta(minutes=REIGNITE_RESEND_MIN):
                state["reignite_stop"] = now.isoformat()
                actions.append(("stove_stop",))
                if last is None:
                    text = (
                        f"Ofen wurde eingeschaltet, das Haus ist aber schon "
                        f"{_fmt_k(-house_deficit)} K über Ziel: Wärmeregie schaltet ihn aus"
                    )
                    log.append(text)
                    notices.append(text + ". Wenn dir kalt ist: „Haus aufheizen“ verwenden.")
        elif not in_block and obs.stove.on and not obs.stove.error:
            # Bei Störung nicht übernehmen: sonst Schleife aus „von Hand ein“ und
            # „Block beendet: Störung“ mit einem Aus-Befehl je Runde (19.11.2026)
            state["block_start"] = now.isoformat()
            state["starts"].append(now.isoformat())
            in_block = True
            state["block_manual"] = True
            if _reignite_expected(state, now):
                # kein Start von Hand: der Ofen macht nach der Selbstabschaltung weiter
                state["reignitions"].append(now.isoformat())
                log.append(
                    "Ofen hat von selbst neu gezündet (nach Selbstabschaltung), es besteht "
                    "Wärmebedarf, Wärmeregie übernimmt den Block"
                )
            else:
                log.append("Ofen wurde von Hand eingeschaltet, Wärmeregie übernimmt den Block")
                activity.append(
                    "Der Ofen wurde von Hand eingeschaltet. Die Wärmeregie lässt ihn laufen "
                    "und schaltet ihn aus, sobald es warm genug ist."
                )
            state["reignite_watch"] = None

    if not obs.stove.on:
        state["reignite_stop"] = None

    starts_today = sum(1 for s in state["starts"] if _dt(s).date() == now.date())
    state["reignitions"] = [s for s in state["reignitions"] if now - _dt(s) < timedelta(days=2)]
    reignitions_today = sum(1 for s in state["reignitions"] if _dt(s).date() == now.date())
    last_stop = _dt(state["last_stop"])
    pause_end = last_stop + timedelta(minutes=p["min_pause_min"]) if last_stop else None
    manual_pause = _dt(state["pause_until"])
    soft = timedelta(minutes=p["soft_start_min"])
    action = "keep"
    deficit_txt = (
        f"Wohnräume {_fmt_k(abs(house_deficit))} K {'unter' if house_deficit > 0 else 'über'} Ziel"
        if house_deficit is not None
        else "keine Raumtemperatur bekannt"
    )
    room_txt = (
        ", ".join(f"{r['name']} {_fmt_k(r['deficit'])} K" for r in needy) + " unter Ziel"
        if needy
        else ""
    )

    residual_open = False  # "Mir ist kalt": Heizkörper offen, Ofen aus (Restwärme)
    # Räume mit Personen zu kühl: nur ihre Heizkörper offen, Ofen aus (Restwärme im Kessel)
    room_residual_ids: set[str] = set()
    if in_block:
        block_start = _dt(state["block_start"])
        elapsed = (now - block_start).total_seconds() / 60
        reached = (house_deficit is None or house_deficit <= -p["stop_above_k"]) and not lived_below
        stop_reason = None
        if obs.stove.error:
            stop_reason = "Ofen meldet eine Störung"
        elif overheat:
            stop_reason = f"Kesselschutz, Wasser {_fmt_c(water)} °C"
        elif policy == STOVE_DENY:
            stop_reason = f"Szene „{scene['name']}“: Ofen aus"
        elif manual_pause and manual_pause > now:
            stop_reason = "Ofen von Hand pausiert"
        elif elapsed >= p["max_burn_min"]:
            stop_reason = "längste Brenndauer erreicht"
        elif too_warm and not frost_need and elapsed >= PARAMETER_LIMITS["min_burn_min"][0]:
            # gilt auch vor Ablauf der eingestellten Mindestbrenndauer (20.11.2026: 4,6 K
            # über Ziel), aber nie vor der kürzesten erlaubten Brenndauer (gegen Takten)
            stop_reason = f"Haus deutlich zu warm ({deficit_txt})"
            if state.get("block_manual"):
                notices.append(f"Der von Hand gestartete Ofen wurde ausgeschaltet: {deficit_txt}.")
        elif (
            reached
            and not frost_need
            and elapsed >= PARAMETER_LIMITS["min_burn_min"][0]
            and (state.get("block_warmup") or (water is not None and water >= p["dump_start_c"]))
        ):
            # 23.11.2026: Start wegen "Mir ist kalt", das 7 min später ablief; der Block lief
            # trotzdem die volle Mindestbrenndauer, Haus 2 K über Ziel, Wasser 82 °C
            stop_reason = (
                (
                    f"Ziel erreicht ({deficit_txt})"
                    if warmup_active
                    else f"Ziel erreicht, Aufheizen ist vorbei ({deficit_txt})"
                )
                if state.get("block_warmup")
                else f"Ziel erreicht, Kessel schon heiß ({_fmt_c(water)} °C, {deficit_txt})"
            )
        elif elapsed >= p["min_burn_min"]:
            if reached:
                stop_reason = f"Ziel erreicht ({deficit_txt})"
            elif long_opening:
                stop_reason = "Tür oder Fenster lange offen"
            elif policy == STOVE_FROST_ONLY and not frost_need:
                stop_reason = f"Szene „{scene['name']}“: nur Frostschutz"
        if stop_reason:
            action = "stop"
            phase = "pause"
            reason = f"Heizblock beendet: {stop_reason}"
            state["block_start"] = None
            state["block_manual"] = False
            state["block_warmup"] = False
            # endet der Block, während der Ofen selbst abgeschaltet hat (oder gar nicht
            # brennt, obwohl das Wasser heiß ist), zündet er später womöglich von selbst
            hot_idle = (
                not obs.stove.burning
                and obs.stove.water_c is not None
                and obs.stove.water_c >= HOT_WATER_C
            )
            state["reignite_watch"] = (
                now.isoformat() if self_off_since is not None or hot_idle else None
            )
            state["self_off_since"] = self_off_since = None
            state["last_stop"] = now.isoformat()
            pause_end = now + timedelta(minutes=p["min_pause_min"])
            actions.append(("stove_stop",))
            log.append(reason)
            activity.append(
                f"Der Ofen wird jetzt ausgeschaltet, er hat {int(elapsed)} Minuten geheizt. "
                f"Grund: {stop_reason}."
            )
        else:
            phase = "block"
            rest = max(0, int(p["min_burn_min"] - elapsed))
            reason = f"Heizblock seit {int(elapsed)} min" + (
                f", mindestens noch {rest} min" if rest else f", bis Ziel erreicht ({deficit_txt})"
            )
            if self_off_since is not None:
                until = self_off_since + timedelta(minutes=p["self_off_wait_min"])
                reason = (
                    "Ofen hat selbst abgeschaltet (Wasser heiß), "
                    f"wartet bis {until.strftime('%H:%M')} auf Neustart"
                )
    else:
        want_comfort = (
            policy == STOVE_ALLOW
            and house_deficit is not None
            and house_deficit >= p["start_below_k"]
        )
        warmup_start = warmup_active and not warmup.get("started")
        is_cold = bool(warmup_active and warmup.get("cold"))
        # "Mir ist kalt" zählt gegen das angehobene Ziel (Aufheiz-Szene plus Zuschlag), jeder
        # andere Start gegen das normale Ziel der laufenden Szene (Besitzer 02.01.2027)
        gate = house_deficit if is_cold else normal_deficit
        if (
            warmup_active
            and not is_cold
            and cold_room is None
            and not frost_need
            and (gate is not None and gate <= 0)
        ):
            want_comfort = False  # auch der Aufheiz-Zuschlag startet den Ofen nicht von selbst
        if warmup_start and cold_room is None and gate is not None and not frost_need:
            # Vor jedem Start prüfen, ob es nicht schon warm genug ist (Besitzer 01.01.2027:
            # 22:13 "Haus aufheizen" bei 0,7 K über Ziel, Wasser danach 91 °C). "Mir ist kalt"
            # ist ein ausdrücklicher Wunsch und darf über das normale Ziel hinaus heizen, aber
            # nicht über das angehobene.
            warm_enough = gate <= 0
            if warm_enough:
                if not warmup.get("skip_logged"):
                    warmup["skip_logged"] = True
                    kind = "Mir ist kalt" if warmup.get("cold") else "Aufheizen"
                    over = f"Wohnräume {_fmt_k(-gate)} K über dem Ziel"
                    log.append(f"{kind}: kein Start, es ist schon warm genug ({over})")
                    activity.append(
                        f"{kind}: Der Ofen startet nicht, im Haus ist es schon warm genug "
                        f"({over}). Wird es kühler, startet er noch."
                    )
                warmup_start = False
            else:
                warmup["skip_logged"] = False
        cold = warmup_start and bool(warmup.get("cold"))
        if cold:
            # "Mir ist kalt": die Regel entscheidet. Ist im Kessel noch Wärme, reichen
            # offene Heizkörper (kein Start, keine Pellets), solange das Haus wärmer wird
            house_temp = temp_sum / temp_weight if temp_weight else None
            res = warmup.get("residual")
            usable = (
                bool(p["cold_residual_c"])
                and water is not None
                and water >= p["cold_residual_c"]
                and not warmup.get("residual_done")
            )
            if usable and res is None:
                # gleich nachrechnen: reicht die Wärme im Kessel für alle Räume unter Ziel?
                usable = learning.residual_enough(learn, water, house_need)
            if usable and res is None:
                res = warmup["residual"] = {"since": now.isoformat(), "temp": house_temp}
                log.append(
                    f"Mir ist kalt: im Kessel sind noch {_fmt_c(water)} °C, Heizkörper "
                    "öffnen, der Ofen bleibt vorerst aus"
                )
                activity.append(
                    f"Mir ist kalt: Im Kessel ist noch Wärme ({_fmt_c(water)} °C). Die "
                    "Heizkörper öffnen jetzt, der Ofen bleibt vorerst aus."
                )
            elif usable and now - _dt(res["since"]) >= timedelta(minutes=COLD_RESIDUAL_CHECK_MIN):
                rising = (
                    house_temp is not None
                    and res["temp"] is not None
                    and house_temp - res["temp"] >= COLD_RESIDUAL_RISE_K
                )
                if rising:
                    res = warmup["residual"] = {"since": now.isoformat(), "temp": house_temp}
                else:
                    usable = False
            if res is not None and not usable:
                warmup["residual"] = None
                warmup["residual_done"] = True
                log.append("Mir ist kalt: die Restwärme im Kessel reicht nicht mehr")
            residual_open = usable
            # Keine nutzbare Restwärme: der Ofen startet, auch wenn die Fühler "warm genug"
            # melden. Wer "Mir ist kalt" drückt, übersteuert die Messung (21.11.2026).
            warmup_start = not usable
        if residual_open:
            want_comfort = False
        # Wärme nötig (Haus im Mittel oder Räume mit Personen): zuerst die Wärme im Kessel.
        # Reicht sie für alle Räume unter Ziel zusammen (Wasser über RESIDUAL_FLOOR_C,
        # gelernt je K Raum), öffnen nur deren Heizkörper und der Ofen bleibt aus; sonst
        # startet er gleich. Das Haus ohne Puffer ist der Speicher (Besitzer 28.11.2026).
        want_heat = False
        heat_rooms = below if want_comfort else needy
        heat_need = round(house_need, 2) if want_comfort else need_k
        heat_txt = deficit_txt if want_comfort else room_txt
        rres = state.get("room_residual")
        prev = rres
        busy = warmup_start or residual_open
        ids = {r["id"] for r in heat_rooms}
        if not heat_rooms or busy or (rres is not None and set(rres.get("rooms") or {}) != ids):
            rres = None
        temps = {r["id"]: r["temp"] for r in heat_rooms}
        if heat_rooms and rres is None and not busy:
            enough = bool(p["cold_residual_c"]) and learning.residual_enough(
                learn, water, heat_need
            )
            rres = {
                "rooms": dict(temps),  # Temperatur je Raum bei der letzten Prüfung
                "start": dict(temps),
                "since": now.isoformat(),
                "start_water": water,
                "done": not enough,
            }
            if enough:
                log.append(
                    f"{heat_txt}: im Kessel sind noch {_fmt_c(water)} °C, das reicht, "
                    "Heizkörper dort öffnen, der Ofen bleibt aus"
                )
        elif rres is not None and not rres["done"]:
            # laufend nachrechnen; nach COLD_RESIDUAL_CHECK_MIN müssen die Räume wärmer sein
            enough = learning.residual_enough(learn, water, heat_need)
            if enough and now - _dt(rres["since"]) >= timedelta(minutes=COLD_RESIDUAL_CHECK_MIN):
                rise = sum(t - rres["rooms"][rid] for rid, t in temps.items())
                if rise >= COLD_RESIDUAL_RISE_K:
                    rres.update(since=now.isoformat(), rooms=dict(temps))
                else:
                    enough = False
            if not enough:
                rres["done"] = True
                log.append(f"{heat_txt}: die Wärme im Kessel reicht nicht, Ofen startet")
        if prev is not None and not prev.get("done") and (rres is not prev or rres["done"]):
            # Restwärme-Phase vorbei: Abkühlung des Wassers je K Raum lernen
            now_temps = {r["id"]: r["temperature"] for r in room_status}
            if learning.residual_sample(
                learn, prev.get("start") or {}, prev, water, now_temps, now
            ):
                log.append(
                    "Gelernt: Restwärme, etwa "
                    f"{_fmt_k(learn['values']['residual_k_per_k'])} K Kessel je K Raum"
                )
        if rres is not None:
            want_heat = rres["done"]
            if not rres["done"]:
                room_residual_ids = set(rres["rooms"])
        state["room_residual"] = rres
        want = want_heat or warmup_start or (frost_need and policy != STOVE_DENY)
        blocker = None
        phase = "idle"
        if obs.stove.error:
            blocker, phase = "Ofen meldet eine Störung", "blocked"
        elif overheat:
            blocker, phase = (
                f"Kesselschutz: Wasser zu heiß ({_fmt_c(water)} °C), "
                f"Ofen aus bis unter {_fmt_c(OVERHEAT_CLEAR_C)} °C",
                "blocked",
            )
        elif policy == STOVE_DENY:
            blocker, phase = f"Szene „{scene['name']}“: Ofen aus", "idle"
        elif pause_end and pause_end > now:
            blocker, phase = (
                f"Pause gegen Takten bis {pause_end.strftime('%H:%M')}",
                "pause",
            )
        elif manual_pause and manual_pause > now:
            blocker, phase = (
                f"von Hand pausiert bis {manual_pause.strftime('%H:%M')}",
                "blocked",
            )
        elif active and not obs.stove.available:
            blocker, phase = "Ofen nicht erreichbar", "blocked"
        elif long_opening and not frost_need:
            blocker, phase = "Tür oder Fenster lange offen", "blocked"
        elif starts_today >= p["max_starts_per_day"] and not frost_need:
            blocker, phase = f"schon {starts_today} Starts heute", "blocked"
        if warmup_start:
            why = f"{'Mir ist kalt' if warmup.get('cold') else 'Aufheizen'} ({deficit_txt})"
        elif want_heat:
            why = deficit_txt if want_comfort else room_txt
        else:
            why = "Frostschutz"
        prepare = _dt(state["prepare_since"])
        if want and blocker is None and soft and (prepare is None or now - prepare < soft):
            # Sanfter Start: erst die Heizkörper öffnen, damit das Wasser die
            # Wärme gleich abgeben kann (ohne Puffer wird es sonst zu schnell heiß)
            if prepare is None:
                state["prepare_since"] = now.isoformat()
                prepare = now
                log.append(
                    f"Sanfter Start: Heizkörper öffnen, Ofen zündet um "
                    f"{(now + soft).strftime('%H:%M')} ({why})"
                )
            phase = "prepare"
            start_at = prepare + soft
            reason = f"Heizkörper öffnen, Ofen zündet um {start_at.strftime('%H:%M')} ({why})"
        elif want and blocker is None:
            action = "start"
            phase = "block"
            reason = "Heizblock gestartet: " + why
            state["block_start"] = now.isoformat()
            state["starts"].append(now.isoformat())
            state["prepare_since"] = None
            state["start_cmd"] = now.isoformat()
            state["reignite_watch"] = None
            state["block_manual"] = False
            state["block_warmup"] = warmup_active
            state["room_residual"] = None
            if warmup_start:
                warmup["started"] = True
            starts_today += 1
            actions.append(("stove_start",))
            log.append(reason)
            activity.append(f"Der Ofen startet jetzt. Grund: {why}.")
        elif want:
            state["prepare_since"] = None
            reason = f"Wärme nötig ({why}), aber {blocker}"
        else:
            state["prepare_since"] = None
            reason = (blocker + ", " if blocker else "") + (
                f"kein Bedarf ({deficit_txt})" if policy != STOVE_DENY else ""
            )
            reason = reason.strip(", ")
            if residual_open:
                reason = (
                    f"Mir ist kalt: Restwärme im Kessel ({_fmt_c(water)} °C) wird genutzt, "
                    "Ofen bleibt aus"
                )
            elif room_residual_ids:
                reason = (
                    f"{deficit_txt if want_comfort else room_txt}: Restwärme im Kessel "
                    f"({_fmt_c(water)} °C) wird genutzt, "
                    "Ofen bleibt aus"
                )

    in_block_now = state["block_start"] is not None
    preparing = state["prepare_since"] is not None and not in_block_now
    if in_block_now:
        state["prepare_since"] = None

    # Leistungsstufe: klein anfangen, bei großem Bedarf oder Kälte mehr
    power = None
    if in_block_now and obs.stove.has_power:
        lo, hi = int(p["power_min"]), int(p["power_max"])
        # ab Startschwelle linear bis 2 K Bedarf: kleinste ... höchste Stufe
        span = max(0.1, 2.0 - p["start_below_k"])
        share = min(1.0, max(0.0, ((house_deficit or 0.0) - p["start_below_k"]) / span))
        power = lo + round((hi - lo) * share)
        if obs.outdoor_c is not None and obs.outdoor_c < p["power_cold_c"]:
            power = hi
        if long_opening:
            power = lo
        if power != state["power"]:
            actions.append(("stove_power", power))
    state["power"] = power

    # Nur eine Stelle steuert: Zeitprogramm und Eco des Ofens aus (wirkt nur aktiv)
    if obs.chrono_on:
        actions.append(("chrono_off",))
    if obs.stove.eco_on:
        actions.append(("eco_off",))

    # Heizkörper: während eines Blocks öffnen, damit die Wärme ins Haus geht
    for room, rs in zip(config["rooms"], room_status, strict=True):
        extra = 0.0
        if rs["open"]:
            setpoint = p["frost_c"]
        elif overheat:
            # Wärme aus dem Kessel abführen: das Ventil öffnet nur über der Raumtemperatur
            # (01.01.2027: 26 °C bei 27 °C Ist schloss vier Heizkörper), Ventile gehen bis 30 °C
            setpoint = OVERHEAT_RADIATOR_C
            if rs["temperature"] is not None:
                setpoint = min(
                    OVERHEAT_RADIATOR_MAX_C,
                    max(setpoint, fuzzy.round_half(rs["temperature"] + OVERHEAT_RADIATOR_OVER_K)),
                )
        else:
            heating = in_block_now or preparing or residual_open
            warm_enough = rs["deficit_k"] is not None and rs["deficit_k"] <= -p["stop_above_k"]
            if (heating and not warm_enough) or room["id"] in room_residual_ids:
                # Wärme lenken: Räume, die ihr Ziel schon haben, bekommen nichts extra,
                # so geht das Heizwasser in die kühlen Räume
                setpoint = rs["target"] + p["radiator_boost_k"]
            else:
                setpoint = rs["target"]
            if dump_level > 0:
                warm = fuzzy.mu_warm(rs["temperature"], rs["target"])
                extra = fuzzy.extra_k(p["dump_extra_k"], dump_level, warm, water, OVERHEAT_C)
                # Ein Thermostat öffnet nur über der gemessenen Raumtemperatur: der Zusatz
                # zählt deshalb ab dem Ziel oder, wenn der Raum schon wärmer ist, ab dort
                base = max(rs["target"], rs["temperature"] or rs["target"])
                too_hot_room = (
                    rs["temperature"] is not None
                    and rs["temperature"] >= rs["target"] + DUMP_MAX_OVER_K
                )
                if too_hot_room and (water is None or water < OVERHEAT_C - 5):
                    # die Wärme soll in Räume, die sie brauchen (23.11.2026: Studio 25 °C
                    # bei Ziel 21,5 °C wurde weiter aufgedreht)
                    extra = 0.0
                if extra > 0:
                    setpoint = max(setpoint, fuzzy.round_half(base + extra))
        rs["dump_extra_k"] = extra
        setpoint = setpoint if overheat and not rs["open"] else _clamp_target(setpoint)
        rs["radiator_setpoint"] = setpoint
        for entity in room["radiators"]:
            last = state["radiators"].get(entity)
            if last is None or abs(last - setpoint) >= MIN_RADIATOR_STEP_K:
                actions.append(("radiator", entity, setpoint))
                state["radiators"][entity] = setpoint

    # Lernen: Zusammenspiel Kessel und Heizkörper aus dem laufenden Betrieb
    log.extend(
        learning.observe(
            learn,
            now,
            obs.stove.on,
            obs.stove.burning,
            water,
            state["block_start"] is not None or self_off_since is not None,
            HOT_WATER_C,
        )
    )
    if ("stove_stop",) in actions:
        learn["stop_cmd"] = now.isoformat()

    status = {
        "mode": config["mode"],
        "now": now.isoformat(),
        "day_type": {
            "id": day_type["id"],
            "name": day_type["name"],
            "reason": day_reason,
        },
        "scene": {
            "id": scene_id,
            "name": scene["name"],
            "icon": scene["icon"],
            "source": source,
            "until": until,
            "next_change": None if source == "override" else next_change,
        },
        "stove": {
            "entity": config["stove"]["climate"],
            "available": obs.stove.available,
            "burning": obs.stove.burning,
            "on": obs.stove.on,
            "phase": phase,
            "action": action,
            "reason": reason,
            "block_start": state["block_start"],
            "pause_until": (
                max(filter(None, [pause_end, manual_pause])).isoformat()
                if (pause_end and pause_end > now) or (manual_pause and manual_pause > now)
                else None
            ),
            "starts_today": starts_today,
            "reignitions_today": reignitions_today,
            "max_starts_per_day": int(p["max_starts_per_day"]),
            "chrono_warning": bool(obs.chrono_on),
            "eco_warning": bool(obs.stove.eco_on),
            "error": obs.stove.error,
            "power_level": power,
            "start_at": ((_dt(state["prepare_since"]) + soft).isoformat() if preparing else None),
            "self_off": self_off_since is not None,
            "residual": residual_open or bool(room_residual_ids),
            "room_need": (
                {
                    "room": cold_room["id"],
                    "deficit_k": cold_room["deficit"],
                    "rooms": [r["id"] for r in needy],
                    "need_k": need_k,
                }
                if cold_room
                else None
            ),
            "overheat": overheat,
            "dump": dump_active,
            "dump_level": round(dump_level, 2),
            "dump_start_c": dump_start,
            "water_c": obs.stove.water_c,
            "ignitions": obs.stove.ignitions,
        },
        "house": {
            "deficit_k": house_deficit,
            "outdoor_c": obs.outdoor_c,
            "temperature_c": round(temp_sum / temp_weight, 1) if temp_weight else None,
            "target_c": round(target_sum / temp_weight, 1) if temp_weight else None,
        },
        "warmup": (
            {
                "start_at": state["warmup"]["start_at"],
                "until": state["warmup"]["until"],
                "arrive": state["warmup"].get("arrive"),
                "cold": bool(state["warmup"].get("cold")),
                "active": warmup_active,
            }
            if state["warmup"]
            else None
        ),
        "rooms": room_status,
        "learn": learning.status(learn, dump_start),
        "alerts": alerts,
        "overrides": {
            "scene": state["override"],
            "pause_until": state["pause_until"],
            "boost": state["boost"],
            "room_boost": state["room_boost"],
        },
    }
    return Result(
        status=status, actions=actions, state=state, log=log, notices=notices, activity=activity
    )
