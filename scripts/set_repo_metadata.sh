#!/usr/bin/env bash
# Define a identidade do repositório no GitHub (descrição, topics, homepage).
#
# Precisa de um token com escopo `repo` de ESCRITA (o PAT atual retorna 403 em
# PATCH /repos). Rode com:
#
#   GH_TOKEN=<token-com-admin:repo> ./scripts/set_repo_metadata.sh
#
# Ou faça pela UI: Settings -> About (engrenagem) -> Description / Topics.
set -euo pipefail

REPO="${REPO:-iamcflb/incident-pipeline}"
DESCRICAO="Pipeline de incidentes em micro-agentes: sanitiza logs (remove credenciais), classifica, analisa causa raiz e entrega em Google Chat/Discord/Slack/Jira."
HOMEPAGE="https://github.com/${REPO}#readme"
TOPICS=(incident-response sre observability kubernetes python logs redaction)

if ! gh auth status >/dev/null 2>&1; then
  echo "ERRO: gh não autenticado." >&2
  exit 1
fi

args=(
  -X PATCH "repos/${REPO}"
  -f "description=${DESCRICAO}"
  -f "homepage=${HOMEPAGE}"
  -f "has_issues=true"
  -f "has_wiki=false"
  -f "delete_branch_on_merge=true"
)
for t in "${TOPICS[@]}"; do
  args+=(-f "topics[]=${t}")
done

if ! gh api "${args[@]}" --jq '{description, topics, homepage}'; then
  cat >&2 <<'MSG'

Falhou. Causas comuns:
  - token sem escopo de escrita (403): gere um PAT com `repo` (e `admin:repo` se
    quiser alterar default branch);
  - topics exigem o escopo `public_repo`/`repo`.

Faça pela UI: Settings -> About -> Description, Topics, Website.
MSG
  exit 1
fi

echo "OK: metadados aplicados."
