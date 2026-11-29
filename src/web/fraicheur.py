"""Classification conditionnelle de la fraîcheur pour la recherche web.

Distingue les questions d'actualité (filtre temporel Tavily adapté) des
questions historiques ou générales (aucun filtre temporel arbitraire).
La date du jour est toujours calculée à l'exécution.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict

_SIGNES_ACTUALITE = (
    "actualité",
    "actualite",
    "aujourd'hui",
    "aujourdhui",
    "cette semaine",
    "ce mois",
    "news",
    "latest",
    "dernière",
    "derniere",
    "derniers",
    "dernières",
    "dernieres",
    "nouveauté",
    "nouveautes",
    "nouveautés",
    "annonce",
    "annonces",
    "changelog",
    "release",
    "releases",
    "breaking",
)

_SIGNES_HISTORIQUE = (
    "histoire",
    "historique",
    "origines",
    "était",
    "etait",
    "étaient",
    "etaient",
    "autrefois",
    "à l'époque",
    "a l'epoque",
    "qui était",
    "qui etait",
    "fondé",
    "fonde",
    "création de",
    "creation de",
)

_RE_ANNEE = re.compile(r"\b(19|20)\d{2}\b")


def date_courante_iso() -> str:
    return date.today().isoformat()


def annee_courante() -> int:
    return date.today().year


def classifier_intention_web(question: str) -> Dict[str, Any]:
    """Retourne une intention web pour Tavily et le prompt.

    Clés :
    - besoin_fraicheur : bool
    - intention : actualite | historique | generale
    - topic : news | general | ""
    - time_range : day|week|month|year | ""
    - search_depth : basic | advanced
    - date_courante : YYYY-MM-DD
    """
    q = (question or "").strip().lower()
    aujourdhui = date.today()
    annee = aujourdhui.year
    intention = {
        "besoin_fraicheur": False,
        "intention": "generale",
        "topic": "",
        "time_range": "",
        "search_depth": "basic",
        "date_courante": aujourdhui.isoformat(),
    }
    if not q:
        return intention

    annees = [int(m.group(0)) for m in _RE_ANNEE.finditer(q)]
    a_actu = any(s in q for s in _SIGNES_ACTUALITE) or str(annee) in q
    a_hist = any(s in q for s in _SIGNES_HISTORIQUE)
    annees_passees = [a for a in annees if a < annee - 1]
    annees_recentes = [a for a in annees if a >= annee - 1]

    # Historique exclusif : année ancienne / récit passé, sans signe d'actualité
    if (a_hist or annees_passees) and not a_actu and not annees_recentes:
        intention["intention"] = "historique"
        return intention

    if a_actu or annees_recentes:
        intention["besoin_fraicheur"] = True
        intention["intention"] = "actualite"
        intention["search_depth"] = "advanced"
        if any(s in q for s in ("aujourd'hui", "aujourdhui", "cette semaine", "breaking")):
            intention["time_range"] = "week"
            intention["topic"] = "news"
        elif any(s in q for s in ("ce mois", "annonces", "annonce", "news", "actualité", "actualite")):
            intention["time_range"] = "month"
            intention["topic"] = "news"
        elif any(s in q for s in ("changelog", "release", "releases", "latest", "nouveauté", "nouveautes", "nouveautés")):
            intention["time_range"] = "year"
            intention["topic"] = "general"
        elif annees_recentes:
            intention["time_range"] = "year"
            intention["topic"] = "general"
        else:
            intention["time_range"] = "month"
            intention["topic"] = "general"
        return intention

    return intention


def parametres_tavily(intention: Dict[str, Any] | None) -> Dict[str, Any]:
    """Paramètres Tavily additionnels selon l'intention (API Search actuelle)."""
    intention = intention or {}
    params: Dict[str, Any] = {
        "include_published_date": True,
    }
    if not intention.get("besoin_fraicheur"):
        return params
    topic = (intention.get("topic") or "").strip()
    if topic in {"news", "general", "finance"}:
        params["topic"] = topic
    time_range = (intention.get("time_range") or "").strip()
    if time_range in {"day", "week", "month", "year", "d", "w", "m", "y"}:
        params["time_range"] = time_range
    depth = (intention.get("search_depth") or "basic").strip()
    if depth in {"basic", "advanced"}:
        params["search_depth"] = depth
    return params
