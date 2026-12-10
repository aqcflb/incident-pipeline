"""
Laço de polling compartilhado pelos watchers dos agentes (Fase 1).

Os quatro agentes da Fase 1 coordenam-se por arquivos em um PVC: cada um
observa um diretório, pega arquivos que casam com um glob, processa e grava a
saída no mesmo diretório. Este módulo concentra o laço para que as quatro
implementações não divirjam em comportamento.

O que ele garante além do `while True: for path in glob(...)` original:

1. **Idempotência**: o estado de "já processado" vai para disco
   (`EstadoProcessados`), então reiniciar o pod não reprocessa a fila inteira.
2. **Ordem**: `deve_processar` permite segurar um arquivo que ainda não está
   pronto (ex.: classificação ambígua cuja análise o especialista ainda não
   gravou) sem marcá-lo como processado.
3. **Backoff em falha**: um arquivo que derruba o agente não é retentado a cada
   2s para sempre; a espera cresce até um teto, e o arquivo continua na fila.
4. **Health**: sobe o endpoint `/health` que as probes de k8s e o HEALTHCHECK
   do Dockerfile procuram.
"""
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .health import iniciar_health_server
from .leases import TTL_LEASE_DEFAULT, RegistroLeases
from .state import EstadoProcessados, chave_arquivo

MAX_BACKOFF_SEGUNDOS = 60


class Varredura:
    """
    Uma varredura do diretório: aplica filtro, idempotência e backoff.

    Separada do laço para poder ser exercitada em teste sem `sleep` infinito.
    """

    def __init__(
        self,
        agent_name: str,
        diretorio: str | Path,
        padrao: str,
        processar: Callable[[Path], Any],
        estado: EstadoProcessados,
        deve_processar: Callable[[Path], bool] | None = None,
        extra_chave: Callable[[Path], str] | None = None,
        logger: logging.Logger | None = None,
        leases: RegistroLeases | None = None,
    ):
        self.agent_name = agent_name
        self.diretorio = Path(diretorio)
        self.padrao = padrao
        self.processar = processar
        self.estado = estado
        self.deve_processar = deve_processar
        self.extra_chave = extra_chave
        self.log = logger or logging.getLogger(f"{agent_name}-watcher")
        # None = sem coordenação entre réplicas (uma réplica só). Ver B-01.
        self.leases = leases

        self.processados_sessao = 0
        self.falhas_sessao = 0
        self.ultimo_processamento: str | None = None
        # chave -> instante em que a próxima tentativa é permitida
        self._aguardar_ate: dict[str, float] = {}
        self._tentativas: dict[str, int] = {}

    def _registrar_falha(self, caminho: Path, erro: Exception, etapa: str) -> None:
        """Conta a falha e agenda nova tentativa com backoff exponencial."""
        self.falhas_sessao += 1
        try:
            chave = chave_arquivo(caminho, self.extra_chave(caminho) if self.extra_chave else "")
        except OSError:
            chave = str(caminho)  # nem hash dá para calcular; backoff pelo nome
        n = self._tentativas.get(chave, 0) + 1
        self._tentativas[chave] = n
        espera = min(2 ** n, MAX_BACKOFF_SEGUNDOS)
        self._aguardar_ate[chave] = time.monotonic() + espera
        self.log.error(
            "falha (%s) em %s (tentativa %d, nova tentativa em %ds): %s",
            etapa, caminho, n, espera, erro,
        )

    def stats(self) -> dict[str, Any]:
        return {
            "processados_nesta_sessao": self.processados_sessao,
            "falhas_nesta_sessao": self.falhas_sessao,
            "arquivos_conhecidos": len(self.estado),
            "ultimo_processamento": self.ultimo_processamento,
            "em_espera_de_retry": len(self._aguardar_ate),
        }

    def executar(self) -> int:
        """Processa o que estiver pronto. Devolve quantos arquivos foram processados."""
        processados_agora = 0
        for caminho in sorted(self.diretorio.glob(self.padrao)):
            if not caminho.is_file():
                continue

            if self.deve_processar is not None:
                try:
                    pronto = self.deve_processar(caminho)
                except Exception as e:  # noqa: BLE001 - filtro não pode matar a varredura
                    # Filtro quebrado (ex.: JSON truncado do produtor) contava
                    # como "pular para sempre": uma linha de warning e o
                    # incidente nunca mais era tentado. Trata como falha
                    # transiente, com backoff, para ele voltar depois.
                    self._registrar_falha(caminho, e, "filtro")
                    continue
                if not pronto:
                    continue

            try:
                extra = self.extra_chave(caminho) if self.extra_chave else ""
                chave = chave_arquivo(caminho, extra)
            except FileNotFoundError:
                continue  # arquivo sumiu entre o glob e o hash
            except OSError as e:
                self.log.warning("nao consegui ler %s: %s", caminho, e)
                continue

            if self.estado.ja_processado(chave):
                continue
            if self._aguardar_ate.get(chave, 0) > time.monotonic():
                continue

            try:
                self.log.info("processando %s", caminho)
                # Reivindicação atômica antes de qualquer efeito externo.
                # Com 2+ réplicas no mesmo PVC, sem isto as duas chamariam o
                # canal de saída e o incidente viraria dois tickets (B-01).
                lease = self.leases.reivindicar(chave) if self.leases else None
                if self.leases is not None and lease is None:
                    self.log.debug("lease ocupado por outra replica: %s", caminho)
                    continue
                try:
                    self.processar(caminho)
                finally:
                    if lease is not None:
                        lease.liberar()
            except Exception as e:  # noqa: BLE001 - agente pode falhar em qualquer coisa
                self._registrar_falha(caminho, e, "processamento")
                continue

            self.estado.marcar(chave)
            self.processados_sessao += 1
            processados_agora += 1
            self.ultimo_processamento = time.strftime("%Y-%m-%dT%H:%M:%S")
            self._aguardar_ate.pop(chave, None)
            self._tentativas.pop(chave, None)
            self.log.info("concluido: %s", caminho)
        return processados_agora


def rodar_watcher(
    agent_name: str,
    diretorio: str | Path,
    padrao: str,
    processar: Callable[[Path], Any],
    estado_path: str | Path,
    deve_processar: Callable[[Path], bool] | None = None,
    extra_chave: Callable[[Path], str] | None = None,
    porta_health: int = 8080,
    intervalo: float = 2.0,
    logger: logging.Logger | None = None,
    ttl_lease: int = TTL_LEASE_DEFAULT,
) -> None:
    """
    Executa o laço de polling até ser interrompido (SIGINT/SIGTERM).

    A repetição termina via KeyboardInterrupt, tratado em `main` de cada watcher.

    Args:
        agent_name: nome usado no log e no /health.
        diretorio: diretório observado.
        padrao: glob dos arquivos de entrada (ex.: ``bruto*.txt``).
        processar: função que processa um arquivo; exceção = falha temporária.
        estado_path: JSON persistente de arquivos já processados.
        deve_processar: filtro opcional; retornar False adia sem marcar.
        extra_chave: componente extra da chave de deduplicação.
        porta_health: porta do endpoint /health.
        intervalo: segundos entre varreduras.
        logger: logger do agente (default: logger raiz do módulo).
        ttl_lease: validade do lease por arquivo. Um pod morto durante o
            processamento deixa o arquivo reivindicável de novo após este tempo.
    """
    log = logger or logging.getLogger(f"{agent_name}-watcher")
    diretorio = Path(diretorio)
    diretorio.mkdir(parents=True, exist_ok=True)

    # Leases ficam ao lado do estado, no mesmo volume (o PVC é o ponto de
    # coordenação entre réplicas). Sem isso, 2+ réplicas do mesmo agente
    # processariam o mesmo arquivo e duplicariam o efeito externo (B-01).
    estado_path = Path(estado_path)
    leases = RegistroLeases(estado_path.parent / "leases" / agent_name, ttl=ttl_lease)

    varredura = Varredura(
        agent_name=agent_name,
        diretorio=diretorio,
        padrao=padrao,
        processar=processar,
        estado=EstadoProcessados(estado_path),
        deve_processar=deve_processar,
        extra_chave=extra_chave,
        logger=log,
        leases=leases,
    )

    try:
        iniciar_health_server(agent_name, porta_health, varredura.stats)
    except OSError as e:
        log.warning("health server nao iniciou na porta %s: %s", porta_health, e)

    log.info("watcher iniciado: %s casando %r em %s", agent_name, padrao, diretorio)

    varreduras = 0
    while True:
        try:
            varredura.executar()
            varreduras += 1
            # A cada ~30 varreduras (~1 min), varre leases de pods mortos.
            if varreduras % 30 == 0:
                try:
                    removidos = leases.limpar_expirados()
                    if removidos:
                        log.info("leases expirados removidos: %d", removidos)
                except OSError as e:
                    log.warning("falha ao limpar leases: %s", e)
        except Exception as e:  # noqa: BLE001 - o watcher não pode morrer
            # Nada no laço deve matar o watcher; o pior caso é uma varredura perdida.
            log.error("erro na varredura: %s", e)
        time.sleep(intervalo)
