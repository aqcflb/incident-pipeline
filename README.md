# Incident Pipeline

[![CI](https://github.com/iamcflb/incident-pipeline/actions/workflows/ci-cd.yaml/badge.svg)](https://github.com/iamcflb/incident-pipeline/actions/workflows/ci-cd.yaml)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Kubernetes](https://img.shields.io/badge/k8s-1.28+-blue.svg)](https://kubernetes.io/)

> **Pipeline de processamento de incidentes técnicos** — Ingest → Sanitização → Classificação → Análise de Causa Raiz → Handoff (Jira/Slack/Email)

**Documentação:** [Guia de uso](docs/guia-de-uso.md) · [ADRs](docs/adr/) · [Backlog](docs/backlog.md) · [Contribuir](CONTRIBUTING.md) · [Segurança](SECURITY.md) · [Retomar ambiente](ops/COMO-RETOMAR.md)

---

## 🎯 Visão Geral

Sistema de micro-agentes independentes para processamento automatizado de logs/erros técnicos:

```
┌─────────────┐    ┌─────────────┐    ┌─────────────┐    ┌─────────────┐    ┌─────────────┐
│   BRUTO     │───▶│  REDATOR    │───▶│  TRIADOR    │───▶│ESPECIALISTA │───▶│  HANDOFF    │
│  (logs/     │    │ (sanitiza   │    │ (classifica │    │ (causa raiz │    │ (Jira/Slack/│
│  erros)     │    │  senhas/    │    │  domínio,   │    │  + solução) │    │  Email)     │
│             │    │  tokens)    │    │  severidade)│    │             │    │             │
└─────────────┘    └─────────────┘    └─────────────┘    └─────────────┘    └─────────────┘
```

### Fluxo de Dados

| Etapa | Agente | Input | Output | Responsabilidade |
|-------|--------|-------|--------|------------------|
| 1 | **Redator** | `bruto*.txt` | `*_limpo.txt` + `.record.json` | Remove segredos (senhas, tokens, JWT, chaves AWS, URLs DB) |
| 2 | **Triador** | `*_limpo.txt` | `*_limpo.classificacao.json` | Classifica domínio (Airflow, K8s, Hadoop, Spark, Kafka, DB, Network, Security), severidade, ambiguidade |
| 3 | **Especialista** | `*_limpo.classificacao.json` (se ambíguo) | `*_limpo.classificacao.analise.json` | Causa raiz, solução sugerida, ações imediatas/preventivas, referências (runbooks) |
| 4 | **Handoff** | `*_limpo.classificacao.json` + análise | `*_limpo.classificacao.handoff.json` | Cria issue Jira, posta no Slack, envia Email/Teams |

---

## 🏗️ Arquitetura

### Micro-agentes (Deploy Independente)

| Agente | Linguagem | Port | Recursos (dev) | Recursos (prod) | Escala |
|--------|-----------|------|----------------|-----------------|--------|
| **Redator** | Python 3.11 | 8080 | 50m CPU / 64Mi RAM | 200m CPU / 256Mi RAM | HPA (CPU + queue depth) |
| **Triador** | Python 3.11 | 8080 | 50m CPU / 128Mi RAM | 200m CPU / 512Mi RAM | HPA + KEDA (Kafka) |
| **Especialista** | Python 3.11 | 8080 | 100m CPU / 256Mi RAM | 500m CPU / 1Gi RAM | HPA (limitado por custo LLM) |
| **Handoff** | Python 3.11 | 8080 | 50m CPU / 128Mi RAM | 200m CPU / 512Mi RAM | HPA + PriorityClass |

### Comunicação

- **Fase 1 (atual, dev e produção de baixa escala)**: Arquivos em PVC compartilhado (`/data/in`, `/data/out`) + polling watchers
- **Fase 2 (quando houver demanda concreta)**: S3 (objetos) + Kafka (eventos de coordenação)
- **Contrato**: Schemas Pydantic em `shared/src/agent_shared/schemas.py` (single source of truth)

### Por que a Fase 1 basta hoje

S3 e Kafka são roadmap, não pré-requisito. O que a Fase 1 já resolve:

- **Idempotência persistente**: cada watcher guarda em `/data/.state/*.json` o que já processou
  (nome + hash do conteúdo), com escrita atômica. Reiniciar o pod **não** reprocessa a fila —
  o `set()` em memória do código original reprocessava tudo.
- **Ordem garantida**: o handoff de um incidente ambíguo só dispara quando a análise do
  especialista existe no disco, então o ticket nunca sai sem causa raiz.
- **Retry com backoff**: um arquivo que derruba o agente é retentado com espera crescente
  (até 60s), em vez de a cada 2s para sempre.
- **Health real**: cada watcher sobe `/health` (stdlib, sem dependência nova), usado pelas
  probes de liveness/readiness do k8s e pelo `HEALTHCHECK` da imagem.

O que a Fase 1 **não** faz, e por isso S3/Kafka continuam no roadmap:

| Limitação | Quando dói | Solução |
|-----------|-----------|---------|
| PVC `ReadWriteOnce` (`k8s/base/pvc.yaml`) | montar o mesmo volume em pods de agentes em nodes diferentes | RWX (NFS/CEPH) ou S3 |
| Estado por agente, não compartilhado | duas réplicas do mesmo agente | fila (Kafka) com consumer group |
| Artefatos morrem com o cluster (`local-path`) | retenção/auditoria de longo prazo | S3 com lifecycle (ADR 003) |

Nenhum desses três é bloqueio para o uso atual (um agente por etapa, cluster único).

### Storage

| Dado | Storage | Retenção |
|------|---------|----------|
| Arquivos brutos/processados | S3 (MinIO/CEPH/AWS) | 30d hot → 1y cold → delete |
| Logs estruturados | Loki | 90d |
| Metadados pipeline | PostgreSQL | 5y |

### Segurança

- **RBAC por agente**: ServiceAccount + Role + RoleBinding por agente
- **Secrets**: SealedSecrets (dev) / Vault CSI (prod)
- **Network Policies**: Isolamento entre agentes
- **Pod Security Standards**: non-root, read-only FS, drop ALL capabilities

---

## 🚀 Quick Start

### Pré-requisitos

- Python 3.11+
- Docker + Docker Compose
- kubectl + microk8s (k8s local; `microk8s status` para checar)
- kustomize

### Desenvolvimento Local

```bash
# 1. Clone e instale dependências
git clone git@github.com:iamcflb/incident-pipeline.git
cd incident-pipeline
make install

# 2. Rode testes
make test          # testes unitários e integração
make lint          # Ruff
make typecheck     # MyPy

# 3. Pipeline local (arquivos em /tmp)
make run-pipeline

# 4. Stack completa (MinIO + Loki + Prometheus + Grafana + agentes)
docker compose --profile agents up -d
```

### Deploy no Kubernetes (microk8s)

O cluster é **microk8s**, não mais k3d. O `kubectl` do sistema pode apontar
para um contexto antigo — use `microk8s kubectl`, ou alinhe o contexto:

```bash
microk8s config > ~/.kube/config     # assume o microk8s como contexto atual
microk8s kubectl get nodes           # nó único, StorageClass local-path
```

**Imagens.** O CI publica em `ghcr.io/iamcflb/incident-pipeline/agent-*` com tag
`main`. O pacote é **privado**: o cluster não puxa sem credencial. Duas saídas:

```bash
# A) imagePullSecret no namespace (uma vez)
kubectl create namespace agent-system --dry-run=client -o yaml | kubectl apply -f -
kubectl -n agent-system create secret docker-registry ghcr-creds \
  --docker-server=ghcr.io \
  --docker-username=<seu-usuario> \
  --docker-password=<PAT com read:packages>
kubectl -n agent-system patch serviceaccount default \
  -p '{"imagePullSecrets":[{"name":"ghcr-creds"}]}'

# B) build local e use o registry interno do microk8s (sem credencial)
microk8s enable registry            # registry em localhost:32000
make docker-build                   # builda agent-*:latest local
docker tag agent-handoff:latest localhost:32000/agent-handoff:latest
docker push localhost:32000/agent-handoff:latest
# e aponte as imagens do overlay para localhost:32000/agent-*
```

Deploy e teste:

```bash
make deploy-dev

# Teste pipeline
kubectl exec -n agent-system deploy/agent-redator -c redator -- bash -c '
  echo "ERROR - senha=teste123 token=abc456
  DAG exemplo_dag task task1 failed
  Scheduler heartbeat missed" > /data/in/bruto_teste.txt
'
sleep 15
kubectl exec -n agent-system deploy/agent-redator -c redator -- ls -la /data/out /data/.state
```

`-c redator` funciona, mas o container tem o nome do agente no manifesto;
`kubectl exec` sem `-c` só escolhe automaticamente quando há um único container.

### Usar de verdade

O README cobre instalação e deploy. Para o **uso no dia a dia** — enviar um log,
acompanhar, ler os artefatos JSON, configurar o canal, reprocessar e
troubleshooting — veja **[docs/guia-de-uso.md](docs/guia-de-uso.md)**.

Resumo do caminho mais curto:

```bash
make run-pipeline    # pipeline completo local, sem cluster

# ou, no cluster:
kubectl -n agent-system exec deploy/agent-redator -c redator -- \
  bash -c 'cat > /data/in/bruto_001.txt' <<< "ERROR - senha=x DAG failed"
kubectl -n agent-system exec deploy/agent-redator -c redator -- ls -la /data/out
```

## 📦 Estrutura do Projeto

```
incident-pipeline/
├── agents/
│   ├── redator/           # Sanitização de segredos
│   │   ├── src/redator/
│   │   ├── tests/
│   │   ├── watcher.py     # Loop de polling compartilhado + idempotência + /health
│   │   ├── Dockerfile
│   │   └── pyproject.toml
│   ├── triador/           # Classificação de domínio
│   │   ├── src/triador/
│   │   ├── tests/
│   │   ├── watcher.py
│   │   ├── Dockerfile
│   │   └── pyproject.toml
│   ├── especialista/      # Análise causa raiz (mock/LLM)
│   │   ├── src/especialista/
│   │   ├── tests/
│   │   ├── watcher.py
│   │   ├── Dockerfile
│   │   └── pyproject.toml
│   └── handoff/           # Notificação Jira/Slack/Email
│       ├── src/handoff/
│       ├── tests/
│       ├── watcher.py
│       ├── Dockerfile
│       └── pyproject.toml
├── shared/                # Biblioteca comum
│   ├── src/agent_shared/
│   │   ├── schemas.py     # Pydantic models (contrato)
│   │   ├── utils.py       # Redaction, logging, pipeline ID
│   │   ├── state.py       # Idempotência persistente dos watchers
│   │   ├── health.py      # Endpoint /health (stdlib)
│   │   └── watcher.py     # Loop de polling, backoff e ordenação
│   ├── tests/
│   └── pyproject.toml
├── k8s/
│   ├── base/              # Manifests base
│   │   ├── namespace.yaml
│   │   ├── pvc.yaml
│   │   ├── rbac.yaml
│   │   ├── *-deployment.yaml
│   │   ├── config-secrets.yaml (kustomize generators)
│   │   └── kustomization.yaml
│   └── overlays/
│       ├── dev/           # 1 replica, recursos mínimos
│       └── prod/          # 3+ replicas, HPA, PriorityClass
├── docs/adr/              # Architecture Decision Records
│   ├── 001-microservicos-agentes-independentes.md
│   ├── 002-comunicacao-arquivos-s3-kafka.md
│   ├── 003-armazenamento-s3-loki-postgres.md
│   ├── 004-seguranca-rbac-secrets.md
│   └── 005-escalabilidade-hpa-keda.md
├── monitoring/
│   ├── prometheus.yml
│   └── grafana/
│       ├── datasources/
│       └── dashboards/
├── scripts/
│   └── verify_watchers_e2e.py  # Integração: 4 watchers em paralelo (make e2e)
├── docker-compose.yml     # Stack local completa
├── Makefile               # Comandos unificados
└── .github/workflows/ci-cd.yaml
```

---

## ⚙️ Configuração

### Variáveis de Ambiente (por agente)

| Variável | Redator | Triador | Especialista | Handoff |
|----------|---------|---------|--------------|---------|
| `LOG_LEVEL` | ✅ | ✅ | ✅ | ✅ |
| `INPUT_PATH` | ✅ | ✅ | ✅ | ✅ |
| `OUTPUT_PATH` | ✅ | ✅ | ✅ | ✅ |
| `STATE_PATH` | ✅ | ✅ | ✅ | ✅ |
| `HEALTH_PORT` | ✅ | ✅ | ✅ | ✅ |
| `S3_BUCKET` | ✅ | ✅ | ✅ | ✅ |
| `LOKI_URL` | ✅ | ✅ | ✅ | ✅ |
| `MODELO_CLASSIFICACAO` | | ✅ | | |
| `THRESHOLD_CONFIANCA` | | ✅ | | |
| `USAR_LLM` | | | ✅ | |
| `MODELO_LLM` | | | ✅ | |
| `CANAIS` | | | | ✅ |
| `JIRA_PROJECT_KEY` | | | | ✅ |
| `SLACK_WEBHOOK_URL` (secret) | | | | ✅ |
| `GOOGLE_CHAT_WEBHOOK_URL` (secret) | | | | ✅ |

`STATE_PATH` (default `/data/.state`) guarda o JSON de idempotência de cada watcher —
precisa estar no PVC, não no filesystem do container, senão o restart reprocessa tudo.

### Health e probes

Cada watcher sobe `GET /health` em `HEALTH_PORT` (default 8080):

```bash
curl -s localhost:8080/health | jq
{
  "status": "ok",
  "agent": "triador",
  "uptime_seconds": 412.3,
  "processados_nesta_sessao": 7,
  "falhas_nesta_sessao": 0,
  "arquivos_conhecidos": 184,
  "ultimo_processamento": "2026-12-10T11:28:31",
  "em_espera_de_retry": 0
}
```

É o mesmo endpoint usado pelo `HEALTHCHECK` da imagem e pelas `livenessProbe`/
`readinessProbe` dos quatro Deployments (`k8s/base/*-deployment.yaml`). Sem ele um pod
ficaria `unhealthy` eternamente, porque os agentes não expõem outra API.

### Canal Google Chat (webhook de entrada)

`google_chat` usa o [webhook de entrada do Google Chat](https://developers.google.com/workspace/chat/quickstart/webhooks):
um `POST` em `https://chat.googleapis.com/v1/spaces/<space>/messages?key=...&token=...`
com `{"cardsV2": [...]}`, respondendo 200. Não precisa de SDK nem de service
account — usa `requests`, que já é dependência do handoff (diferente do Slack,
que exigia o extra `slack`) — e é o canal mais simples de testar numa empresa
sem Slack.

```bash
# 1. Na sala do Google Chat: Apps e integrações -> Webhooks -> Criar
# 2. Use a URL gerada:
export GOOGLE_CHAT_WEBHOOK_URL='https://chat.googleapis.com/v1/spaces/AAA/messages?key=K&token=T'

# 3. Teste ponta a ponta
make run-pipeline CANAIS=google_chat
#   ou, direto:
python3 -m handoff /tmp/limpo.classificacao.json --canais google_chat
```

No k8s o valor vem do secret `agent-secrets`, chave `google-chat-webhook-url`
(vazia no kustomize base — preencha via SealedSecret ou `kubectl create secret`).
Enquanto o webhook não estiver configurado o canal retorna `skipped`, e como
nenhum canal entregou o handoff levanta `HandoffNaoEntregue` — o incidente
**não** é marcado como processado e é retentado (ver B-01 no backlog).

O webhook do Chat limita a mensagem a 32.000 bytes; a descrição é cortada em
6.000 caracteres e o payload completo continua em `*.handoff.json`.

### Secrets (k8s)

```yaml
# k8s/base/secrets.yaml (gerado via kustomize secretGenerator)
apiVersion: v1
kind: Secret
metadata:
  name: agent-secrets
  namespace: agent-system
stringData:
  slack-webhook-url: ""
  jira-url: ""
  jira-user: ""
  jira-token: ""
  smtp-host: ""
  smtp-port: "587"
  smtp-user: ""
  smtp-pass: ""
  email-from: ""
  email-to: ""
  teams-webhook-url: ""
  openai-api-key: ""
  anthropic-api-key: ""
```

---

## 📊 Observabilidade

### O que existe hoje: `/health`

Cada watcher expõe um endpoint real, usado pelas probes do k8s:

```bash
kubectl -n agent-system port-forward deploy/agent-handoff 8080:8080 &
curl -s localhost:8080/health
```

```json
{
  "status": "ok",
  "agent": "handoff",
  "uptime_seconds": 412.3,
  "processados_nesta_sessao": 7,
  "falhas_nesta_sessao": 0,
  "arquivos_conhecidos": 184,
  "ultimo_processamento": "2026-12-11T01:10:43",
  "em_espera_de_retry": 0
}
```

### Métricas Prometheus: não implementado

Esta seção antes documentava queries como `agent_pipeline_processed_total` e
`agent_redator_redactions_total`. **Nenhuma dessas métricas é emitida** — não
há `prometheus_client` no projeto nem endpoint `/metrics`. Prometer métrica
inexistente é pior do que não documentar.

O que um exporter precisa expor, usando os contadores que já existem em
`Varredura.stats()`:

| Métrica proposta | Origem |
|------------------|--------|
| `agent_pipeline_processed_total{agent}` | `processados_nesta_sessao` |
| `agent_pipeline_failures_total{agent}` | `falhas_nesta_sessao` |
| `agent_pipeline_retry_pending{agent}` | `em_espera_de_retry` |
| `agent_pipeline_known_files{agent}` | `arquivos_conhecidos` |

Está no backlog (B-10). O `monitoring/prometheus.yml` do compose sobe o
Prometheus, mas hoje não tem o que raspar.

### Logs

Os agentes logam JSON em stdout (uma linha por evento), o que é coletável por
qualquer stack que leia stdout de container:

```json
{"timestamp": "2026-12-11 01:10:42", "level": "INFO", "agent": "triador", "message": "Classificação: airflow (confiança: 0.39, severidade: high, ambíguo: True)"}
```

```bash
# Todos os erros do namespace
kubectl -n agent-system logs -l app=agent-redator -c redator | grep '"level": "ERROR"'

# Seguindo uma execução
kubectl -n agent-system logs deploy/agent-handoff -c handoff -f
```

### Dashboards (Grafana)

`monitoring/grafana/` tem provisioning e um dashboard de exemplo, mas ele lê
das métricas acima — que ainda não existem. Serve como ponto de partida, não
como painel em funcionamento.

## 🧪 Testes

```bash
# Todos os testes
make test

# Por agente
make test-shared
make test-redator
make test-triador
make test-especialista
make test-handoff

# Cobertura
make test && coverage report

# CI local completo
make ci  # lint + typecheck + test
```

### Cobertura Atual

Medido com `make test-fast` + `--cov` (96 testes):

| Pacote | Coverage |
|--------|----------|
| `agent_shared` (schemas/utils/state/health/watcher) | 95% |
| `redator` | 48% |
| `triador` | 53% |
| `especialista` | 54% |
| `handoff` | 56% |
| **Total** | **68%** |

Os 100% de `schemas.py` e `health.py` cobrem justamente o contrato entre agentes e o endpoint
que as probes do k8s usam. A cobertura baixa dos agentes é concentrada nos caminhos CLI
(`main()` / `argparse`), não na lógica de processamento.

### Verificação de integração

```bash
make e2e    # sobe os 4 watchers em processos separados e valida ordem + idempotência
```

O script `scripts/verify_watchers_e2e.py` grava um `bruto*.txt`, espera as quatro etapas,
e falha se o handoff sair sem causa raiz (ordem quebrada) ou se algum arquivo for
reprocessado numa varredura seguinte.

---

## 🔧 CI/CD

### Pipeline (`.github/workflows/ci-cd.yaml`)

```mermaid
graph LR
    A[Push] --> B[Test Shared]
    A --> C[Test Redator]
    A --> D[Test Triador]
    A --> E[Test Especialista]
    A --> F[Test Handoff]
    B & C & D & E & F --> G[Build Images]
    G --> H[Deploy Dev]
    H --> I[Tag Release]
    I --> J[Deploy Prod]
```

### Triggers

| Evento | Ação |
|--------|------|
| `push` to `main`/`develop` | Test → Build → Deploy Dev |
| `push` tag `v*` | Test → Build → Deploy Prod |
| `pull_request` | Test only |

### Secrets Necessários (GitHub)

| Secret | Descrição |
|--------|-----------|
| `KUBECONFIG_DEV` | kubeconfig cluster dev |
| `KUBECONFIG_PROD` | kubeconfig cluster prod |
| `GHCR_TOKEN` | Token para ghcr.io (auto: `GITHUB_TOKEN`) |

---

## 📋 ADRs (Decisões de Arquitetura)

| ADR | Título | Status |
|-----|--------|--------|
| [001](docs/adr/001-microservicos-agentes-independentes.md) | Micro-agentes como serviços independentes | ✅ Aceito |
| [002](docs/adr/002-comunicacao-arquivos-s3-kafka.md) | Comunicação via Arquivos + S3 (eventual Kafka) | ✅ Aceito |
| [003](docs/adr/003-armazenamento-s3-loki-postgres.md) | Storage: S3 + Loki + PostgreSQL | ✅ Aceito |
| [004](docs/adr/004-seguranca-rbac-secrets.md) | RBAC por agente + SealedSecrets/Vault | ✅ Aceito |
| [005](docs/adr/005-escalabilidade-hpa-keda.md) | HPA + KEDA + PriorityClass | ✅ Aceito |

---

## 🐛 Troubleshooting

### Pods em CrashLoopBackOff

```bash
# Ver logs
kubectl logs -n agent-system -l app=agent-redator --tail=100

# Ver eventos
kubectl describe pod -n agent-system -l app=agent-redator

# Verificar recursos
kubectl top pods -n agent-system
```

### Watcher não processa arquivos

```bash
# Verificar se arquivo existe no PVC
kubectl exec -n agent-system deploy/agent-redator -- ls -la /data/in

# Testar glob manualmente
kubectl exec -n agent-system deploy/agent-redator -- python -c "
from pathlib import Path
print(list(Path('/data/in').glob('bruto*.txt')))
"
```

### Imagem não encontrada (ErrImagePull)

No microk8s não existe `k3d image import`: o cluster puxa de um registry.
Causa mais comum é o pacote do GHCR ser privado (401) — ver "Deploy no
Kubernetes (microk8s)". Confira o evento antes de supor:

```bash
kubectl -n agent-system describe pod -l app=agent-redator | grep -A3 Events
kubectl -n agent-system get events --sort-by=.lastTimestamp | tail -10
```

### Health check falha (404 /health)

```bash
# Verificar se endpoint existe no agente
kubectl exec -n agent-system deploy/agent-redator -- python -c "
from redator.main import app
print([r.path for r in app.routes])
"
```

---

## 📈 Roadmap

Estado real em 2026-12-11: Fase 1 em produção de baixa escala (microk8s),
144 testes, CI verde. Detalhe priorizado em [docs/backlog.md](docs/backlog.md).

### Feito (v0.1.0)

- [x] 4 micro-agentes com deploy independente (ADR 001)
- [x] Coordenação por arquivos em PVC + polling (ADR 002, Fase 1)
- [x] Idempotência persistente entre restarts
- [x] **Lease entre réplicas** — sem ticket duplicado (B-01)
- [x] **Settle** — não processa arquivo ainda em escrita (B-02)
- [x] **Correlação de `pipeline_id`** entre as 4 etapas (B-03)
- [x] `/health` real, usado por liveness/readiness
- [x] Canal Google Chat
- [x] CI/CD: teste, lint, typecheck, build de imagem
- [x] Licença Apache 2.0

### Próximo

- [ ] **B-06**: renomear `ambíguo` → `ambiguo` com alias de compatibilidade
- [ ] **B-10**: métricas Prometheus (exporter lendo `Varredura.stats()`)
- [ ] **B-11**: calibrar a classificação (confiança e threshold) com um
      conjunto rotulado; hoje um caso claramente Airflow sai 0.39
- [ ] **B-12**: cobertura dos agentes de 48–56% para 80%

### Depois

- [ ] Fase 2: S3 (retenção) + Kafka (múltiplas réplicas por agente) — só
      quando o PVC `ReadWriteOnce` ou a retenção doerem de verdade
- [ ] HPA/KEDA (ADR 005)
- [ ] SealedSecrets/Vault (ADR 004)
- [ ] Ingest HTTP (webhook receiver) e streaming no Redator para logs >50 MB

### Fora de escopo (descartado)

- ~~Temporal.io~~: resolve orquestração que a coordenação por arquivos já
  resolve; adicionaria dependência pesada sem problema concreto.
- ~~API Gateway (Kong/Traefik)~~: não há API hoje.
- ~~ChatOps~~: o canal de saída já entrega o necessário.

## 🤝 Contribuição

```bash
# 1. Fork + branch
git checkout -b feat/minha-feature

# 2. Desenvolva + testes
make test
make lint
make typecheck

# 3. Commit convencional
git commit -m "feat(redator): adiciona suporte a chave GPG"

# 4. PR + review
```

### Padrões de Commit

| Tipo | Exemplo |
|------|---------|
| `feat` | `feat(triador): adiciona suporte a domínio Kafka` |
| `fix` | `fix(redator): corrige regex JWT` |
| `docs` | `docs: atualiza ADR-003 com S3 lifecycle` |
| `refactor` | `refactor(shared): extrai util de pipeline ID` |
| `test` | `test(handoff): adiciona mock Jira` |

---

## 📄 Licença

Licenciado sob a **Apache License 2.0** — veja [LICENSE](LICENSE).

---

## 🔗 Links Úteis

- **Repo**: https://github.com/iamcflb/incident-pipeline
- **CI/CD**: https://github.com/iamcflb/incident-pipeline/actions
- **ADRs**: [docs/adr/](docs/adr/)
- **GeoFlow API** (projeto irmão): https://github.com/iamcflb/geoflow

---

*Última atualização: 2024-11-03 | Versão: 0.1.0-dev*