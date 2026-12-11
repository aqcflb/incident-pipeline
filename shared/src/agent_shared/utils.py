"""
Shared utilities for all agents.
"""
import hashlib
import json
import logging
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from .schemas import PipelineRecord, StatusProcessamento

# Counter para garantir IDs únicos em testes rápidos
_pipeline_id_counter = 0


def setup_logging(level: str = "INFO", agent_name: str = "agent") -> logging.Logger:
    """Configura logging estruturado JSON para Loki."""
    logger = logging.getLogger(agent_name)
    logger.setLevel(getattr(logging, level.upper()))

    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            '{"timestamp": "%(asctime)s", "level": "%(levelname)s", '
            '"agent": "%(name)s", "message": "%(message)s"}'
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)

    return logger


def gerar_pipeline_id(conteudo: str) -> str:
    """Gera ID único para o pipeline baseado no hash do conteúdo + timestamp + counter."""
    global _pipeline_id_counter
    _pipeline_id_counter += 1
    hash_curto = hashlib.sha256(conteudo.encode()).hexdigest()[:12]
    timestamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f")[:-3]  # milissegundos
    return f"pipe-{timestamp}-{hash_curto}-{_pipeline_id_counter:04d}"


def caminho_record(artefato: str | Path) -> Path:
    """
    Record sidecar de um artefato (B-03).

    A cadeia, para bruto_001.txt:
        bruto_001_limpo.txt                    <- consumido pelo triador
        bruto_001_limpo.record.json            <- sidecar com o pipeline_id
        bruto_001_limpo.classificacao.json
        bruto_001_limpo.classificacao.analise.json
        bruto_001_limpo.classificacao.handoff.json

    Qualquer sufixo derivado do MESMO stem aponta para o mesmo record, então
    nenhuma etapa precisa receber o caminho do record explicitamente.
    """
    artefato = Path(artefato)
    nome = artefato.name
    # Ordem importa: o mais específico primeiro.
    for sufixo in (
        ".classificacao.analise.json",
        ".classificacao.handoff.json",
        ".classificacao.json",
        ".analise.json",
    ):
        if nome.endswith(sufixo):
            base = nome[: -len(sufixo)]
            return artefato.with_name(f"{base}.record.json")

    if nome.endswith(".record.json"):
        return artefato

    if nome.endswith("_limpo.txt"):
        return artefato.with_name(f"{nome[: -len('.txt')]}.record.json")

    if nome.endswith(".txt"):
        return artefato.with_name(f"{nome[: -len('.txt')]}_limpo.record.json")

    return artefato.with_name(f"{artefato.stem}.record.json")


def ler_pipeline_id(artefato: str | Path) -> str | None:
    """
    pipeline_id do record sidecar, se existir. None quando não há record.

    Usado para CORRELACIONAR as etapas; a ausência não é erro (o artefato pode
    ter vindo de fora do pipeline), então quem chama deve gerar um id novo.
    """
    caminho = caminho_record(artefato)
    if not caminho.exists():
        return None
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        valor = dados.get("pipeline_id")
        return str(valor) if valor else None
    except (json.JSONDecodeError, OSError):
        return None


def atualizar_record_sidecar(artefato: str | Path, **campos: Any) -> bool:
    """
    Atualiza o record sidecar do artefato com status e campos de etapa.

    Devolve False quando não existe record (nada a fazer). Best-effort: uma
    falha aqui não pode derrubar o processamento do incidente, porque o
    artefato principal já foi gravado.
    """
    caminho = caminho_record(artefato)
    if not caminho.exists():
        return False
    try:
        record = carregar_json(caminho, PipelineRecord)
        record = atualizar_pipeline_record(record, **campos)
        salvar_json(caminho, record)
        return True
    except Exception:  # noqa: BLE001 - sidecar é auditoria, não caminho crítico
        return False


def salvar_json(caminho: str | Path, dados: dict | BaseModel) -> None:
    """
    Salva dados como JSON formatado, de forma ATÔMICA.

    O JSON é o canal entre agentes: o próximo watcher pode abrir o arquivo a
    qualquer instante. Escrever direto no destino expõe um arquivo pela metade
    (JSONDecodeError no consumidor, que então pula o incidente). Aqui a escrita
    vai para um temporário no mesmo diretório e é publicada com os.replace,
    que é atômico dentro do mesmo filesystem.
    """
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)

    if hasattr(dados, "model_dump"):
        dados = dados.model_dump(mode="json")

    fd, tmp = tempfile.mkstemp(dir=str(caminho.parent), prefix=f".{caminho.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False, indent=2, default=str)
        os.replace(tmp, caminho)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def carregar_json(caminho: str | Path, modelo: type | None = None) -> Any:
    """Carrega JSON e opcionalmente valida com Pydantic."""
    with open(caminho, "r", encoding="utf-8") as f:
        dados = json.load(f)

    if modelo and hasattr(modelo, "model_validate"):
        return modelo.model_validate(dados)
    return dados


def atualizar_pipeline_record(
    record: PipelineRecord,
    status: StatusProcessamento,
    **campos: Any
) -> PipelineRecord:
    """Atualiza um PipelineRecord com novo status e campos."""
    record.status = status
    record.atualizado_em = datetime.now(UTC)
    for k, v in campos.items():
        if hasattr(record, k):
            setattr(record, k, v)
    return record


# ===================== Redaction Patterns =====================

# Ordem importa: patterns mais específicos primeiro
PADROES_SENSIVEIS_DEFAULT = [
    # JWT (deve vir antes de token genérico) - matcha JWT puro ou prefixado
    (r"(?i)(?:token\s*[:=]\s*)?(eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)", "jwt"),
    # Senhas
    (r"(?i)(senha|password|pwd|pass)\s*[:=]\s*[^\s]+", "senha"),
    # Tokens específicos (access_token, refresh_token, api_key, apikey)
    (r"(?i)(access_token|refresh_token|api_key|apikey)\s*[:=]\s*[^\s]+", "token"),
    # Token genérico (não JWT)
    (r"(?i)token\s*[:=]\s*(?![A-Za-z0-9_-]*\.[A-Za-z0-9_-]*\.)[^\s]+", "token"),
    # Secrets
    (r"(?i)(secret|client_secret)\s*[:=]\s*[^\s]+", "secret"),
    # Keytab / Kerberos
    (r"(?i)keytab\s*[:=]\s*[^\s]+", "keytab"),
    # AWS
    (r"AKIA[0-9A-Z]{16}", "aws_access_key"),
    (r"(?i)aws_secret_access_key\s*[:=]\s*[^\s]+", "aws_secret"),
    # Database URLs
    (r"(?i)(postgres|mysql|mongodb|redis)://[^:]+:[^@]+@", "db_url"),
    # Generic key=value patterns
    (r"(?i)(private_key|ssh_key|cert)\s*[:=]\s*[^\s]+", "private_key"),
]


def compilar_padroes(padroes_customizados: list[str] | None = None) -> list[tuple[re.Pattern, str]]:
    """Compila regex patterns para redação."""
    padroes = [(re.compile(p, re.IGNORECASE), label) for p, label in PADROES_SENSIVEIS_DEFAULT]

    if padroes_customizados:
        for p in padroes_customizados:
            try:
                padroes.append((re.compile(p, re.IGNORECASE), "custom"))
            except re.error:
                pass  # Ignora patterns inválidos

    return padroes


def redatar_texto(texto: str, padroes: list[tuple[re.Pattern, str]] | None = None) -> tuple[str, list[str]]:
    """
    Remove dados sensíveis do texto.

    Returns:
        tuple: (texto_redatado, lista_de_labels_redatados)
    """
    if padroes is None:
        padroes = compilar_padroes()

    redacoes = []
    resultado = texto

    for pattern, label in padroes:
        matches = pattern.findall(resultado)
        if matches:
            # Se o pattern tem grupos, findall retorna tuplas; pega o grupo relevante
            if matches and isinstance(matches[0], tuple):
                # Para JWT, o grupo 1 é o token JWT
                redacoes.extend([label] * len(matches))
            else:
                redacoes.extend([label] * len(matches))
            resultado = pattern.sub(f"[REDACTED:{label.upper()}]", resultado)

    return resultado, redacoes