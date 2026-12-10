"""
Registro persistente de arquivos já processados (idempotência).

Os watchers da Fase 1 (polling em PVC compartilhado) precisam sobreviver a
restart de pod sem reprocessar tudo. Antes esse estado vivia apenas em um
`set()` na memória do processo; aqui ele é persistido em disco com escrita
atômica.

A chave de deduplicação é (nome do arquivo + hash do conteúdo), então um
arquivo re-escrito com o mesmo conteúdo não é reprocessado, mas um conteúdo
novo no mesmo nome é.
"""
import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

# Limite de entradas por agente (poda os mais antigos). Logs de incidentes são
# pequenos e o PVC tem 5Gi, então 10k chaves (~1 MB) é folgado.
MAX_ENTRADAS_DEFAULT = 10_000


def hash_conteudo(caminho: str | Path) -> str:
    """SHA-256 do conteúdo do arquivo (lido em blocos)."""
    digest = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(65536), b""):
            digest.update(bloco)
    return digest.hexdigest()


def chave_arquivo(caminho: str | Path, extra: str = "") -> str:
    """
    Chave de deduplicação para um arquivo.

    Inclui o nome (para não colidir entre arquivos diferentes) e o hash do
    conteúdo (para reprocessar quando o conteúdo muda). `extra` permite que um
    agente diferencie entradas por estado adicional, ex.: presença da análise.
    """
    caminho = Path(caminho)
    chave = f"{caminho.name}|{hash_conteudo(caminho)}"
    if extra:
        chave = f"{chave}|{extra}"
    return chave


class EstadoProcessados:
    """
    Conjunto persistente de chaves já processadas.

    Uso:
        estado = EstadoProcessados("/data/.state/processed-triador.json")
        chave = chave_arquivo(limpo_path)
        if estado.ja_processado(chave):
            continue
        ... processa ...
        estado.marcar(chave)
    """

    def __init__(self, caminho: str | Path, max_entradas: int = MAX_ENTRADAS_DEFAULT):
        self.caminho = Path(caminho)
        self.max_entradas = max_entradas
        self._chaves: dict[str, str] = {}
        self._carregar()

    def _carregar(self) -> None:
        """Carrega o estado do disco; arquivo ausente ou corrompido = começa vazio."""
        if not self.caminho.exists():
            return
        try:
            dados = json.loads(self.caminho.read_text(encoding="utf-8"))
            chaves = dados.get("chaves", {})
            if isinstance(chaves, dict):
                self._chaves = {str(k): str(v) for k, v in chaves.items()}
        except (json.JSONDecodeError, OSError, AttributeError):
            # Estado corrompido não deve derrubar o watcher: recomputa do zero.
            self._chaves = {}

    def ja_processado(self, chave: str) -> bool:
        return chave in self._chaves

    def marcar(self, chave: str) -> None:
        """Marca como processado e persiste (escrita atômica via rename)."""
        self._chaves[chave] = datetime.now(UTC).isoformat()
        self._podar()
        self._salvar()

    def limpar(self, chave: str) -> None:
        if self._chaves.pop(chave, None) is not None:
            self._salvar()

    def __len__(self) -> int:
        return len(self._chaves)

    def _podar(self) -> None:
        excedente = len(self._chaves) - self.max_entradas
        if excedente <= 0:
            return
        # dict preserva ordem de inserção: remove os mais antigos.
        for chave in list(self._chaves)[:excedente]:
            del self._chaves[chave]

    def _salvar(self) -> None:
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {"versao": 1, "chaves": self._chaves},
            ensure_ascii=False,
            indent=2,
        )
        # tmp no mesmo diretório garante que os.replace seja atômico.
        fd, tmp = tempfile.mkstemp(dir=str(self.caminho.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
            os.replace(tmp, self.caminho)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
