"""
Comportements d'interface communs : notifications, erreurs, fenêtres de confirmation.

- Les notifications de succès sont mises en file puis affichées au run suivant : elles
  survivent au `st.rerun()` qui suit une action, et ne sont émises qu'après la réussite réelle.
- Les erreurs affichées ne contiennent jamais de trace, de requête ni de chemin interne :
  le détail technique part dans le journal `assistdoc.ui`.
- Une confirmation en attente est consommée une seule fois : un double clic ne peut pas
  exécuter deux fois une action destructive.
- Les notifications UI sont montées dans le document parent (viewport). Le minuteur et
  le bouton de fermeture vivent dans cette page : un rerun Streamlit ne les annule pas.
"""

from __future__ import annotations

import html
import json
import logging
import uuid
from typing import Any, Callable, List, MutableMapping, Optional, Tuple

journal = logging.getLogger("assistdoc.ui")

CLE_NOTIFICATIONS = "_ui_notifications"
# Durées ordinaires, centralisées. Aucune de ces notifications ne reste affichée.
DUREES_MS = {
    "succes": 3000,
    "info": 4000,
    "avertissement": 5000,
    "erreur": 6000,
}
NIVEAUX = {
    # icône material, durée (ms), accent carte, glyphe
    "succes": (":material/check_circle:", DUREES_MS["succes"], "#4fae7f", "✓"),
    "info": (":material/info:", DUREES_MS["info"], "#5b9fd4", "ℹ"),
    "avertissement": (":material/warning:", DUREES_MS["avertissement"], "#d6a243", "!"),
    "erreur": (":material/error:", DUREES_MS["erreur"], "#c94a4a", "✕"),
}
# Contrôleur exécuté dans la page Streamlit (pas dans l'iframe components.html).
# Les minuteurs et les clics survivent ainsi aux reruns qui détruisent l'iframe.
_JS_CONTROLEUR = r"""
(function () {
  var VERSION = 4;
  var SORTIE_MS = 160;
  function echapper(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }
  function assurer() {
    var doc = document;
    var styleId = "assist-notif-style-v4";
    if (!doc.getElementById(styleId)) {
      ["assist-notif-style", "assist-notif-style-v2", "assist-notif-style-v3"].forEach(function (id) {
        var old = doc.getElementById(id);
        if (old) old.remove();
      });
      var style = doc.createElement("style");
      style.id = styleId;
      style.textContent = ""
        + "#assist-notif-host{position:fixed !important;inset:0 !important;width:100vw !important;height:100dvh !important;"
        + "margin:0 !important;padding:12px !important;display:flex !important;align-items:center !important;"
        + "justify-content:center !important;pointer-events:none !important;z-index:2147483646 !important;"
        + "transform:none !important;box-sizing:border-box !important;}"
        + "#assist-notif-host .assist-notif-stack{display:flex;flex-direction:column;gap:8px;max-width:min(380px,92vw);"
        + "width:100%;pointer-events:none;margin:0 !important;}"
        + "#assist-notif-host .assist-notif{pointer-events:auto;display:flex;align-items:flex-start;gap:10px;"
        + "padding:11px 12px;border-radius:12px;background:#0d0d0d;border:1px solid rgba(255,255,255,.14);"
        + "border-left:3px solid var(--assist-notif-accent,#5b9fd4);box-shadow:0 16px 40px rgba(0,0,0,.55);"
        + "color:#f5f4ef;font-family:Inter,system-ui,sans-serif;font-size:14px;line-height:1.4;"
        + "animation:assistNotifInV4 .16s ease-out;transition:opacity .16s ease;}"
        + "#assist-notif-host .assist-notif.assist-notif-out{opacity:0 !important;animation:none !important;}"
        + "#assist-notif-host .assist-notif-icon{flex:0 0 26px;width:26px;height:26px;border-radius:50%;"
        + "display:flex;align-items:center;justify-content:center;"
        + "background:color-mix(in srgb,var(--assist-notif-accent) 22%,transparent);"
        + "color:var(--assist-notif-accent);font-weight:700;font-size:13px;}"
        + "#assist-notif-host .assist-notif-body{flex:1 1 auto;padding-top:2px;}"
        + "#assist-notif-host .assist-notif-close{border:none;background:transparent;color:#9a978c;cursor:pointer;"
        + "font-size:22px;line-height:1;padding:0;min-width:36px;min-height:36px;display:inline-flex;"
        + "align-items:center;justify-content:center;border-radius:8px;touch-action:manipulation;"
        + "flex:0 0 36px;}"
        + "#assist-notif-host .assist-notif-close:hover,"
        + "#assist-notif-host .assist-notif-close:focus-visible{color:#f5f4ef;background:rgba(255,255,255,.08);"
        + "outline:2px solid #5b9fd4;outline-offset:1px;}"
        + "@keyframes assistNotifInV4{from{opacity:0}to{opacity:1}}"
        + "@media (prefers-reduced-motion:reduce){#assist-notif-host .assist-notif{animation:none !important;transition:none !important;}}";
      doc.head.appendChild(style);
    }
    var host = doc.getElementById("assist-notif-host");
    if (!host) {
      host = doc.createElement("div");
      host.id = "assist-notif-host";
      host.setAttribute("aria-live", "polite");
      host.setAttribute("aria-relevant", "additions");
      (doc.documentElement || doc.body).appendChild(host);
    }
    var stack = host.querySelector(".assist-notif-stack");
    if (!stack) {
      stack = doc.createElement("div");
      stack.className = "assist-notif-stack";
      host.appendChild(stack);
    }
    return stack;
  }
  function fermer(el) {
    if (!el || el._assistClosed) return;
    el._assistClosed = true;
    if (el._assistTimer) {
      clearTimeout(el._assistTimer);
      el._assistTimer = null;
    }
    el.classList.add("assist-notif-out");
    el.setAttribute("aria-hidden", "true");
    setTimeout(function () {
      el.style.pointerEvents = "none";
      if (el.parentNode) el.parentNode.removeChild(el);
    }, SORTIE_MS);
  }
  function bloquer(ev) {
    if (!ev) return;
    ev.preventDefault();
    ev.stopPropagation();
    if (ev.stopImmediatePropagation) ev.stopImmediatePropagation();
  }
  function ajouter(it) {
    var stack = assurer();
    var fp = (it.niveau || "") + "|" + (it.message || "");
    var enfants = stack.children;
    for (var i = 0; i < enfants.length; i++) {
      if (enfants[i]._assistFp === fp && !enfants[i]._assistClosed) return;
    }
    var el = document.createElement("div");
    el.className = "assist-notif";
    el._assistFp = fp;
    el._assistId = it.id || fp;
    var critique = it.niveau === "erreur" || it.niveau === "avertissement";
    el.setAttribute("role", critique ? "alert" : "status");
    el.setAttribute("data-assist-id", el._assistId);
    el.style.setProperty("--assist-notif-accent", it.accent || "#5b9fd4");
    el.innerHTML = '<div class="assist-notif-icon" aria-hidden="true">' + echapper(it.glyphe || "i")
      + '</div><div class="assist-notif-body">' + echapper(it.message || "")
      + '</div><button type="button" class="assist-notif-close" aria-label="Fermer la notification" title="Fermer la notification">\u00d7</button>';
    var btn = el.querySelector(".assist-notif-close");
    btn.addEventListener("pointerdown", function (ev) { bloquer(ev); fermer(el); }, true);
    btn.addEventListener("click", function (ev) { bloquer(ev); }, true);
    btn.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " " || ev.key === "Escape") { bloquer(ev); fermer(el); }
    });
    el.addEventListener("pointerdown", function (ev) { ev.stopPropagation(); });
    el.addEventListener("click", function (ev) { ev.stopPropagation(); });
    stack.appendChild(el);
    var duree = Number(it.duree);
    if (!duree || duree < 0) duree = 3000;
    el._assistTimer = setTimeout(function () { fermer(el); }, duree);
  }
  window.AssistNotif = {
    version: VERSION,
    lots: {},
    pousser: function (lot, items) {
      if (!lot || this.lots[lot]) return;
      this.lots[lot] = 1;
      var keys = Object.keys(this.lots);
      if (keys.length > 50) delete this.lots[keys[0]];
      (items || []).forEach(ajouter);
    }
  };
})();
"""


def _etat(etat: Optional[MutableMapping]) -> MutableMapping:
    if etat is not None:
        return etat
    import streamlit as st

    return st.session_state


# ── Notifications ────────────────────────────────────────────────────────────


def notifier(message: str, niveau: str = "succes", *, etat: Optional[MutableMapping] = None) -> None:
    """Met une notification en file (affichée au prochain run, sans doublon)."""
    if niveau not in NIVEAUX:
        raise ValueError(niveau)
    file: List[Tuple[str, str]] = _etat(etat).setdefault(CLE_NOTIFICATIONS, [])
    if (niveau, message) not in file:
        file.append((niveau, message))


def _json_pour_script(data: Any) -> str:
    """JSON sûr à insérer dans un <script> (pas de rupture par <, > ou &)."""
    return (
        json.dumps(data, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def script_notifications(file: List[Tuple[str, str]], lot: str) -> str:
    """Bootstrap iframe : installe le contrôleur dans la page parente, une fois par lot."""
    items = []
    for index, (niveau, message) in enumerate(file):
        _icone, duree, accent, glyphe = NIVEAUX[niveau]
        items.append(
            {
                "id": f"{lot}-{index}",
                "niveau": niveau,
                "message": message,
                "accent": accent,
                "glyphe": glyphe,
                "duree": int(duree),
            }
        )
    data = _json_pour_script({"lot": lot, "items": items, "source": _JS_CONTROLEUR})
    return f"""
<script>
(function () {{
  const win = window.parent;
  const doc = win.document;
  const data = {data};
  const VERSION = 4;
  if (!win.AssistNotif || win.AssistNotif.version !== VERSION) {{
    const prev = doc.getElementById('assist-notif-controller');
    if (prev) prev.remove();
    const stuck = doc.getElementById('assist-notif-host');
    if (stuck) stuck.remove();
    const s = doc.createElement('script');
    s.id = 'assist-notif-controller';
    s.textContent = data.source;
    (doc.head || doc.documentElement).appendChild(s);
  }}
  if (win.AssistNotif && typeof win.AssistNotif.pousser === 'function') {{
    win.AssistNotif.pousser(data.lot, data.items);
  }}
}})();
</script>
"""


def _injecter_notifications_viewport(file: List[Tuple[str, str]]) -> None:
    """Cartes centrées dans le viewport du document parent."""
    import streamlit.components.v1 as components

    components.html(script_notifications(file, uuid.uuid4().hex), height=0, width=0)


def afficher_notifications(
    *, etat: Optional[MutableMapping] = None, toast: Optional[Callable[..., Any]] = None
) -> List[Tuple[str, str]]:
    """Affiche puis vide la file (cartes viewport ; toast callback pour les tests)."""
    import streamlit as st

    file = list(_etat(etat).pop(CLE_NOTIFICATIONS, []) or [])
    if not file:
        return file

    if toast is not None:
        for niveau, message in file:
            icone, duree = NIVEAUX[niveau][0], NIVEAUX[niveau][1]
            toast(message, icon=icone, duration=duree)
        return file

    _injecter_notifications_viewport(file)
    # Marqueur AppTest / accessibilité (hors écran)
    msgs = " · ".join(html.escape(m) for _, m in file)
    st.markdown(
        f'<div class="assist-notif" data-assist-notif="1" hidden aria-hidden="true">{msgs}</div>',
        unsafe_allow_html=True,
    )
    return file


# ── Erreurs ──────────────────────────────────────────────────────────────────


def message_erreur(message: str, exc: Optional[BaseException] = None, conseil: str = "") -> str:
    """Message affichable ; l'exception éventuelle est journalisée, jamais montrée."""
    if exc is not None:
        journal.warning("%s (%s: %s)", message, type(exc).__name__, exc, exc_info=exc)
    texte = message.strip()
    if conseil:
        texte = f"{texte} {conseil.strip()}"
    return texte


def afficher_erreur(message: str, exc: Optional[BaseException] = None, conseil: str = "") -> None:
    import streamlit as st

    st.error(message_erreur(message, exc, conseil), icon=NIVEAUX["erreur"][0])


def afficher_avertissement(message: str) -> None:
    import streamlit as st

    st.warning(message, icon=NIVEAUX["avertissement"][0])


# ── Réponses de l'assistant ──────────────────────────────────────────────────


def afficher_flux(flux, intervalle_s: float = 0.05, *, zone=None) -> str:
    """Affiche une réponse streamée au fil de l'eau, déjà nettoyée (les éléments techniques
    incomplets en fin de flux sont masqués) ; renvoie le texte final nettoyé.

    `zone` : st.empty() existant (fil de conversation) ; sinon une zone locale est créée.
    """
    import time

    import streamlit as st

    from core.nettoyage_reponse import nettoyer_reponse

    cible = zone if zone is not None else st.empty()
    brut, dernier = "", 0.0
    for delta in flux:
        brut += delta or ""
        if time.monotonic() - dernier >= intervalle_s:
            cible.markdown(nettoyer_reponse(brut, partiel=True))
            dernier = time.monotonic()
    final = nettoyer_reponse(brut)
    cible.markdown(final)
    return final


# ── Confirmations ────────────────────────────────────────────────────────────


def demander_confirmation(cle: str, cible: Any, *, etat: Optional[MutableMapping] = None) -> None:
    _etat(etat)[cle] = cible


def confirmation_en_attente(cle: str, *, etat: Optional[MutableMapping] = None) -> Any:
    return _etat(etat).get(cle)


def annuler_confirmation(cle: str, *, etat: Optional[MutableMapping] = None) -> None:
    _etat(etat).pop(cle, None)


def consommer_confirmation(cle: str, cible: Any, *, etat: Optional[MutableMapping] = None) -> bool:
    """True une seule fois pour la demande `cible` (la demande est retirée avant l'action)."""
    e = _etat(etat)
    if cible is None or e.get(cle) != cible:
        return False
    e.pop(cle, None)
    return True


def executer_confirmation(
    cle: str,
    cible: Any,
    action: Callable[[], bool],
    *,
    succes: str,
    echec: str,
    etat: Optional[MutableMapping] = None,
) -> Optional[bool]:
    """Exécute `action` une seule fois pour la demande `cible`.

    Retourne None si la demande n'est plus en attente (double clic), sinon le résultat.
    La notification de succès n'est émise qu'après une action réussie ; en cas d'échec ou
    d'exception, la demande est rétablie pour que l'utilisateur puisse réessayer ou annuler.
    """
    if not consommer_confirmation(cle, cible, etat=etat):
        return None
    try:
        ok = bool(action())
    except Exception as exc:  # noqa: BLE001 - message générique, détail journalisé
        message_erreur(echec, exc)
        ok = False
    if ok:
        notifier(succes, "succes", etat=etat)
    else:
        demander_confirmation(cle, cible, etat=etat)
        _etat(etat)[f"{cle}__erreur"] = echec
    return ok


def erreur_confirmation(cle: str, *, etat: Optional[MutableMapping] = None) -> str:
    """Message d'échec de la dernière tentative (lu une seule fois)."""
    return str(_etat(etat).pop(f"{cle}__erreur", "") or "")


# ── Contenu des fenêtres ─────────────────────────────────────────────────────


def html_texte_dialogue(message: str, *, nom: str = "", note: str = "") -> str:
    """Corps de fenêtre : `message` peut contenir `{nom}` (mis en évidence, échappé)."""
    corps = html.escape(message).replace("{nom}", f"<strong>{html.escape(nom)}</strong>")
    parties = [f"<p>{corps}</p>"]
    if note:
        parties.append(f'<p class="ui-note">{html.escape(note)}</p>')
    return '<div class="ui-dialog-texte">' + "".join(parties) + "</div>"


def texte_dialogue(message: str, *, nom: str = "", note: str = "") -> None:
    import streamlit as st

    st.markdown(html_texte_dialogue(message, nom=nom, note=note), unsafe_allow_html=True)


def pied_dialogue(
    cle: str,
    libelle_confirmer: str,
    *,
    danger: bool = False,
    libelle_annuler: str = "Annuler",
    desactiver: bool = False,
    icone: Optional[str] = None,
) -> Tuple[bool, bool]:
    """Pied de fenêtre standard : [Annuler] [Action] de même largeur, action à droite."""
    import streamlit as st

    gauche, droite = st.columns(2, gap="small")
    with gauche:
        annuler = st.button(libelle_annuler, key=f"{cle}_annuler", use_container_width=True)
    with droite:
        confirmer = st.button(
            libelle_confirmer,
            key=f"{'danger_' if danger else ''}{cle}_confirmer",
            type="primary",
            use_container_width=True,
            disabled=desactiver,
            icon=icone,
        )
    return annuler, confirmer
