"""
Contrato de imagens e ambientes do CI/CD.

Modelo (2026-12): o NOME DA BRANCH não é o nome do ambiente. O ambiente é o
nome da imagem publicada.

    main    -> imagem `demo`          overlay hml   (hml/demo)
    dev     -> imagem `dev-<sha7>`    overlay dev   (development)
    tag v*  -> imagem `<versão>` + `production`   overlay prod

`production` só anda em tag ESTÁVEL: `v1.0.0-beta.1` publica a versão mas não
promove.

Estes testes existem porque cada peça já quebrou uma vez:

- `type=sha,prefix={{branch}}-` gerou "-5e947f8" (referência inválida) em push
  de tag e derrubou o release;
- `flavor: latest=auto` (default) publicava `latest` em QUALQUER tag;
- `environment: ${{ matrix.x }}` não existe no GitHub: as três pernas da
  matriz convergiam para o mesmo environment e os secrets por ambiente não
  eram lidos. Deploy agora é um job estático por ambiente;
- os overlays de hml/prod não mapeavam `agent-ingest`.

Nada disso aparece em teste de unidade do código: é contrato de pipeline.
"""
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
WORKFLOW = RAIZ / ".github" / "workflows" / "ci-cd.yaml"
OVERLAYS = RAIZ / "k8s" / "overlays"
AGENTES = ("redator", "triador", "especialista", "handoff")

# branch/tag -> (job de deploy, environment, overlay, secret)
DEPLOYS = {
    "deploy-dev": ("refs/heads/dev", "development", "dev", "KUBECONFIG_DEV"),
    "deploy-hml": ("refs/heads/main", "hml", "hml", "KUBECONFIG_HML"),
    "deploy-prod": ("refs/tags/v", "production", "prod", "KUBECONFIG_PROD"),
}


@pytest.fixture(scope="module")
def workflow() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _codigo(texto: str) -> str:
    """Remove linhas de comentário (o YAML tem comentários que citam o próprio bug)."""
    return "\n".join(ln for ln in texto.splitlines() if not ln.strip().startswith("#"))


# --------------------------------------------------------------------------
# Tags de imagem
# --------------------------------------------------------------------------


def test_main_publica_imagem_demo(workflow):
    """`main` NÃO publica `latest`: publica a imagem chamada `demo`."""
    linha = next(ln for ln in workflow.splitlines() if "value=demo" in ln)
    assert "refs/heads/main" in linha


def test_latest_desligado_no_flavor(workflow):
    """Sem `latest: false`, o metadata-action publica latest em toda tag."""
    assert "latest=false" in workflow


def test_sha_tag_so_na_branch_dev(workflow):
    """`{{branch}}` é vazio em push de tag -> '-<sha>' = referência inválida."""
    linha = next(ln for ln in workflow.splitlines() if "type=sha,prefix=dev-" in ln)
    assert "refs/heads/dev" in linha
    assert "github.ref_type == 'branch'" in linha


def test_production_so_em_tag_estavel(workflow):
    """Um beta NÃO pode mover o ponteiro de produção."""
    linha = next(ln for ln in workflow.splitlines() if "pattern=production" in ln)
    assert "refs/tags/v" in linha
    assert "contains(github.ref_name, '-')" in linha


# --------------------------------------------------------------------------
# Branches observadas
# --------------------------------------------------------------------------


def test_ci_observa_main_e_dev(workflow):
    """`demo` não é branch; é nome de imagem. O CI observa main e dev."""
    assert "branches: [main, dev]" in workflow
    assert "refs/heads/demo" not in _codigo(workflow), (
        "branch demo não existe; deploy de demo é disparado por main"
    )


# --------------------------------------------------------------------------
# Deploy: estático, por ambiente
# --------------------------------------------------------------------------


def test_deploy_nao_usa_matrix_com_environment_dinamico(workflow):
    """`environment:` e `secrets.X` exigem valor estático no GitHub Actions."""
    codigo = _codigo(workflow)
    assert "environment: ${{" not in codigo, (
        "environment dinâmico não é suportado; use um job por ambiente"
    )
    assert "secrets[" not in codigo, (
        "secrets[dinâmico] não é suportado; use env: estático por job"
    )


def _bloco_do_job(workflow: str, job: str) -> str:
    """Texto do job, do cabeçalho até o próximo job de mesmo nível."""
    inicio = workflow.index(f"  {job}:")
    resto = workflow[inicio + len(f"  {job}:"):]
    proximo = re.search(r"^  [a-z][a-z0-9-]*:$", resto, re.MULTILINE)
    return resto[: proximo.start()] if proximo else resto


def test_cada_ambiente_tem_job_proprio_com_secret_e_overlay(workflow):
    """Cada job estático precisa do environment, do secret e do overlay certos.

    Sem PyYAML: o job de integração do CI não instala e o contrato é stdlib.
    """
    for job, (ref, environment, overlay, secret) in DEPLOYS.items():
        bloco = _bloco_do_job(workflow, job)
        assert f"environment: {environment}" in bloco, (
            f"{job}: environment deve ser '{environment}'"
        )
        assert ref in bloco, f"{job}: deve disparar em {ref}"
        assert f"secrets.{secret}" in bloco, f"{job}: falta secrets.{secret}"
        assert (OVERLAYS / overlay / "kustomization.yaml").exists(), (
            f"overlay {overlay} não existe"
        )


def test_prod_nao_promove_prerelease(workflow):
    """Guarda dupla: o job de prod também recusa tag com hífen."""
    bloco = _bloco_do_job(workflow, "deploy-prod")
    assert "contains(github.ref_name, '-')" in bloco


# --------------------------------------------------------------------------
# Overlays
# --------------------------------------------------------------------------


@pytest.mark.parametrize("overlay", ["dev", "hml", "prod"])
def test_overlay_mapeia_agent_ingest(overlay):
    """O ingest usa a imagem do redator; sem entrada própria, fica na tag do base."""
    texto = (OVERLAYS / overlay / "kustomization.yaml").read_text(encoding="utf-8")
    assert "name: agent-ingest" in texto, f"overlay {overlay} não mapeia agent-ingest"


@pytest.mark.parametrize("overlay", ["dev", "hml"])
def test_tags_moveis_repuxam_imagem(overlay):
    """Tag mutável + IfNotPresent = nó roda código em cache (já aconteceu)."""
    texto = (OVERLAYS / overlay / "kustomization.yaml").read_text(encoding="utf-8")
    assert "imagePullPolicy: Always" in texto
