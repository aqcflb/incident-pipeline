# ADR 002: Comunicação via Arquivos + S3 (Eventual Kafka)

## Status
Aceito para a **Fase 1** (arquivos em PVC). S3 + Kafka: **proposto, não implementado**.

Verificado em 2026-12: nenhuma referência a S3 ou Kafka em `k8s/` ou `charts/`, e
`S3_BUCKET` é apenas uma env declarada nos manifests (não lida pelo código).

## Contexto
Agentes independentes precisam trocar dados: bruto.txt → limpo.txt → classificação → análise → handoff.

## Decisão
**Fase 1 (Dev/Staging)**: Comunicação via sistema de arquivos compartilhado (PVC NFS) + JSON para metadados.
**Fase 2 (Produção)**: Migração para S3 (objetos) + Kafka (eventos de coordenação).

## Formato de Troca
- **Dados principais**: Arquivos `.txt` (conteúdo) + `.json` (metadados/record)
- **Pipeline Record**: JSON único que acompanha o fluxo (`pipeline_id` correlação)
- **Schema**: Pydantic models em `shared/schemas.py`

## Justificativa
- **Simplicidade inicial**: Arquivos funcionam localmente e em k8s com PVC compartilhado
- **Durabilidade**: Arquivos persistem falhas de pod
- **Debugging**: Fácil inspecionar `/data/in` e `/data/out`
- **Evolução**: S3/Kafka são drop-in replacements (mesmo contrato)

## Consequências
- Latência maior que gRPC/REST direto (aceitável para batch)
- Necessita lock/coordenação para evitar processamento duplicado
- PVC ReadWriteMany pode ser gargalo (mitigado com S3 na Fase 2)

## Implementação atual da Fase 1 (atualizada)

- **Deduplicação**: `shared/src/agent_shared/state.py` mantém `/data/.state/processed-<agente>.json`
  com chave `(nome do arquivo, sha256 do conteúdo)`, escrita atômica via `os.replace`.
  Restart de pod não reprocessa; conteúdo novo no mesmo nome, sim.
- **Ordenação**: o loop em `agent_shared/watcher.py` aceita um filtro `deve_processar` que adia
  um arquivo sem marcá-lo. O handoff usa isso para esperar a `*.analise.json` do especialista,
  garantindo que o ticket saia com causa raiz.
- **Falhas**: backoff exponencial (2s → 60s) por arquivo, sem descartá-lo.
- **Health**: `/health` por watcher (`agent_shared/health.py`), consumido pelas probes do k8s.

O que ainda justifica a Fase 2 é apenas escala/durabilidade: múltiplas réplicas do mesmo
agente (consumer group) e retenção de artefatos além da vida do cluster. Ver README,
seção "Por que a Fase 1 basta hoje".

## Alternativas Consideradas
1. **gRPC entre agentes**: Baixa latência, mas acoplamento temporal, retry complexo
2. **REST API**: Padronizado, mas requer service discovery, health checks
3. **Kafka only**: Ótimo para eventos, mas overkill para payloads grandes (logs)
4. **Database compartilhada**: ACID, mas schema coupling, connection pooling