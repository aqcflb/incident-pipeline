# ADRs — Architecture Decision Records

O que foi **decidido** e o que está **implementado** são coisas diferentes.
Esta tabela diz qual é qual, verificada em 2026-12 contra `k8s/` e `charts/`.

| ADR | Assunto | Decisão | Implementação |
|---|---|---|---|
| [001](001-microservicos-agentes-independentes.md) | Micro-agentes independentes | Aceito | ✅ em produção |
| [002](002-comunicacao-arquivos-s3-kafka.md) | Comunicação por arquivos (+S3/Kafka) | Aceito | ✅ arquivos em PVC · ⛔ S3/Kafka |
| [003](003-armazenamento-s3-loki-postgres.md) | S3 + Loki + Postgres | Proposto (Fase 2) | ⛔ nada disso |
| [004](004-seguranca-rbac-secrets.md) | RBAC + Secrets | Aceito | ⚠️ parcial (ver ADR) |
| [005](005-escalabilidade-hpa-keda.md) | HPA + KEDA | Proposto | ⛔ réplicas estáticas |

Legenda: ✅ implementado · ⚠️ parcial · ⛔ não implementado.

## Por que esta tabela existe

Um ADR marcado só "Aceito" foi lido como "está em vigor": durante meses o
README anunciou HPA por agente, Postgres para metadados e S3 para objetos —
nenhum dos três existia. Quem avaliou o projeto com base nisso avaliou outro
projeto.

Regra daqui para frente: **todo ADR diz no `## Status` o que está pronto e o
que não está**, com a data da verificação. Quando a implementação muda, o ADR
muda junto — no mesmo commit.
