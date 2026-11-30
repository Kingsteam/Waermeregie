// Unterreiter nach GUI-Konzept v2: Textreiter in der Fläche, gewählt = 4-px-Strich in Akzent.
// Höchstens zwei Ebenen (Hauptreiter links/unten, Unterreiter hier).
import { html, type TemplateResult } from "lit";

export interface SubTab {
  id: string;
  label: string;
}

export function renderSubtabs(items: SubTab[], active: string, select: (id: string) => void): TemplateResult {
  return html`<div class="subtabs" role="tablist">
    ${items.map(
      (it) =>
        html`<button
          role="tab"
          class="subtab"
          aria-selected=${it.id === active ? "true" : "false"}
          @click=${() => select(it.id)}
        >
          ${it.label}
        </button>`,
    )}
  </div>`;
}

/** Überschrift eines Bereichs: Symbol in Gruppenfarbe im Kreis, Titel 22 px/700 auf Farbleiste. */
export function renderHead(icon: string, title: string, group: "heat" | "cold" | "ok" | "accent" | "info" = "heat", extra = ""): TemplateResult {
  return html`<h3 class="hd ${group}" style=${extra}>
    <span class="sym"><ha-icon icon=${icon}></ha-icon></span><span class="ht">${title}</span>
  </h3>`;
}
