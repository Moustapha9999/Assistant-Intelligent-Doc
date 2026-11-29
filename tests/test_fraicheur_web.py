"""Fraîcheur conditionnelle Tavily + consignes prompt."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from core.constructeur_prompt import ConstructeurPrompt
from core.schemas import AnalyseQuestion, PlanReponse
from web.fraicheur import classifier_intention_web, parametres_tavily
from web.search import WebSearcher


def test_actualite_2026_ou_annee_courante():
    annee = date.today().year
    intention = classifier_intention_web(f"Quelles sont les nouveautés de Python en {annee} ?")
    assert intention["besoin_fraicheur"] is True
    assert intention["intention"] == "actualite"
    assert intention["time_range"] in {"year", "month"}
    assert intention["date_courante"] == date.today().isoformat()
    params = parametres_tavily(intention)
    assert params["include_published_date"] is True
    assert params.get("time_range")
    assert params.get("search_depth") == "advanced"


def test_question_historique_sans_filtre():
    intention = classifier_intention_web("Qui était le président en 2010 ?")
    assert intention["besoin_fraicheur"] is False
    assert intention["intention"] == "historique"
    params = parametres_tavily(intention)
    assert "time_range" not in params
    assert "topic" not in params
    assert params["include_published_date"] is True


def test_question_generale_sans_filtre():
    intention = classifier_intention_web("Explique l'histoire de Python")
    assert intention["besoin_fraicheur"] is False
    assert intention["intention"] == "historique"
    assert parametres_tavily(intention).get("time_range") in (None, "")


def test_question_mixte_avec_actualite():
    annee = date.today().year
    intention = classifier_intention_web(
        f"Compare l'histoire de Python et les dernières annonces {annee}"
    )
    assert intention["besoin_fraicheur"] is True
    assert intention["intention"] == "actualite"


def test_tavily_transmet_parametres_selon_intention(monkeypatch):
    monkeypatch.delenv("DESACTIVER_WEB_SEARCH", raising=False)
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    appels = {}

    class _Reponse:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "results": [
                    {
                        "title": "News",
                        "url": "https://example.com/a",
                        "content": "contenu",
                        "published_date": "2026-01-15",
                    },
                    {
                        "title": "Sans date",
                        "url": "https://example.com/b",
                        "content": "autre",
                    },
                ]
            }

    def faux_post(url, json=None, headers=None, timeout=None):
        appels["json"] = json
        return _Reponse()

    import web.search as module_search

    monkeypatch.setattr(module_search.requests, "post", faux_post)
    intention = classifier_intention_web("dernières annonces de cette entreprise")
    res = WebSearcher().rechercher_tavily("dernières annonces", intention=intention)
    assert appels["json"]["include_published_date"] is True
    assert appels["json"].get("time_range")
    assert res[0]["published_date"] == "2026-01-15"
    assert res[1]["published_date"] == ""


def test_prompt_signale_dates_et_absence_recente(tmp_path):
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    for nom in ("system_core.txt", "mode_explication.txt"):
        (prompts / nom).write_text("ok", encoding="utf-8")
    # mode prompt path from gestionnaire_modes — monkeypatch obtenir_mode
    c = ConstructeurPrompt(prompts_dir=prompts)
    analyse = AnalyseQuestion(mode="explication", besoin_web=True)
    plan = PlanReponse(sections=["réponse"])
    intention = {
        "besoin_fraicheur": True,
        "intention": "actualite",
        "date_courante": date.today().isoformat(),
    }
    # Contourne le chargement mode réel
    c._charger = lambda nom, obligatoire=True: "ok"  # type: ignore
    _, user = c.construire(
        question="actualité",
        analyse=analyse,
        plan=plan,
        documents=[],
        ressources_web=[
            {
                "titre": "Ancien",
                "url": "https://example.com/old",
                "extrait": "texte",
                "published_date": "2019-01-01",
            }
        ],
        intention_web=intention,
    )
    assert f"Date actuelle (exécution) : {date.today().isoformat()}" in user
    assert "publication=2019-01-01" in user
    assert "Ne présente jamais une information ancienne" in user

    _, user_vide = c.construire(
        question="actualité",
        analyse=analyse,
        plan=plan,
        documents=[],
        ressources_web=[],
        intention_web=intention,
    )
    assert "Aucune source web récente fiable" in user_vide
