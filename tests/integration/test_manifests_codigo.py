"""
Invariantes entre o código dos watchers e os manifests Kubernetes.

Estes testes existem por causa de dois bugs reais que passaram despercebidos
porque nenhum teste comparava o que o Python lê com o que o YAML declara:

1. O Especialista lia `LLM_BASE_URL` e `OPENAI_API_KEY`, mas o deployment do
   kustomize (`k8s/base`) nunca declarou nenhuma das duas — só o chart Helm
   declarava. Deploy por kustomize com `USAR_LLM=true` caía silenciosamente no
   fallback estático e a "análise por LLM" era mock.
2. `/metrics` existia em `agent_shared.health`, mas nenhum pod tinha a anotação
   `prometheus.io/scrape` que `monitoring/prometheus.yml` exige no relabel.
   O endpoint respondia 200 e nada era coletado.

A regra aqui é: toda env que um watcher lê via `os.getenv` precisa estar
declarada no manifest do agente (com valor ou via configMap/secret opcional).
"""
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
K8S_BASE = RAIZ / "k8s" / "base"
AGENTES = ("redator", "triador", "especialista", "handoff")
# O ingest não tem pacote próprio (roda `python -m redator.ingest`) e não expõe
# /metrics (só /health), então fica fora das listas acima.
AGENTES_E_INGEST = (*AGENTES, "ingest")

# Envs que o processo recebe do ambiente do orquestrador e que, por isso, não
# precisam constar no manifest.
ENVS_EXTERNAS = {
    "PATH",
    "HOME",
    "HOSTNAME",
    "PYTHONPATH",
    "TZ",
    "INGEST_HOST",  # default 0.0.0.0; só sobrescrito em teste local
}


def _envs_lidas_no_watcher(agente: str) -> set[str]:
    """Nomes lidos via os.getenv no watcher do agente.

    O `ingest` não tem `watcher.py`: ele é um servidor HTTP (`redator.ingest`)
    iniciado por `python -m`. Lê as envs no próprio módulo.
    """
    caminho = RAIZ / "agents" / agente / "watcher.py"
    if not caminho.exists():
        alternativa = RAIZ / "agents" / "redator" / "src" / "redator" / "ingest.py"
        if agente == "ingest" and alternativa.exists():
            caminho = alternativa
        else:
            pytest.skip(f"{agente} não tem watcher.py nem ingest.py")
    texto = caminho.read_text(encoding="utf-8")
    return set(re.findall(r'os\.getenv\(\s*"([A-Z0-9_]+)"', texto))


def _envs_declaradas_no_manifest(agente: str) -> set[str]:
    """Nomes declarados em `env:` no deployment do agente."""
    caminho = K8S_BASE / f"{agente}-deployment.yaml"
    assert caminho.exists(), f"manifest ausente: {caminho.name}"
    texto = caminho.read_text(encoding="utf-8")
    return set(re.findall(r"^\s*-\s*name:\s*([A-Z0-9_]+)\s*$", texto, re.MULTILINE))


def test_watchers_declaram_toda_env_que_leem():
    """Toda env lida pelo watcher precisa existir no manifest do agente.

    É o teste que teria pego o LLM_BASE_URL ausente: o código lia a variável,
    mas o deployment do kustomize nunca a definiu.
    """
    for agente in AGENTES:
        lidas = _envs_lidas_no_watcher(agente)
        if not lidas:
            continue
        declaradas = _envs_declaradas_no_manifest(agente)
        faltando = (lidas - declaradas) - ENVS_EXTERNAS
        assert not faltando, (
            f"{agente}: env lidas pelo watcher mas ausentes em "
            f"k8s/base/{agente}-deployment.yaml: {sorted(faltando)}"
        )


def test_especialista_tem_wiring_completo_de_llm():
    """Regressão específica: o caminho kustomize precisa funcionar com LLM.

    O Helm declara LLM_BASE_URL/OPENAI_API_KEY/ANTHROPIC_API_KEY; o base do
    kustomize ficou sem nenhum dos três por várias versões.
    """
    envs = _envs_declaradas_no_manifest("especialista")
    for esperada in ("USAR_LLM", "MODELO_LLM", "LLM_BASE_URL", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        assert esperada in envs, f"especialista sem {esperada} no manifest base"


def test_watchers_sao_descobertos_pelo_prometheus():
    """`monitoring/prometheus.yml` filtra pods por `prometheus.io/scrape: "true"`.

    Só os watchers: eles servem /metrics via agent_shared.health. O ingest
    expõe apenas /health, então anotá-lo faria o Prometheus scrapear 404.
    """
    for agente in AGENTES:
        texto = (K8S_BASE / f"{agente}-deployment.yaml").read_text(encoding="utf-8")
        assert "prometheus.io/scrape" in texto, f"{agente} não é descoberto pelo Prometheus"
        assert "prometheus.io/port" in texto, f"{agente} sem porta de scrape"


def test_ingest_existe_e_e_registrado_no_kustomization():
    """A porta de entrada do produto não pode depender de `kubectl exec`."""
    kustom = (K8S_BASE / "kustomization.yaml").read_text(encoding="utf-8")
    assert "ingest-deployment.yaml" in kustom
    assert "services.yaml" in kustom

    manifest = (K8S_BASE / "ingest-deployment.yaml").read_text(encoding="utf-8")
    assert "redator.ingest" in manifest, "ingest deve rodar python -m redator.ingest"
    assert "subPath: in" in manifest
    assert "subPath: out" not in manifest, "ingest não escreve em /data/out"


def test_services_para_todos_os_agentes():
    """Sem Service não há scrape por Service nem acesso por nome no cluster."""
    services = (K8S_BASE / "services.yaml").read_text(encoding="utf-8")
    for agente in AGENTES_E_INGEST:
        assert f"name: agent-{agente}" in services, f"Service ausente para {agente}"


def test_versao_uniforme_em_todos_os_pacotes():
    """Bump de versão não pode ficar pela metade (pacotes divergentes)."""
    arquivos = [RAIZ / "shared" / "pyproject.toml"]
    arquivos += [RAIZ / "agents" / a / "pyproject.toml" for a in AGENTES]

    versoes = set()
    for arquivo in arquivos:
        texto = arquivo.read_text(encoding="utf-8")
        achado = re.search(r'^version\s*=\s*"([^"]+)"', texto, re.MULTILINE)
        assert achado, f"sem versão em {arquivo}"
        versoes.add(achado.group(1))

    assert len(versoes) == 1, f"versões divergentes entre pacotes: {sorted(versoes)}"


def test_paridade_envs_helm_e_kustomize():
    """B-18 / B-22: envs críticas de LLM e canais precisam existir em Helm e kustomize."""
    helm_deployments = (
        RAIZ / "charts" / "incident-pipeline" / "templates" / "deployments.yaml"
    ).read_text(encoding="utf-8")
    k8s_especialista = (K8S_BASE / "especialista-deployment.yaml").read_text(encoding="utf-8")
    k8s_handoff = (K8S_BASE / "handoff-deployment.yaml").read_text(encoding="utf-8")
    k8s_all = k8s_especialista + "\n" + k8s_handoff

    obrigatorias = (
        "LLM_BASE_URL",
        "LLM_TIMEOUT_SECONDS",
        "LLM_MAX_RETRIES",
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "CANAIS",
        "GOOGLE_CHAT_WEBHOOK_URL",
        "DISCORD_WEBHOOK_URL",
        "SLACK_WEBHOOK_URL",
        "TEAMS_WEBHOOK_URL",
        "HTTP_IP_FAMILY",
    )
    for env in obrigatorias:
        assert env in helm_deployments, f"{env} ausente no chart Helm"
        assert env in k8s_all, f"{env} ausente em k8s/base/"


def test_prod_overlay_nao_gera_secret_vazio():
    """B-21: overlay de prod deve remover o Secret vazio do base (evita zerar credenciais)."""
    prod_kust = (RAIZ / "k8s" / "overlays" / "prod" / "kustomization.yaml").read_text(
        encoding="utf-8"
    )
    assert "$patch: delete" in prod_kust
    assert "kind: Secret" in prod_kust
    assert "name: agent-secrets" in prod_kust

