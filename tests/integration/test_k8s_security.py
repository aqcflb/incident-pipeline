"""
Testes de postura de segurança nos manifests Kubernetes e Dockerfiles.

Usa apenas stdlib (sem PyYAML) para rodar no job test-integration do CI.
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
K8S_BASE = RAIZ / "k8s" / "base"
AGENTES = ("redator", "triador", "especialista", "handoff")


class TestK8sHardening:
    """Garante least privilege, isolamento de /data/in, PSS e NetworkPolicy."""

    def test_rbac_nao_concede_leitura_de_secrets_nem_automount(self):
        rbac = (K8S_BASE / "rbac.yaml").read_text(encoding="utf-8")
        assert 'resources: ["configmaps", "secrets"]' not in rbac
        assert "kind: Role" not in rbac
        assert rbac.count("automountServiceAccountToken: false") == 4

    def test_deployments_aplicam_pss_e_isolam_data_in(self):
        for agente in AGENTES:
            manifesto = (K8S_BASE / f"{agente}-deployment.yaml").read_text(encoding="utf-8")
            assert "automountServiceAccountToken: false" in manifesto, agente
            assert "allowPrivilegeEscalation: false" in manifesto, agente
            assert "readOnlyRootFilesystem: true" in manifesto, agente
            assert "type: RuntimeDefault" in manifesto, agente
            assert "- ALL" in manifesto, agente
            assert 'value: "DEBUG"' not in manifesto, agente

            if agente == "redator":
                assert "subPath: in" in manifesto
            else:
                assert "subPath: in" not in manifesto, (
                    f"{agente} não pode montar /data/in (contém logs brutos)"
                )

    def test_networkpolicy_registrada_e_default_deny(self):
        netpol = (K8S_BASE / "networkpolicy.yaml").read_text(encoding="utf-8")
        kustom = (K8S_BASE / "kustomization.yaml").read_text(encoding="utf-8")
        assert "networkpolicy.yaml" in kustom
        assert "name: default-deny-all" in netpol
        assert "name: allow-egress-especialista" in netpol
        assert "name: allow-egress-handoff" in netpol
        assert "component: redator" not in netpol

    def test_dockerfiles_usam_multistage_sem_gcc_no_runtime(self):
        for agente in AGENTES:
            df = (RAIZ / "agents" / agente / "Dockerfile").read_text(encoding="utf-8")
            estagios = df.split("FROM python:3.11-slim")
            assert len(estagios) == 3, f"{agente}/Dockerfile precisa de build multi-stage"
            runtime = estagios[2]
            assert "gcc" not in runtime, f"{agente}/Dockerfile não deve instalar gcc no runtime"
            assert "USER appuser" in runtime
