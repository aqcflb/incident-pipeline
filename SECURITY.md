# Política de segurança

## Reportar uma vulnerabilidade

**Não abra issue pública.** Use o recurso *Report a vulnerability* na aba
Security do repositório (GitHub Security Advisories), ou contate o mantenedor
pelo perfil do GitHub.

Inclua: versão/commit, o que acontece, o que deveria acontecer, e passos para
reproduzir. Se puder, um teste que falha.

Prazo de resposta: 7 dias para acusar recebimento. Correções de severidade alta
têm prioridade sobre qualquer feature.

## Modelo de ameaça deste projeto

Este software existe para processar logs que **contêm segredos**. Os segredos
são o ativo a proteger.

### Em escopo

| Risco | Onde |
|-------|------|
| Segredo vazar para artefato persistido | `record.json`, `*.classificacao.json`, `*.handoff.json` — todos no PVC compartilhado |
| Segredo vazar para canal externo | payload enviado a Google Chat/Jira/Slack/Email/Teams |
| Padrão de redação insuficiente | `PADROES_SENSIVEIS_DEFAULT` em `shared/src/agent_shared/utils.py` |
| Segredo em log do próprio agente | loggers JSON que vão para Loki |
| Execução arbitrária via payload | desserialização de JSON do PVC |

### Fora de escopo

- Segurança do cluster (microk8s) e do registry de imagens: responsabilidade de
  quem opera.
- Confidencialidade do PVC em si: quem tem acesso ao volume lê tudo.
- Ataque a partir de um agente comprometido: os agentes confiam uns nos outros
  (ver ADR 002); isolamento de rede está na ADR 004.

## Controles existentes

- **Redação antes de persistir**: o bruto só é lido em memória pelo Redator; o
  `record.json` guarda `metadata["bruto_ref"]`, nunca o conteúdo.
- **Extras opcionais não instalados por padrão**: `slack`/`jira`/`ml`/`llm` são
  extras; a imagem base não os traz (ver `Dockerfile` de cada agente).
- **Secrets via `secretKeyRef`**, com valores vazios nos manifests do kustomize.
- **Sem `eval`/`exec`/`pickle`**: só `json` em todo o fluxo.

## Se um segredo vazar

1. Rotacione o segredo primeiro — o código é secundário.
2. Se vazou para um destino externo, apague a mensagem/ticket.
3. Abra um advisory privado descrevendo o caminho.
4. Corrija o padrão de redação e **adicione um teste de regressão** com o
   formato exato do segredo (sintético, jamais o valor real).
