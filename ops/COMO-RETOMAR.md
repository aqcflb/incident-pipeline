# Como retomar depois do desligamento

Estado em 2026-12-11: cluster no ar, 4 pods Running, handoff em backoff esperando
o webhook do Google Chat. A máquina foi desligada a pedido do usuário.

Memória completa da sessão:

```bash
python3 ~/.ori/global/features/memoria-sessao/memoria_sessao.py usar incident-pipeline
```

---

## 1. Religar os serviços

```bash
# ATENÇÃO: o Docker está `disabled` e NÃO sobe no boot. Sem ele o registry
# localhost:5000 não existe e os 4 pods ficam em ImagePullBackOff (observado
# no reboot de 11→14/dez). Suba o Docker primeiro:
sudo systemctl start docker

# microk8s é snap e sobe sozinho — mas cai se o Docker estava fora, então
# garanta que está de pé:
sudo microk8s start
microk8s status --wait-ready

microk8s kubectl get nodes
microk8s kubectl -n agent-system get pods
```

Esperado: nó `zoio` Ready e 4 pods `1/1 Running`
(`agent-redator`, `agent-triador`, `agent-especialista`, `agent-handoff`).

### Se algum pod ficar em `ErrImagePull` / `ImagePullBackOff`

**Causa real observada no reboot de 11→14/dez:** o serviço `docker` está
`disabled` (não sobe no boot), então o registry `localhost:5000` não existe e
todos os pods ficam em `ImagePullBackOff`. Sequência completa de recuperação:

```bash
# 1. Docker (está disabled: precisa de start manual)
sudo systemctl start docker
docker ps --filter name=incident-registry   # sobe sozinho pelo restart policy

# 2. O microk8s cai quando o Docker estava fora — reinicie
sudo microk8s start
microk8s status --wait-ready

# 3. Confirme que as imagens sobreviveram (ficam no volume do registry)
curl -s http://localhost:5000/v2/_catalog

# 4. Force o pull nos pods parados
microk8s kubectl -n agent-system rollout restart deploy
```

Se `/_catalog` vier vazio, o volume do registry se perdeu: republique as
imagens com o bloco abaixo.

Para não repetir o problema:
```bash
sudo systemctl enable docker   # sobe junto com a máquina
```

Se o registry foi perdido (disco limpo), republique as imagens:

```bash
make docker-build
for a in redator triador especialista handoff; do
  docker tag agent-$a:dev localhost:5000/agent-$a:dev
  docker push localhost:5000/agent-$a:dev
done
microk8s kubectl -n agent-system rollout restart deploy
```

> O pod só puxa imagem nova quando o rollout reinicia. `imagePullPolicy` é
> `Always` em dev, mas o pull acontece na criação do pod.

## 2. Desbloquear a entrega (o único item pendente)

O handoff está em backoff **de propósito**: nenhum canal entregou, então ele não
marca o incidente como processado e retenta.

```bash
# 1. Descubra o nome real do secret (tem sufixo do kustomize)
SECRET=$(microk8s kubectl -n agent-system get deploy agent-handoff \
  -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="GOOGLE_CHAT_WEBHOOK_URL")].valueFrom.secretKeyRef.name}')

# 2. Aplique a URL (crie o webhook em Apps e integrações -> Webhooks na sala)
microk8s kubectl -n agent-system patch secret "$SECRET" \
  -p "{\"data\":{\"google-chat-webhook-url\":\"$(printf '%s' 'COLE_A_URL_AQUI' | base64 -w0)\"}}"

# 3. Reinicie para carregar a env
microk8s kubectl -n agent-system rollout restart deploy/agent-handoff
```

Os incidentes que estavam em backoff são entregues automaticamente.

> **Cuidado:** `kubectl apply -k k8s/overlays/dev` regenera esse secret com
> valor **vazio** e apaga o webhook. Depois de qualquer `apply`, reaplique a URL.

### Aviso sobre um `kubectl apply` fantasma

Durante o desligamento, um `git push` emitiu erros de `kubectl apply` no
stderr **sem ter sido chamado pelo comando**. A mensagem era
`spec.selector: field is immutable`, e a origem não foi identificada (sem git
hooks, sem alias, sem processo em background, não reproduz no `git push
--dry-run`).

O cluster ficou íntegro (4 pods Running, selectors corretos), mas o incidente
**zerou o secret** — como o webhook já estava vazio, não houve perda. Se isso
acontecer de novo com valor configurado, o handoff volta ao backoff. Confira
depois de qualquer `push`:

```bash
microk8s kubectl -n agent-system exec deploy/agent-handoff -c handoff -- \
  sh -c 'echo "${GOOGLE_CHAT_WEBHOOK_URL:-VAZIO}"'
```

Se aparecer `VAZIO`, reaplique a URL (§2).

## 3. Verificar que está tudo bem

```bash
cd /home/cflb/workz/iamcflb/ideias-perigosas/incident-pipeline
make test-fast      # 145 testes, ~8s
make lint && make typecheck
make e2e            # 4 watchers em paralelo, exige entrega real

# Pipeline de verdade no cluster
microk8s kubectl -n agent-system exec deploy/agent-redator -c redator -- \
  bash -c 'cat > /data/in/bruto_retomada.txt' <<'EOF'
ERROR - senha=x token=y
DAG etl_clientes task load failed
Scheduler heartbeat missed
EOF
```

Depois de ~10s, `/data/out/` deve ter os 5 artefatos e o webhook deve ter
recebido a mensagem.

## 4. Pendências (não bloqueiam uso)

Detalhe em [backlog.md](backlog.md):

- **B-06** renomear `ambíguo` → `ambiguo` (mudança de contrato)
- **B-10** métricas Prometheus (hoje só `/health`)
- **B-11** calibrar classificação (caso Airflow claro sai 0.39)
- **B-12** cobertura dos agentes 48–56% → 80%
- **Tag `v0.1.0`** existe só localmente. Publicá-la dispara `deploy-prod`
  (2–3 réplicas). Com o lease isso é seguro, mas com o secret vazio o prod
  ficaria em backoff.
