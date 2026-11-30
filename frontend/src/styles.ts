import { css } from "lit";

// Gemeinsame Gestaltung nach dem GUI-Konzept des Hauses, Version 2 (Ebenen-Stil): nur Theme-Variablen
// (keine festen Farben), zuerst --hw18-* des Haus-Themes, sonst Standardvariablen von Home Assistant.
// Ebenen statt Rahmen, Radius 16/12, Trefferflächen mind. 44 px (Karten 56 px).
// Farbgruppen: Wärme = orange, Kälte/Fenster = blau; Rot nur für Fehler und Gefahr.
export const baseStyles = css`
  :host {
    /* Farben und Ebenen: zuerst das Haus-Theme (--hw18-*, GUI-Konzept v2), sonst die Standardwerte
       von Home Assistant, damit die Oberfläche auch mit jedem anderen Theme sauber aussieht. */
    --wr-heat: var(--hw18-waerme, var(--orange-color));
    --wr-cold: var(--hw18-wasser, var(--blue-color));
    --wr-ok: var(--hw18-ok, var(--success-color));
    --wr-warn: var(--hw18-warn, var(--warning-color));
    --wr-err: var(--hw18-bad, var(--error-color));
    --wr-info: var(--hw18-info, var(--info-color, var(--primary-color)));
    --wr-primary: var(--primary-color);
    --wr-accent: var(--hw18-accent, var(--accent-color, var(--primary-color)));
    --wr-text: var(--hw18-text, var(--primary-text-color));
    --wr-text2: var(--hw18-text-2, var(--secondary-text-color));
    --wr-inactive: var(--hw18-text-3, var(--state-inactive-color, var(--disabled-text-color)));
    /* Ebenen nach GUI-Konzept v2: well = Mulde (l0), area = Bereichs-Box (l1, überall dieselbe Ebene),
       el = Element (l3: Knopf, Kachel, Pill). Rückfall ohne Haus-Theme: Farben des aktiven Themes. */
    --wr-well-bg: var(--hw18-l0, var(--primary-background-color));
    --wr-l1: var(--hw18-l1, var(--card-background-color, var(--ha-card-background)));
    --wr-l2: var(--hw18-l2, var(--wr-l1));
    --wr-l3: var(--hw18-l3, color-mix(in srgb, var(--wr-l1) 62%, var(--secondary-background-color, var(--wr-l1))));
    --wr-card: var(--wr-l1);
    --wr-bg: var(--wr-well-bg);
    --wr-bg2: var(--wr-well-bg);
    --wr-div: var(--hw18-edge, var(--divider-color));
    --wr-border: var(--hw18-edge, var(--ha-card-border-color, var(--divider-color)));
    --wr-radius: 16px;
    --wr-radius-el: 12px;
    --wr-input-bg: var(--wr-well-bg);
    --wr-hover: color-mix(in srgb, var(--wr-text) 6%, transparent);
    --wr-hl: var(--hw18-hl, color-mix(in srgb, var(--primary-background-color) 70%, transparent));
    --wr-sh: var(--hw18-sh, color-mix(in srgb, var(--primary-text-color) 30%, transparent));
    --wr-sh-s: var(--hw18-sh-s, color-mix(in srgb, var(--primary-text-color) 20%, transparent));
    --wr-tint-off: var(--hw18-tint-off, 6%);
    --wr-tint-on: var(--hw18-tint-on, 30%);
    --wr-raised: var(--hw18-raised, -2px -2px 5px var(--wr-hl), 4px 4px 10px var(--wr-sh));
    --wr-raised-s: var(--hw18-raised-s, -1px -1px 3px var(--wr-hl), 2px 2px 5px var(--wr-sh-s));
    --wr-pressed: var(--hw18-pressed, inset 3px 3px 7px var(--wr-sh), inset -2px -2px 4px var(--wr-hl));
    --wr-well: var(--hw18-well, inset 2px 2px 6px var(--wr-sh-s), inset -2px -2px 4px var(--wr-hl));
    color: var(--wr-text);
    font-family: var(--paper-font-body1_-_font-family, var(--ha-font-family-body, Roboto, system-ui, sans-serif));
    font-size: 14px;
    line-height: 1.45;
  }
  * {
    box-sizing: border-box;
  }
  h2,
  h3,
  h4 {
    margin: 0 0 8px;
    font-weight: 500;
  }
  h2 {
    font-size: 22px;
    font-weight: 700;
  }
  /* Überschrift eines Bereichs: 22 px fett, Leiste in der Gruppenfarbe (16 %) auf der Bereichsfläche */
  h3 {
    font-size: 22px;
    font-weight: 700;
    padding: 6px 14px;
    border-radius: var(--wr-radius-el);
    background: color-mix(in srgb, var(--wr-heat) 16%, var(--wr-l1));
    box-shadow: var(--wr-raised-s);
  }
  h3.hd {
    --g: var(--wr-heat);
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 6px 14px 6px 8px;
    background: color-mix(in srgb, var(--g) 16%, var(--wr-l1));
  }
  h3.hd.cold {
    --g: var(--wr-cold);
  }
  h3.hd.ok {
    --g: var(--wr-ok);
  }
  h3.hd.accent {
    --g: var(--wr-accent);
  }
  h3.hd.info {
    --g: var(--wr-info);
  }
  h3.hd .sym {
    display: inline-grid;
    place-items: center;
    width: 40px;
    height: 40px;
    flex: none;
    border-radius: 50%;
    color: var(--g);
    background: var(--wr-l3);
    box-shadow: var(--wr-raised-s);
  }
  h3.hd .sym ha-icon {
    --mdc-icon-size: 24px;
  }
  h4 {
    font-size: 14px;
  }
  .card {
    background: var(--wr-card);
    border-radius: var(--wr-radius);
    border: 1px solid var(--wr-border);
    box-shadow: var(--wr-raised);
    padding: 16px;
    min-width: 0;
  }
  .muted,
  .hint {
    color: var(--wr-text2);
  }
  .hint {
    font-size: 14px;
    margin: 2px 0 6px;
  }
  .row {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }
  .spacer {
    flex: 1;
  }
  .grid {
    display: grid;
    gap: 12px;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 220px), 1fr));
  }
  /* Knopf = Element (Ebene 3): erhaben, gedrückt = eingedrückt */
  button {
    font: inherit;
    font-weight: 600;
    cursor: pointer;
    border-radius: var(--wr-radius-el);
    border: 1px solid var(--wr-border);
    background: var(--wr-l3);
    box-shadow: var(--wr-raised-s);
    color: var(--wr-text);
    padding: 6px 14px;
    min-height: var(--wr-touch, 44px);
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  button:hover:not([disabled]) {
    background: color-mix(in srgb, var(--wr-text) 5%, var(--wr-l3));
  }
  button:active:not([disabled]) {
    background: color-mix(in srgb, var(--wr-l3) 42%, var(--wr-l1));
    box-shadow: var(--wr-pressed);
  }
  button[disabled] {
    cursor: default;
    opacity: 0.5;
  }
  /* Hauptaktion: Fläche in Akzentfarbe getönt; höchstens eine je Ansicht */
  button.primary {
    background: color-mix(in srgb, var(--wr-accent) 20%, var(--wr-l3));
    border-color: color-mix(in srgb, var(--wr-accent) 55%, transparent);
  }
  button.primary:hover:not([disabled]) {
    background: color-mix(in srgb, var(--wr-accent) 28%, var(--wr-l3));
  }
  button.danger {
    color: var(--wr-err);
    background: color-mix(in srgb, var(--wr-err) 14%, var(--wr-l3));
    border-color: color-mix(in srgb, var(--wr-err) 55%, transparent);
  }
  button.danger.solid {
    background: var(--wr-err);
    color: var(--hw18-on-solid, var(--text-primary-color));
  }
  /* Knopf-Kachel (Vorlage „Licht / Eingang / Heizung“): 88 px, Symbol in 56-px-Kreis links, Name 18 px/600.
     aus = Hauch der Gruppenfarbe (--c), an/gewählt = eingedrückt, kräftig getönt, Rand 2 px in Gruppenfarbe */
  button.kachel {
    --c: var(--wr-text2);
    flex-direction: row;
    justify-content: flex-start;
    text-align: left;
    gap: 14px;
    min-height: 88px;
    padding: 10px 16px;
    font-size: 18px;
    font-weight: 600;
    line-height: 1.2;
    border: 1px solid var(--wr-border);
    background: color-mix(in srgb, var(--c) var(--wr-tint-off), var(--wr-l3));
  }
  button.kachel .sym {
    display: inline-grid;
    place-items: center;
    width: 56px;
    height: 56px;
    flex: none;
    border-radius: 50%;
    color: color-mix(in srgb, var(--c) 60%, var(--wr-text2));
    background: color-mix(in srgb, var(--c) 10%, transparent);
  }
  button.kachel .sym ha-icon {
    --mdc-icon-size: 32px;
  }
  button.kachel small {
    display: block;
    font-size: 14px;
    font-weight: 500;
    color: var(--wr-text2);
  }
  button.kachel:hover:not([disabled]) {
    background: color-mix(in srgb, var(--c) calc(var(--wr-tint-off) + 4%), var(--wr-l3));
  }
  button.kachel.on,
  button.kachel:active:not([disabled]) {
    background: color-mix(in srgb, var(--c) var(--wr-tint-on), var(--wr-l1));
    border: 2px solid color-mix(in srgb, var(--c) 62%, transparent);
    box-shadow: var(--wr-pressed);
  }
  button.kachel.on .sym {
    color: var(--c);
    background: color-mix(in srgb, var(--c) 36%, transparent);
  }
  button.kachel.on small {
    color: var(--wr-text);
  }
  /* Unterreiter: Textreiter, 16 px/600, gewählt mit 4-px-Strich in Akzent */
  .subtabs {
    display: flex;
    gap: 4px;
    margin: 0 0 14px;
    overflow-x: auto;
    border-bottom: 1px solid var(--wr-border);
  }
  .subtabs button.subtab {
    flex: none;
    border: 0;
    border-bottom: 4px solid transparent;
    border-radius: 0;
    background: transparent;
    box-shadow: none;
    margin-bottom: -1px;
    padding: 0 18px;
    min-height: 52px;
    font-size: 16px;
    font-weight: 600;
    color: var(--wr-text2);
  }
  .subtabs button.subtab[aria-selected="true"] {
    color: var(--wr-text);
    font-weight: 700;
    border-bottom-color: var(--wr-accent);
  }
  .subtabs button.subtab:active:not([disabled]) {
    background: var(--wr-hover);
    box-shadow: none;
  }
  /* Symbol- und Textknöpfe liegen flach auf der Fläche */
  button.icon,
  button.text {
    background: transparent;
    box-shadow: none;
    border-color: transparent;
  }
  button.icon:active:not([disabled]),
  button.text:active:not([disabled]) {
    background: var(--wr-hover);
    box-shadow: none;
  }
  button.icon {
    padding: 4px;
    min-width: var(--wr-touch, 44px);
    justify-content: center;
  }
  button:focus-visible,
  input:focus-visible,
  select:focus-visible {
    outline: 3px solid var(--wr-accent);
    outline-offset: 2px;
  }
  ha-icon {
    --mdc-icon-size: 20px;
    flex: none;
  }
  input,
  select {
    font: inherit;
    color: var(--wr-text);
    background: var(--wr-well-bg);
    border: 1px solid var(--wr-border);
    border-radius: var(--wr-radius-el);
    box-shadow: var(--wr-well);
    padding: 7px 10px;
    min-height: 44px;
    width: 100%;
    min-width: 0;
  }
  select option {
    background: var(--wr-l1);
    color: var(--wr-text);
  }
  input[type="number"] {
    max-width: 120px;
  }
  input.invalid,
  select.invalid {
    border-color: var(--wr-err);
  }
  label.field {
    display: block;
    margin-bottom: 12px;
  }
  label.field > span.lbl,
  .lbl {
    display: block;
    font-weight: 600;
    margin-bottom: 4px;
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  /* Pills (Chips): rund, wählen aus; gewählt = eingedrückt, getönt, Rand in Gruppenfarbe */
  .chip {
    border-radius: 999px;
    padding: 4px 18px;
  }
  .chip.selected {
    background: color-mix(in srgb, var(--wr-heat) 24%, var(--wr-l1));
    border: 2px solid var(--wr-heat);
    box-shadow: var(--wr-pressed);
  }
  .chip.auto.selected {
    background: color-mix(in srgb, var(--wr-accent) 24%, var(--wr-l1));
    border-color: var(--wr-accent);
  }
  .badge {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-size: 14px;
    border-radius: 999px;
    padding: 1px 8px;
    background: var(--wr-bg2);
    white-space: nowrap;
  }
  .badge.heat {
    background: color-mix(in srgb, var(--wr-heat) 18%, transparent);
    box-shadow: inset 0 0 0 1px var(--wr-heat);
  }
  .badge.cold {
    background: color-mix(in srgb, var(--wr-cold) 18%, transparent);
    box-shadow: inset 0 0 0 1px var(--wr-cold);
  }
  .badge.warn {
    background: color-mix(in srgb, var(--wr-warn) 18%, transparent);
    box-shadow: inset 0 0 0 1px var(--wr-warn);
  }
  .badge.err {
    background: color-mix(in srgb, var(--wr-err) 18%, transparent);
    box-shadow: inset 0 0 0 1px var(--wr-err);
  }
  .alert.stove_error ha-icon,
  .alert.error ha-icon {
    color: var(--wr-err);
  }
  .badge.ok {
    background: color-mix(in srgb, var(--wr-ok) 18%, transparent);
    box-shadow: inset 0 0 0 1px var(--wr-ok);
  }
  .banner {
    border-radius: var(--wr-radius);
    padding: 12px 16px;
    display: flex;
    gap: 12px;
    align-items: flex-start;
    border: 2px solid;
    box-shadow: var(--wr-raised-s);
  }
  .banner.shadow {
    border-color: var(--wr-warn);
    background: color-mix(in srgb, var(--wr-warn) 14%, transparent);
  }
  .banner.error {
    border-color: var(--wr-err);
    background: color-mix(in srgb, var(--wr-err) 12%, transparent);
  }
  .banner.info {
    border-color: var(--wr-info);
    background: color-mix(in srgb, var(--wr-info) 10%, transparent);
  }
  .banner strong {
    display: block;
  }
  .error-text {
    color: var(--wr-err);
    font-size: 14px;
  }
  .confirm {
    border: 2px solid var(--wr-err);
    border-radius: var(--wr-radius-el);
    padding: 12px;
    margin-top: 8px;
    background: color-mix(in srgb, var(--wr-err) 8%, transparent);
  }
  /* Fußzeile von Rückfragen: rechtsbündig, "Abbrechen" als Textknopf links der Hauptaktion */
  .confirm .row {
    margin-top: 8px;
    flex-direction: row-reverse;
    justify-content: flex-start;
  }
  .stove .phase {
    font-size: 18px;
    font-weight: 500;
  }
  .stove.burning .flame {
    color: var(--wr-heat);
  }
  .kv {
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 2px 12px;
    margin-top: 8px;
  }
  .kv dt {
    color: var(--wr-text2);
  }
  .kv dd {
    margin: 0;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .room {
    border-left: 4px solid var(--wr-div);
  }
  .room.cold {
    border-left-color: var(--wr-cold);
  }
  .room.warm {
    border-left-color: var(--wr-heat);
  }
  .room.ok {
    border-left-color: var(--wr-ok);
  }
  .room .temp {
    font-size: 24px;
    font-weight: 700;
  }
  .room .name {
    font-weight: 700;
    overflow-wrap: anywhere;
  }
  .alert {
    display: flex;
    gap: 8px;
    align-items: flex-start;
    padding: 6px 0;
    border-bottom: 2px solid var(--wr-div);
  }
  .alert:last-child {
    border-bottom: 0;
  }
  .alert.opening ha-icon {
    color: var(--wr-cold);
  }
  .alert ha-icon {
    color: var(--wr-warn);
  }
  /* Tageszeitleiste */
  .timeline {
    position: relative;
    height: 24px;
    border-radius: var(--wr-radius-el);
    overflow: hidden;
    background: var(--wr-well-bg);
    box-shadow: var(--wr-well);
  }
  .timeline .seg {
    position: absolute;
    top: 0;
    bottom: 0;
    border-right: 1px solid var(--wr-card);
  }
  .timeline .seg span {
    color: var(--wr-text);
    font-size: 14px;
    padding: 0 4px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    display: block;
    line-height: 24px;
  }
  .timeline .now {
    position: absolute;
    top: -2px;
    bottom: -2px;
    width: 2px;
    background: var(--wr-text);
  }
  .timeline-scale {
    display: flex;
    justify-content: space-between;
    font-size: 14px;
    color: var(--wr-text2);
    margin-top: 2px;
  }
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 12px;
    font-size: 14px;
    margin-top: 6px;
  }
  .legend i {
    display: inline-block;
    width: 10px;
    height: 10px;
    border-radius: 2px;
    margin-right: 4px;
    vertical-align: -1px;
  }
  /* Gerät oder Ofen nicht erreichbar: gestrichelter Rahmen, Symbol grau, nie leer */
  .unreachable {
    border-style: dashed !important;
    border-color: var(--wr-inactive) !important;
  }
  .unreachable ha-icon {
    color: var(--wr-inactive) !important;
  }
  .badge.unreachable {
    background: transparent;
    box-shadow: none;
    border: 2px dashed var(--wr-inactive);
    color: var(--wr-text2);
  }
  /* kurze Bestätigung als Leiste unten (4 s) */
  .toast {
    position: fixed;
    left: 50%;
    bottom: calc(16px + var(--wr-toast-offset, 0px));
    transform: translateX(-50%);
    z-index: 8;
    max-width: min(560px, calc(100vw - 32px));
    padding: 12px 16px;
    border-radius: var(--wr-radius-el);
    background: var(--wr-text);
    color: var(--wr-card);
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .toast.inline {
    position: static;
    transform: none;
    max-width: none;
    margin-top: 8px;
  }
  @media (prefers-reduced-motion: no-preference) {
    .toast {
      animation: wr-toast-in 150ms ease-out;
    }
  }
  @keyframes wr-toast-in {
    from {
      opacity: 0;
    }
  }
`;
