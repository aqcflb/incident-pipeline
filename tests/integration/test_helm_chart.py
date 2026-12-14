"""
Valida invariantes do chart Helm GitOps-ready em charts/incident-pipeline/.

Usa stdlib por padrão (roda no CI mesmo sem o binário `helm`) e executa
`helm lint` + `helm template` automaticamente quando `helm` está no PATH.
"""
import shutil
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
CHART = RAIZ / "charts" / "incident-pipeline"
TEMPLATES = CHART / "templates"


class TestHelmChart:
    """Garante boas práticas de GitOps e segurança no chart Helm."""

    def test_chart_nao_gera_secret_vazio(self):
        """Secrets devem vir de existingSecret (SealedSecrets/Vault), nunca do chart."""
        for tpl in TEMPLATES.glob("*.yaml"):
            conteudo = tpl.read_text(encoding="utf-8")
            assert "kind: Secret" not in conteudo, f"{tpl.name} não deve declarar kind: Secret"

    def test_values_declara_existing_secret_e_pss(self):
        values = (CHART / "values.yaml").read_text(encoding="utf-8")
        assert 'existingSecret: "agent-secrets"' in values
        assert "readOnlyRootFilesystem: true" in values
        assert "allowPrivilegeEscalation: false" in values
        assert "type: RuntimeDefault" in values
        assert "redactionPatternsConfigMap:" in values
        assert "especialistaKbConfigMap:" in values

    def test_templates_isolam_data_in_e_desabilitam_automount(self):
        deployments = (TEMPLATES / "deployments.yaml").read_text(encoding="utf-8")
        sas = (TEMPLATES / "serviceaccount.yaml").read_text(encoding="utf-8")
        assert "automountServiceAccountToken: false" in sas
        assert deployments.count("automountServiceAccountToken: false") == 4
        # Apenas agent-redator monta subPath: in nos deployments dos 4 agentes
        assert deployments.count("subPath: in") == 1

    def test_pods_tem_anotacoes_de_scrape(self):
        """Sem `prometheus.io/scrape` o /metrics nunca é coletado (regressão B-10).

        Vale para os 4 watchers. O ingest expõe só /health, então anotá-lo
        faria o Prometheus scrapear um 404.
        """
        deployments = (TEMPLATES / "deployments.yaml").read_text(encoding="utf-8")
        ingest = (TEMPLATES / "ingest.yaml").read_text(encoding="utf-8")
        assert deployments.count("prometheus.io/scrape") == 4
        assert "prometheus.io/scrape" not in ingest

    def test_ingest_ligado_por_padrao(self):
        """A porta de entrada não pode depender de `--set ingest.enabled=true`."""
        values = (CHART / "values.yaml").read_text(encoding="utf-8")
        bloco = values.split("ingest:", 1)[1].split("\nmetrics:", 1)[0]
        assert "enabled: true" in bloco, "ingest deve vir ligado por padrão"

    def test_helm_lint_e_template_quando_disponivel(self):
        helm = shutil.which("helm")
        if not helm:
            return
        lint = subprocess.run(
            [helm, "lint", str(CHART)],
            check=False,
            capture_output=True,
            text=True,
        )
        assert lint.returncode == 0, lint.stdout + lint.stderr

        render = subprocess.run(
            [
                helm,
                "template",
                "incident-pipeline",
                str(CHART),
                "--set",
                "ingest.enabled=true",
                "--set",
                "metrics.serviceMonitor.enabled=true",
                "--set",
                "customConfig.redactionPatternsConfigMap=custom-patterns",
                "--set",
                "customConfig.triadorKeywordsConfigMap=custom-keywords",
                "--set",
                "customConfig.especialistaKbConfigMap=custom-kb",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        assert render.returncode == 0, render.stderr
        assert "kind: ServiceMonitor" in render.stdout
        assert "name: agent-ingest" in render.stdout
        assert "kind: Secret" not in render.stdout
