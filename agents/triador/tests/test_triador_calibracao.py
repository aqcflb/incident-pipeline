"""
Testes de calibração de confiança (B-11) e palavras-chave customizáveis do Triador.
"""
import json

from agent_shared.schemas import AgenteRole, Dominio, TriadorConfig

from triador.main import PALAVRAS_CHAVE_DOMINIO, TriadorAgent


class TestTriadorCalibracao:
    """Garante confiança calibrada sem punir domínios com vocabulário grande."""

    def _agent(self, path: str | None = None) -> TriadorAgent:
        return TriadorAgent(
            TriadorConfig(
                role=AgenteRole.TRIADOR,
                input_path="/tmp/in.txt",
                output_path="/tmp/out.json",
                palavras_chave_path=path,
            )
        )

    def test_dominio_claro_com_vocabulario_grande_atinge_confianca_alta(self):
        """Kubernetes tem 30+ keywords; 4 hits claros devem passar do threshold 0.7."""
        agent = self._agent()
        texto = "kubectl: pod api-0 em CrashLoopBackOff no deployment api (kubelet OOMKilled)"
        dominio, confianca, _ = agent._classificar_keyword(texto)

        assert dominio == Dominio.KUBERNETES
        assert confianca >= 0.7

    def test_empate_entre_dominios_marca_ambiguo(self):
        """Quando dois domínios empatam em hits, a confiança cai abaixo de 0.7."""
        agent = self._agent()
        texto = "Erro envolvendo pod deployment e hdfs namenode"
        _dominio, confianca, _ = agent._classificar_keyword(texto)

        assert confianca < 0.7

    def test_carrega_palavras_chave_customizadas_sem_mutar_global(self, tmp_path):
        """Permite adicionar termos de ferramentas específicas (ex.: Trino, Iceberg) via JSON."""
        arq = tmp_path / "keywords.json"
        arq.write_text(
            json.dumps(
                {
                    "database": ["trino", "presto", "coordinator"],
                    "hadoop": ["iceberg", "metastore"],
                }
            ),
            encoding="utf-8",
        )
        globais_antes = list(PALAVRAS_CHAVE_DOMINIO[Dominio.DATABASE])

        agent = self._agent(path=str(arq))
        assert PALAVRAS_CHAVE_DOMINIO[Dominio.DATABASE] == globais_antes

        dominio, confianca, tags = agent._classificar_keyword(
            "Trino coordinator falhou ao consultar query no catalogo"
        )
        assert dominio == Dominio.DATABASE
        assert confianca >= 0.7
        assert "trino" in tags
        assert "coordinator" in tags
