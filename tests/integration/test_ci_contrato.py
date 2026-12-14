"""
Contrato de imagens e ambientes do CI/CD.

O padrão (definido em 2026-12): branch = ambiente.

    dev    -> dev-<sha7>      overlay k8s/overlays/dev   (secret KUBECONFIG_DEV)
    demo   -> latest          overlay k8s/overlays/hml   (secret KUBECONFIG_HML)
    tag v* -> <versão>+production  overlay k8s/overlays/prod (KUBECONFIG_PROD)

Estes testes existem porque cada peça desse fluxo já quebrou uma vez:

- `type=sha,prefix={{branch}}-` gerou "-5e947f8" (referência inválida) em push
  de tag e derrubou o release;
- o `flavor: latest=auto` (default) publicava `latest` em QUALQUER tag, então
  um beta movia o ponteiro de demo/produção;
- o overlay de prod não mapeava `agent-ingest`, e o pod de lá ficaria com a
  imagem do base;
- o job de deploy usava `secrets[matrix.x]`, que o GitHub não suporta.

Nenhum deles aparece em teste de unidade do código: são contrato de pipeline.
"""
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
WORKFLOW = RAIZ / ".github" / "workflows" / "ci-cd.yaml"
OVERLAYS = RAIZ / "k8s" / "overlays"
AGENTES = ("redator", "triador", "especialista", "handoff")
AMBIENTES = {"dev": "development", "hml": "hml", "prod": "production"}


@pytest.fixture(scope="module")
def workflow() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _bloco_tags(workflow: str) -> str:
    """Trecho da lista `tags:` do metadata-action (sem comentários)."""
    inicio = workflow.index("uses: docker/metadata-action")
    trecho = workflow[inicio:]
    fim = trecho.find("        - name:")
    trecho = trecho[:fim] if fim != -1 else trecho
    linhas = [
        ln.strip()
        for ln in trecho.splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    return "\n".join(linhas)


# --------------------------------------------------------------------------
# Contrato de tags de imagem
# --------------------------------------------------------------------------


def test_latest_desligado_no_flavor(workflow):
    """Sem `latest: false`, toda tag publica `latest` e demo perde o sentido.

    O default do metadata-action é `latest: auto`, que marca latest para branch
    E para qualquer tag (inclusive prerelease).
    """
    assert "flavor: |" in workflow
    assert "latest=false" in workflow


def test_sha_tag_so_na_branch_dev(workflow):
    """`{{branch}}` é vazio em push de tag -> '-<sha>' = referência inválida."""
    assert "type=sha,prefix=dev-" in workflow
    linha = next(ln for ln in workflow.splitlines() if "type=sha,prefix=dev-" in ln)
    assert "github.ref_type == 'branch'" in linha
    assert "refs/heads/dev" in linha


def test_latest_so_na_demo(workflow):
    linha = next(ln for ln in workflow.splitlines() if "value=latest" in ln)
    assert "refs/heads/demo" in linha


def test_production_so_em_tag_estavel(workflow):
    """Um beta NÃO pode mover o ponteiro de produção."""
    linha = next(ln for ln in workflow.splitlines() if "pattern=production" in ln)
    assert "refs/tags/v" in linha
    # o guarda de prerelease: hífen no nome da tag
    assert "contains(github.ref_name, '-')" in linha


def test_nao_usa_indexacao_dinamica_de_secret(workflow):
    """`secrets[...]` com chave dinâmica não é suportado pelo GitHub.

    Ignora comentários: o próprio comentário que explica a limitação contém
    `secrets[...]` e faria o teste falhar por engano.
    """
    codigo = "\n".join(
        ln for ln in workflow.splitlines() if not ln.strip().startswith("#")
    )
    assert not re.search(r"secrets\[", codigo), (
        "GitHub Actions não aceita secrets[dinâmico]; use env: estático por perna da matriz"
    )


# --------------------------------------------------------------------------
# Contrato de ambientes (branch/tag -> overlay)
# --------------------------------------------------------------------------


def test_triggers_casam_com_os_ambientes(workflow):
    """Só existem branches dev e demo; o CI não pode esperar `main`/`develop`."""
    assert "branches: [dev, demo]" in workflow
    assert "refs/heads/main" not in workflow, (
        "branch main foi renomeada para demo; referência sobrando = deploy que nunca dispara"
    )


def test_matriz_de_deploy_mapeia_ambiente_overlay_e_secret(workflow):
    """Cada ambiente precisa do overlay certo e do secret certo.

    Sem PyYAML (o CI não instala; estes testes são stdlib de propósito).
    Cada item da matriz em YAML é um bloco "ambiente: X" seguido de
    "overlay:", "kubeconfig:" e "imagem:".
    """
    # `workflow.index("include:")` casaria o primeiro `include` do arquivo (do
    # helm, por exemplo). Ancora no job de deploy.
    inicio = workflow.index("  deploy:")
    trecho = workflow[inicio : workflow.index("    steps:", inicio)]
    trecho = trecho[trecho.index("include:") :]

    # O split consome o "- ambiente: <valor>", então o valor vem do grupo do
    # split e os demais campos do bloco.
    itens = []
    partes = re.split(r"^\s+-\s+ambiente:\s*(\S+)", trecho, flags=re.MULTILINE)
    for valor, bloco in zip(partes[1::2], partes[2::2]):
        campos = dict(
            re.findall(r"^\s+(overlay|kubeconfig|imagem):\s*(\S+)", bloco, re.MULTILINE)
        )
        campos["ambiente"] = valor
        itens.append(campos)
    por_ambiente = {item["ambiente"]: item for item in itens}

    assert set(por_ambiente) == set(AMBIENTES.values()), (
        f"ambientes divergentes: {sorted(por_ambiente)}"
    )
    for overlay, ambiente in AMBIENTES.items():
        item = por_ambiente[ambiente]
        assert item["overlay"] == overlay, f"{ambiente} deve usar overlay {overlay}"
        assert item["kubeconfig"] == f"KUBECONFIG_{overlay.upper()}", (
            f"{ambiente} deve ler KUBECONFIG_{overlay.upper()}"
        )
        assert (OVERLAYS / overlay / "kustomization.yaml").exists(), (
            f"overlay {overlay} não existe em k8s/overlays"
        )


def test_todo_overlay_mapeia_agent_ingest(workflow):
    """O ingest usa a imagem do redator; sem entrada própria, fica na tag do base.

    Foi assim que o pod de ingest subiu com a tag errada em dev.
    """
    for overlay in AMBIENTES:
        texto = (OVERLAYS / overlay / "kustomization.yaml").read_text(encoding="utf-8")
        assert "name: agent-ingest" in texto, (
            f"overlay {overlay} não mapeia agent-ingest (usa a imagem do redator)"
        )


def test_overlay_dev_repuxa_imagem(workflow):
    """Tag mutável + IfNotPresent = nó roda código em cache (já aconteceu)."""
    dev = (OVERLAYS / "dev" / "kustomization.yaml").read_text(encoding="utf-8")
    hml = (OVERLAYS / "hml" / "kustomization.yaml").read_text(encoding="utf-8")
    assert "imagePullPolicy: Always" in dev
    assert "imagePullPolicy: Always" in hml
