# Backlog — ciclo de refactor pós v0.1.0

Estado: `main` em `640e8f3` + correções da auditoria de corretude (não commitadas
no momento em que este arquivo foi escrito). 106 testes, `make e2e` validando
entrega real. Tag `v0.1.0` local, **não publicada** (push da tag dispara
`deploy-prod`).

## Corrigido depois da auditoria (2026-12-10)

Estes vieram da auditoria de corretude e estão resolvidos, cada um com teste de
regressão em `shared/tests/test_regressoes.py`:

| Item | O que era | Correção |
|------|-----------|----------|
| Vazamento de segredo | `record.json` gravava `bruto.conteudo` **não redatado** no PVC compartilhado — o segredo removido do `.txt` continuava legível | `BrutoInput.conteudo` agora é opcional e o Redator grava só `metadata["bruto_ref"]` |
| Handoff silencioso | nenhum canal entregue → retornava dict de erro, watcher marcava como processado, incidente morria sem ticket e sem retry | `HandoffNaoEntregue` levantada; watcher não marca e retenta |
| Imagem sem canal | `slack-sdk`/`jira` são extras; Dockerfile instalava sem extras → prod **nunca** entregaria | `pip install -e './agents/handoff[slack,jira]'` |
| Escrita não atômica | `salvar_json` e o `.txt` do redator expunham arquivo pela metade (reproduzido: 23 `JSONDecodeError`) | tmp + `os.replace` nos dois; 0 truncamentos |
| Estado perdendo chaves | duas réplicas sobrescreviam o arquivo inteiro (lost update) | `_salvar` relê o disco e faz merge; chave recém-marcada protegida da poda |
| Filtro engolindo arquivo | exceção em `deve_processar` (JSON truncado) pulava o incidente para sempre | conta falha e entra em backoff |
| Redator sem dir de saída | `mountPath: /data` esconde o `/data/out` da imagem → `FileNotFoundError` | `mkdir(parents=True)` antes de gravar |
| e2e falso-verde | validava existência de arquivo, passava com 0 entregas | sobe webhook local e exige mensagem recebida |

Ainda aberto da auditoria: **B-03** (record/id não fecham), **B-02**
(parcialmente: falta o "settle" para arquivo ainda em escrita), e os itens
#6/#7/#9 do relatório. **B-01** e **B-05** estão resolvidos abaixo — B-01
foi medido no cluster (3 entregas → 1 após o lease).

---

Cada item traz a evidência que o sustenta. Nada aqui é hipótese: os itens com
"reproduzido" foram executados contra o código desta árvore.

---

## P0 — corretude (o pipeline mente sobre seu próprio estado)

### B-01 · Handoff duplica tickets com múltiplas réplicas — **RESOLVIDO**
**Evidência do bug (medida no cluster, antes do fix):** 3 réplicas do handoff
no mesmo PVC receberam o mesmo incidente e fizeram **3 entregas** ao webhook,
de 3 pods distintos (IPs de pod, efêmeros do cluster). Três tickets no Jira.

**Correção:** lease por arquivo em `shared/src/agent_shared/leases.py`.
`os.mkdir` é atômico no filesystem, então entre N réplicas exatamente uma cria o
diretório de lease e as demais recebem `FileExistsError` → não processam. O
lease tem TTL (600s) porque um pod pode morrer no meio do processamento; um
lease expirado é tomado via `os.rename` (também atômico, um só vence).

**Medido no cluster, depois:** mesmas 3 réplicas, mesmo incidente → **1
entrega**. Logs mostram uma réplica com `concluido:` e as outras com
`lease ocupado por outra replica`.

**Duas metades que precisam coexistir** (descoberto escrevendo o teste):
- o **lease** impede processamento *simultâneo*;
- o **estado compartilhado** (`/data/.state/processed-<agente>.json`, um por
  agente, no PVC) impede processamento *sequencial* — B pega o lease depois de
  A liberar, mas vê a chave marcada e não reprocessa.
Se alguém der um arquivo de estado por pod, a duplicata sequencial volta.
Está coberto por `test_estado_por_pod_duplica_mesmo_com_lease`.

**Também corrigido no caminho:** `ja_processado` relê o disco. Antes, uma
réplica que subiu antes não via a chave que a outra gravou, e reprocessava.

**Aceite cumprido:** dois pods do handoff, mesma classificação, exatamente um
`*.handoff.json` e uma chamada ao canal.

### B-02 · `salvar_json` não é atômico → leitor pode ler JSON truncado — **RESOLVIDO**
**Evidência:** 200 leituras concorrentes a 20 escritas produziam **23
`JSONDecodeError`**. `salvar_json` fazia `open(w)` direto no destino.

**Correção (duas partes):**
1. `salvar_json` e o `.txt` do Redator gravam em tmp e publicam com
   `os.replace`, que é atômico no mesmo filesystem. Medido depois: **0**
   truncamentos, nenhum tmp órfão.
2. **Settle**: a varredura só processa arquivo cujo tamanho/mtime parou de
   mudar por 1s (`SETTLE_SEGUNDOS_DEFAULT`). Sem isso, um log de 2 MB podia
   ser visto com 300 KB, ter o hash congelado no meio da escrita e ser
   classificado pela metade — e o prefixo podia ainda conter segredo.

**Aceite cumprido:** teste com escritor e leitor concorrentes sem erro; teste
de arquivo crescendo entre varreduras não processa. Desligando o settle, 5
testes falham, incluindo `processou arquivo em escrita`.

**Custo:** +1s de latência por arquivo. Irrelevante para um pipeline que já
faz polling de 2s.

### B-03 · `record.json` para em `redacted` e a correlação por `pipeline_id` não liga — **RESOLVIDO**
**Evidência:** no e2e o record terminava `"status": "redacted"` com
`classificacao`, `analise` e `handoff` todos `null`, e os ids não fechavam:
```
record.pipeline_id     : pipe-...51971-0ae5026c64fd-0001
classificacao.limpo_id : pipe-...52661-1542d8ba5d59-0001
```

**Causa:** o triador gerava um id novo a partir do conteúdo limpo; e a
atualização do record só rodava para entradas `.json`, enquanto o watcher
sempre passa `.txt`. Pior: quando rodava, fazia `salvar_json(entrada_path,
record)` — gravaria JSON em cima do `.txt` se o caminho batesse.

**Correção:**
- `caminho_record()` mapeia qualquer artefato da cadeia para o mesmo sidecar
  `.record.json` (bruto, limpo, classificação, análise, handoff) — nenhuma
  etapa precisa receber caminho extra;
- o triador **herda** o id via `ler_pipeline_id()`;
- `atualizar_record_sidecar()` avança o status sem tocar no arquivo de entrada.

**Aceite cumprido:** record, classificação e análise com o **mesmo**
`pipeline_id`; record termina em `handoff_sent` com `handoff_resultados`
preenchido. Verificado local e no cluster.

### B-04 · `UnboundLocalError` no especialista quando o input é `*.record.json` não-válido
**Evidência reproduzida:**
```
$ python3 -m especialista x.record.json
ERROR ... Falha na análise: cannot access local variable 'record' where it is not associated with a value
```
`agents/especialista/src/especialista/main.py:420`: o bloco
`if entrada_path.name.endswith(".record.json")` usa `record`, mas `record` só
existe se o `try` de cima tiver sucesso carregando `PipelineRecord`.

**Correção:** guardar a referência que o `try` produziu (`record = None`
inicial e usar `if record is not None`), em vez de testar o nome do arquivo.

**Aceite:** teste com `.record.json` que não valida como `PipelineRecord`
não levanta exceção e cai no caminho de classificação direta.

### B-05 · Especialista com 0 réplicas em dev: classificação ambígua nunca é analisada
**Evidência:** `k8s/base/especialista-deployment.yaml:10` tem `replicas: 0`, e
`k8s/overlays/dev/kustomization.yaml:58` repete `replicas: 0`. O handoff
agora **espera** a `*.analise.json` existir antes de processar classificação
ambígua (f244b01). Em dev, com o especialista desligado, todo incidente
ambíguo fica parado para sempre.

**Correção:** dev com `replicas: 1` (o `usar_llm: false` do overlay já evita
custo de LLM), ou o handoff tratar "ambíguo sem análise após timeout" como
caso explícito e não silencioso.

**Aceite:** em dev, um `bruto*.txt` ambíguo chega ao handoff.

---

## P1 — contrato e ergonomia

### B-06 · Campo `ambíguo` com acento na API e no JSON
**Evidência:** `shared/src/agent_shared/schemas.py:77`. A chave serializada é
`"ambíguo"`, o atributo é `classificacao.ambíguo`. Qualquer integração externa
(ou `getattr(obj, "ambiguo")`) falha:
```
>>> getattr(c, "ambiguo")  -> AttributeError
>>> json.dumps({'ambíguo': True}) -> {"ambíguo": true}
```
Também obriga `# noqa`/escape em qualquer ferramenta que não seja UTF-8.

**Correção:** renomear para `ambiguo` com alias de compatibilidade
(`Field(serialization_alias=...)` + `populate_by_name`) ou aceitar os dois na
desserialização por uma versão e então remover. É mudança de contrato: exige
nota de migração e teste com JSON antigo (o PVC tem artefatos com a chave
antiga).

### B-07 · `datetime.utcnow()` deprecado em toda a base
**Evidência:** 89 `DeprecationWarning` nos testes; `schemas.py` usa
`datetime.utcnow` em todos os `default_factory`. Em Python 3.12+ isso está
deprecado e sai numa versão futura.

**Correção:** `datetime.now(UTC)`. Cuidado: os campos são `datetime` *naive*
hoje; trocar para aware muda o ISO gravado (`+00:00`) e pode quebrar
comparações existentes. Decidir naive-vs-aware de uma vez e documentar.

### B-08 · 14 erros de mypy, todos pré-existentes
**Evidência:** `make typecheck` → 14 erros em 4 arquivos. Dois grupos:
imports opcionais sem stub (`jira`, `slack_sdk`, `openai`, `anthropic`,
`sklearn`, `joblib`, `trufflehog3`) e tipos realmente frouxos
(`SMTP.login(str | None)`, `redacoes_trufflehog` sem anotação,
`max(scores, key=scores.get)`).

**Correção:** `[[tool.mypy.overrides]]` com `ignore_missing_imports` para os
opcionais + anotar os quatro casos reais. Objetivo: `make typecheck` verde para
entrar no CI como gate.

### B-09 · Ruff: 17 avisos `BLE001` (except genérico)
**Evidência:** `make lint` → 17 erros, todos `Do not catch blind exception`.
Muitos são legítimos (o watcher não pode morrer), mas a política não está
declarada — hoje é ruído que esconde um `except` novo e errado.

**Correção:** declarar a política em `pyproject.toml` (per-file-ignores para
os watchers e para `*_enviar_*`, que precisam degradar por canal) e manter
`BLE001` ativo no resto.

---

## P2 — o que falta para o produto ser útil de verdade

### B-10 · Nenhuma métrica Prometheus existe
**Evidência:** o README documenta `agent_pipeline_processed_total`,
`agent_pipeline_duration_seconds_bucket`, `agent_redator_redactions_total`,
`agent_triador_classifications_total`, `agent_handoff_sent_total` — e nenhuma
é emitida: não há `prometheus_client` em nenhuma dependência,
`monitoring/prometheus.yml` existe mas não há endpoint `/metrics`.

**Correção:** `/metrics` ao lado do `/health` (mesmo servidor de health já
existe), instrumentar os três pontos que já têm contador interno
(`Varredura.stats()`), e remover do README o que não for implementado — doc que
promete métrica inexistente é pior que doc sem métrica.

### B-11 · Qualidade da classificação é uma heurística frágil
**Evidência:** o caso de teste do próprio repo (`DAG ... failed`,
`Scheduler heartbeat missed`) sai `confianca: 0.39` e `ambíguo: true`, apesar de
ser claramente Airflow. A confiança é `max_score / (n_palavras_dominio * 0.3)`,
que pune domínios com vocabulário grande. `tags` também repete
(`["dag","scheduler","scheduler"]`).

**Correção:** normalizar por presença de palavras distintas (e não ocorrências),
deduplicar tags, e calibrar o threshold com um conjunto rotulado pequeno. Sem
isso o especialista roda em quase tudo e o custo LLM explode.

### B-12 · Cobertura dos agentes em 48–56%
**Evidência:** medido. Os caminhos sem teste são justamente os que quebraram
(B-03, B-04): leitura de record, escrita de record, caminho CLI.
Meta: 80% nesses quatro módulos, com teste de contrato entre etapas
(produtor grava → consumidor lê o mesmo arquivo).

---

## Fora de escopo deste ciclo

- S3/Kafka (ADR 002 Fase 2). Continua bloqueado apenas por B-01/B-05, não por
  volume. Retomar quando o PVC RWO ou a retenção doerem de verdade.
- HPA/KEDA (ADR 005): depende de B-01 resolvido, senão escala a duplicação.
- SealedSecrets/Vault (ADR 004): hoje os secrets são vazios no kustomize e não
  há prod no ar.

---

## Ordem sugerida

1. **B-02** (atômico) — 30 min, elimina uma classe inteira de falha silenciosa.
2. **B-04** (UnboundLocalError) — 15 min, bug com reprodução pronta.
3. **B-05** (dev com especialista) — 5 min, destrava o fluxo em dev.
4. **B-03** (record/id) — o maior valor de diagnóstico; fazer junto com B-12
   para o teste nascer com a correção.
5. **B-01** (duplicação) — antes de qualquer deploy-prod. Curto prazo:
   `replicas: 1`; a solução real depende da decisão de fila.
6. **B-08/B-09** (mypy/ruff verdes) — para o CI virar gate.
7. **B-11** (classificação) — antes de ligar LLM de verdade, senão custo.
8. **B-10** (métricas) — junto com B-07, ao mexer no servidor de health.
9. **B-06** (campo acentuado) — por último entre os contratos: é mudança de
   formato e o PVC pode ter artefatos antigos.
