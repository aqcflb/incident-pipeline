"""
Testes do canal discord no Handoff.

O Discord é o canal usado no ambiente de demonstração. Ele tem duas
particularidades que justificam teste próprio:

1. sucesso é **HTTP 204 No Content** (o Google Chat devolve 200) — comparar
   com 200 daria "não entregue" e o Handoff entraria em backoff eterno;
2. o payload vai como `embeds`, com limites bem menores que os do Chat
   (4096 chars na descrição), então conteúdo longo precisa ser cortado.
"""
from unittest.mock import Mock, patch

import pytest
from agent_shared.schemas import (
    AgenteRole,
    ClassificacaoOutput,
    Dominio,
    HandoffConfig,
    Severidade,
)

from handoff.main import HandoffAgent


@pytest.fixture
def agent() -> HandoffAgent:
    return HandoffAgent(
        HandoffConfig(
            role=AgenteRole.HANDOFF,
            input_path="/tmp/x.json",
            output_path="/tmp/y.json",
            canais=["discord"],
            discord_webhook_url="https://discord.com/api/webhooks/123/abc",
        )
    )


def _payload(agent: HandoffAgent, conteudo: str = "ERROR DAG failed scheduler", tamanho_descricao: int | None = None):
    payload = agent._montar_payload(
        ClassificacaoOutput(
            dominio=Dominio.AIRFLOW,
            confianca=0.9,
            severidade=Severidade.HIGH,
            limpo_id="p1",
        ),
        None,
        conteudo,
    )
    if tamanho_descricao is not None:
        payload.descricao = "x" * tamanho_descricao
    return payload


def test_sem_webhook_configurado_e_skipped(agent, monkeypatch) -> None:
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    agent.config.discord_webhook_url = None
    resultado = agent._enviar_discord(_payload(agent))
    assert resultado["status"] == "skipped"
    assert "DISCORD_WEBHOOK_URL" in resultado["reason"]


def test_204_do_discord_conta_como_entrega(agent, monkeypatch) -> None:
    """Discord responde 204 em sucesso; tratar como falha trava a fila."""
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    with patch("requests.post") as post:
        post.return_value = Mock(status_code=204, text="")
        assert agent._enviar_discord(_payload(agent))["status"] == "success"


def test_200_tambem_conta_como_entrega(agent, monkeypatch) -> None:
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    with patch("requests.post") as post:
        post.return_value = Mock(status_code=200, text="{}")
        assert agent._enviar_discord(_payload(agent))["status"] == "success"


def test_erro_http_e_reportado_com_corpo(agent, monkeypatch) -> None:
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    with patch("requests.post") as post:
        post.return_value = Mock(status_code=401, text="Invalid Webhook Token")
        resultado = agent._enviar_discord(_payload(agent))
    assert resultado["status"] == "error"
    assert "401" in resultado["error"]
    assert "Invalid Webhook Token" in resultado["error"]


def test_env_var_tem_precedencia(agent, monkeypatch) -> None:
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://env.example/discord")
    with patch("requests.post") as post:
        post.return_value = Mock(status_code=204, text="")
        agent._enviar_discord(_payload(agent))
    assert post.call_args.args[0] == "https://env.example/discord"


def test_payload_usa_embeds_com_dominio_e_severidade(agent, monkeypatch) -> None:
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    with patch("requests.post") as post:
        post.return_value = Mock(status_code=204, text="")
        agent._enviar_discord(_payload(agent))

    corpo = post.call_args.kwargs["json"]
    assert "embeds" in corpo
    embed = corpo["embeds"][0]
    nomes = {campo["name"]: campo["value"] for campo in embed["fields"]}
    assert nomes["Domínio"] == "airflow"
    assert nomes["Severidade"] == "high"
    assert "AIRFLOW" in embed["title"]


def test_descricao_longa_e_cortada_no_limite_do_discord(agent, monkeypatch) -> None:
    """Discord recusa embed com description > 4096 chars (HTTP 400)."""
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    with patch("requests.post") as post:
        post.return_value = Mock(status_code=204, text="")
        agent._enviar_discord(_payload(agent, tamanho_descricao=10000))

    embed = post.call_args.kwargs["json"]["embeds"][0]
    assert len(embed["description"]) <= 4096


def test_nao_permite_mencao_massa(agent, monkeypatch) -> None:
    """Conteúdo vem de log: não pode pingar @everyone nem cargo."""
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    with patch("requests.post") as post:
        post.return_value = Mock(status_code=204, text="")
        agent._enviar_discord(_payload(agent, conteudo="@everyone senha=x"))

    corpo = post.call_args.kwargs["json"]
    assert corpo["allowed_mentions"] == {"parse": []}
