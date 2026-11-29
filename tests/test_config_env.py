"""Priorité des configurations : processus > secrets > .env."""

import os
from pathlib import Path

import config


def test_secrets_gagnent_sur_dotenv_quand_le_processus_est_vide():
    resolu = config.resoudre_environnement(
        {},
        {"QDRANT_URL": "https://cluster.example.cloud.qdrant.io:6333", "QDRANT_API_KEY": "secret-cloud"},
        {"QDRANT_URL": "http://localhost:6333", "GROQ_API_KEY": "secret-llm"},
    )
    assert resolu["QDRANT_URL"].endswith(".cloud.qdrant.io:6333")
    assert resolu["QDRANT_API_KEY"] == "secret-cloud"
    assert resolu["GROQ_API_KEY"] == "secret-llm"


def test_variable_deja_presente_n_est_pas_ecrasee():
    resolu = config.resoudre_environnement(
        {"QDRANT_URL": "https://prod.example.cloud.qdrant.io:6333"},
        {"QDRANT_URL": "https://local-secrets.example.cloud.qdrant.io:6333"},
        {"QDRANT_URL": "http://localhost:6333"},
    )
    assert "QDRANT_URL" not in resolu


def test_description_qdrant_masque_l_identifiant(monkeypatch):
    monkeypatch.setenv(
        "QDRANT_URL",
        "https://11111111-2222-3333-4444-555555555555.eu-central-1-0.aws.cloud.qdrant.io:6333",
    )
    description = config.decrire_cible_qdrant()
    assert description == "https://cloud.qdrant.io:6333"
    assert "11111111" not in description


def test_dotenv_sert_uniquement_de_complement():
    resolu = config.resoudre_environnement(
        {},
        {},
        {"QDRANT_COLLECTION_NAME": "github_docs", "QDRANT_URL": ""},
    )
    assert resolu == {"QDRANT_COLLECTION_NAME": "github_docs"}


def test_chargement_reel_ne_cible_pas_localhost(monkeypatch, tmp_path: Path):
    secrets = tmp_path / "secrets.toml"
    envf = tmp_path / ".env"
    secrets.write_text(
        'QDRANT_URL = "https://cluster.example.cloud.qdrant.io:6333"\nQDRANT_COLLECTION_NAME = "github_docs"\n',
        encoding="utf-8",
    )
    envf.write_text("QDRANT_URL=http://localhost:6333\nQDRANT_HOST=localhost\n", encoding="utf-8")
    cles = ("QDRANT_URL", "QDRANT_HOST", "QDRANT_COLLECTION_NAME")
    avant = {cle: os.environ.get(cle) for cle in cles}
    for cle in cles:
        monkeypatch.delenv(cle, raising=False)
    config._ENVIRONNEMENT_CHARGE = False
    try:
        config.charger_environnement(secrets, envf, forcer=True)
        assert os.environ["QDRANT_URL"].endswith(".cloud.qdrant.io:6333")
        assert os.environ["QDRANT_HOST"] == "localhost"
        assert os.environ["QDRANT_COLLECTION_NAME"] == "github_docs"
    finally:
        for cle, valeur in avant.items():
            if valeur is None:
                os.environ.pop(cle, None)
            else:
                os.environ[cle] = valeur
        config._ENVIRONNEMENT_CHARGE = True
