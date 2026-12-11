# Como contribuir

Obrigado pelo interesse. Este projeto processa logs de incidentes — inclusive
logs que **contêm credenciais** — então algumas regras aqui não são estilo, são
segurança.

## Antes de abrir um PR

```bash
make test-fast      # 144 testes, ~8s
make lint           # ruff
make typecheck      # mypy (roda por pacote)
make e2e            # integração dos 4 watchers (sobe 4 processos)
```

Os quatro precisam passar. O CI roda exatamente esses comandos.

## Regras que valem revisão

1. **Nunca** comite um log bruto real, um `.record.json` real ou um payload de
   handoff real. Eles podem conter nome de host interno, IP de pod, e-mail de
   usuário e, no caso do bruto, o segredo que o Redator ia remover.
   Use dados sintéticos nos testes.
2. **Nunca** comite webhook, token ou kubeconfig. Os manifests k8s usam
   `secretGenerator` com valores vazios por design.
3. O `record.json` **não** carrega o conteúdo bruto (`BrutoInput.conteudo` é
   `None`, com `metadata["bruto_ref"]`). Se você encontrar um caminho que
   grave o bruto ali, é um bug — abra issue.
4. Toda escrita em arquivo que outro agente vai ler passa por
   `salvar_json`/`os.replace`, nunca `open(path, "w")` direto.

## Contrato entre agentes

O contrato é `shared/src/agent_shared/schemas.py` (Pydantic). Mudar um campo
ali é mudança de contrato entre quatro serviços: precisa de nota de migração,
porque o PVC pode conter artefatos no formato antigo.

## Commits

Mensagem no imperativo, dizendo **o que quebrava** e **por que a correção
resolve**. Se puder, inclua a evidência (saída de teste, medição).

## Licença das contribuições

Ao enviar um PR você concorda em licenciar sua contribuição sob a
[Apache License 2.0](LICENSE), conforme a seção 5 da licença.
