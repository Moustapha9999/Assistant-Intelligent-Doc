"""Les trois états du corpus restent distincts, sans fuite du message d'erreur."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from core.journal_amelioration import JournalAmelioration
from core.memoire_longue import MemoireLongue
from core.orchestrateur import OrchestrateurAssistant
from retrieval.retrieval_hybride import decrire_incident

QUESTION = "Comment définir une route Flask avec jsonify ?"
DOC = {
    "texte": "Flask définit une route avec @app.route et renvoie jsonify.",
    "nom_complet": "pallets/flask",
    "section_titre": "route jsonify",
    "source_file": "docs/quickstart.rst",
    "score_confiance": 0.82,
}


class _LLM:
    temperature = 0.3

    def stream(self, messages, usage_holder=None):
        yield "ok"

    def invoke(self, messages, **_):
        return "ok", 1


class _Retrieval:
    dernier_incident = ""

    def __init__(self, documents=None, erreur=None, incident=""):
        self._documents = list(documents or [])
        self._erreur = erreur
        self.dernier_incident = incident

    def rechercher(self, *a, **k):
        if self._erreur is not None:
            raise self._erreur
        return list(self._documents)

    def doit_sabstenir(self, documents):
        return not documents


def _orch(tmp_path, retrieval, monkeypatch):
    monkeypatch.setenv("DESACTIVER_WEB_SEARCH", "true")
    orch = OrchestrateurAssistant(retrieval=retrieval, llm_client=_LLM())
    orch.memoire_longue = MemoireLongue(chemin=tmp_path / "memoire.db")
    orch.journal = JournalAmelioration(chemin=tmp_path / "journal.jsonl")
    return orch


def _repondre(orch):
    resultat = orch.repondre(QUESTION, stream=True)
    return resultat.analyse


def test_decrire_incident_ne_reprend_pas_le_message():
    class Panne(ConnectionError):
        def __init__(self):
            super().__init__("https://cluster.example/secret-token")
            self.source = ConnectionError("api_key=super-secret")

    jeton = decrire_incident(Panne())
    assert jeton == "Panne/ConnectionError"
    assert "secret" not in jeton
    assert "https" not in jeton


def test_passages_utilises(tmp_path, monkeypatch):
    analyse = _repondre(_orch(tmp_path, _Retrieval([DOC]), monkeypatch))
    assert analyse.etat_corpus == "passages_utilises"
    assert analyse.incident_corpus == ""
    assert "rag_indisponible" not in analyse.notes


def test_aucun_passage_n_est_pas_une_panne(tmp_path, monkeypatch):
    analyse = _repondre(_orch(tmp_path, _Retrieval([]), monkeypatch))
    assert analyse.etat_corpus == "aucun_passage"
    assert analyse.incident_corpus == ""
    assert "rag_indisponible" not in analyse.notes


def test_panne_totale_reste_indisponible(tmp_path, monkeypatch, capsys):
    erreur = ConnectionRefusedError("http://localhost:6333/secret")
    analyse = _repondre(_orch(tmp_path, _Retrieval(erreur=erreur), monkeypatch))
    journal = capsys.readouterr().out
    assert analyse.etat_corpus == "indisponible"
    assert analyse.incident_corpus == "ConnectionRefusedError"
    assert "rag_indisponible" in analyse.notes
    assert "localhost" not in journal
    assert "secret" not in journal


def test_dense_en_panne_avec_passages_lexicaux(tmp_path, monkeypatch):
    analyse = _repondre(_orch(
        tmp_path,
        _Retrieval([DOC], incident="ResponseHandlingException/ConnectError"),
        monkeypatch,
    ))
    assert analyse.etat_corpus == "passages_utilises"
    assert analyse.incident_corpus == "ResponseHandlingException/ConnectError"
    assert "dense_indisponible" in analyse.notes
    assert "rag_indisponible" not in analyse.notes


def test_dense_en_panne_sans_passage_n_est_pas_un_resultat_vide(tmp_path, monkeypatch):
    analyse = _repondre(_orch(
        tmp_path,
        _Retrieval([], incident="ResponseHandlingException/ConnectError"),
        monkeypatch,
    ))
    assert analyse.etat_corpus == "indisponible"
    assert "rag_indisponible" in analyse.notes


def test_recherche_dense_utilise_query_points():
    from retrieval.dense import recherche_dense

    class _Vecteur:
        def tolist(self):
            return [0.1, 0.2, 0.3]

    class _Encodeur:
        def encode(self, requete):
            return _Vecteur()

    class _Point:
        payload = {"texte": "route flask", "nom_complet": "pallets/flask"}
        score = 0.42

    class _Reponse:
        points = [_Point()]

    class _Client:
        def __init__(self):
            self.appel = None

        def query_points(self, **kwargs):
            self.appel = kwargs
            return _Reponse()

        def search(self, **kwargs):
            raise AssertionError("search ne doit plus être appelé")

    client = _Client()
    docs = recherche_dense(client, "github_docs", _Encodeur(), "flask", 3, 0.25, None)
    assert client.appel["query"] == [0.1, 0.2, 0.3]
    assert client.appel["score_threshold"] == 0.25
    assert client.appel["query_filter"] is None
    assert docs[0]["texte"] == "route flask"
    assert docs[0]["score_dense"] == pytest.approx(0.42)
