"""
Contrato de CI da fase 3 do plano de segurança (S-06).

Trava, por teste, o que o workflow DEVE conter — o CI não pode regredir para
tags móveis, permissions amplas, ou perder a varredura de segredos. Baseado no
padrão de `tests/integration/test_ci_contrato.py` (sem PyYAML: parsing por
texto, o suficiente para as invariants).
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
CI = RAIZ / ".github" / "workflows" / "ci-cd.yaml"
CI_TEXTO = CI.read_text()

# Todas as actions usadas nos workflows, com o SHA mínimo esperado (prefixo).
ACTIONS_FIXADAS = {
    "actions/checkout": "11d5960a326750d5838078e36cf38b85af677262",
    "actions/setup-python": "a26af69be951a213d495a4c3e4e4022e16d87065",
    "codecov/codecov-action": "ab904c41d6ece82784817410c45d8b8c02684457",
    "docker/setup-buildx-action": "8d2750c68a42422c14e847fe6c8ac0403b4cbd6f",
    "docker/login-action": "c94ce9fb468520275223c153574b00df6fe4bcc9",
    "docker/metadata-action": "c299e40c65443455700f0fdfc63efafe5b349051",
    "docker/build-push-action": "ca052bb54ab0790a636c9b5f226502c73d547a25",
    "azure/setup-helm": "bf6a7d304bc2fdb57e0331155b7ebf2c504acf0a",
    "gitleaks/gitleaks-action": "dcedce43c6f43de0b836d1fe38946645c9c638dc",
    "aquasecurity/trivy-action": "57a97c7e7821a5776cebc9bb87c984fa69cba8f1",
}


class TestActionsFixadasPorSha:
    """Fase 3: actions por SHA, não por tag móvel."""

    def test_nenhuma_action_por_tag_movel(self):
        import re

        por_tag = [
            linha.strip()
            for linha in CI_TEXTO.splitlines()
            if re.search(r"uses:\s*\S+@v\d", linha)
        ]
        assert not por_tag, f"actions por tag móvel no CI: {por_tag}"

    def test_todas_as_actions_conhecidas_estao_por_sha(self):
        for acao, sha in ACTIONS_FIXADAS.items():
            assert f"uses: {acao}@{sha}" in CI_TEXTO, (
                f"{acao} não está fixada no SHA {sha[:12]}… (S-06)"
            )


class TestPermissionsMinimas:
    def test_permissions_global_read_only(self):
        """A permissão global do workflow é `contents: read` (least privilege)."""
        assert "permissions:\n  contents: read" in CI_TEXTO

    def test_build_tem_só_packages_write(self):
        """O job de build amplia SO para packages; não pede contents: write."""
        # Depois do comentário "Build & Push Images" começa o job de verdade.
        secao = CI_TEXTO.split("Build & Push Images")[1].split("strategy:")[0]
        assert "packages: write" in secao
        assert "contents: write" not in secao


class TestVarreruraDeSecretosNoCI:
    def _secao_build(self) -> str:
        """O trecho do workflow do job build-images, até o strategy."""
        return CI_TEXTO.split("Build & Push Images")[1].split("strategy:")[0]

    def test_job_de_security_scanning_existe(self):
        assert "security-scanning:" in CI_TEXTO, "CI sem varredura de segredos (S-06)"

    def test_gitleaks_no_pipeline(self):
        assert "gitleaks" in CI_TEXTO

    def test_pip_audit_no_pipeline(self):
        assert "pip-audit" in CI_TEXTO

    def test_build_depende_da_varredura(self):
        """Segredo encontrado = imagem não sai (o build espera o job de segurança)."""
        assert "security-scanning" in self._secao_build(), (
            "build-images não espera security-scanning: vazamento não bloqueia"
        )


class TestVarreduraDeImagemNoCI:
    """Fase 3 (S-06): varredura de CVE na imagem antes de publicar."""

    def _secao_scan(self) -> str:
        """O trecho do workflow do job scan-images, até o build & push."""
        return CI_TEXTO.split("scan-images:")[1].split("Build & Push")[0]

    def test_job_de_scan_images_existe(self):
        assert "scan-images:" in CI_TEXTO, "CI sem varredura de imagem (S-06)"

    def test_scan_usa_trivy(self):
        assert "aquasecurity/trivy-action@" in CI_TEXTO

    def test_build_espera_scan_de_imagem(self):
        """CVE crítico/alto na imagem = não publica no registry."""
        secao = CI_TEXTO.split("Build & Push Images")[1].split("strategy:")[0]
        assert "scan-images" in secao, (
            "build-images não espera scan-images: imagem vulnerável é publicada"
        )

    def test_scan_bloqueia_cve_alto(self):
        """A varredura tem exit-code 1 (falha o job em CVE crítico/alto)."""
        secao = self._secao_scan()
        assert 'exit-code: "1"' in secao
        assert "severity: CRITICAL,HIGH" in secao

    def test_scan_nao_publica_imagem(self):
        """O scan constrói sem publicar: nada vai ao registry antes do veredito."""
        assert "push: false" in self._secao_scan()
