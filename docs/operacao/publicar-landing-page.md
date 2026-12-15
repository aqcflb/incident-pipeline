# Publicar a landing page (GitHub Pages)

A página é `docs/index.html` — HTML único, autocontido, sem build e sem CDN.
O workflow `.github/workflows/pages.yml` valida e publica.

## Ativação (uma vez, pelo dono do repositório)

O PAT usado no desenvolvimento não tem escopo para isso (`403` em
`POST /repos/.../pages`), então a ativação inicial é manual:

1. **Settings → Pages**
2. Em *Build and deployment* → **Source: GitHub Actions**
3. Salve. O workflow roda em seguida (ou dispare em *Actions → Pages → Run workflow*).

URL final: <https://iamcflb.github.io/incident-pipeline/>

Também vale preencher **Settings → About** (description, topics, website) com
`https://iamcflb.github.io/incident-pipeline/`. O script
`scripts/set_repo_metadata.sh` faz isso via API quando houver token com escopo
`repo` de escrita.

## Por que sem gerador de site

`docs/index.html` é a única página de apresentação. A documentação real vive em
Markdown no repositório, que o GitHub renderiza nativamente — então não há
Jekyll/Hugo/MkDocs para manter, nem tema para atualizar, nem dependência que
quebra em dois anos.

O workflow **falha de propósito** se a página passar a referenciar um recurso
externo (CDN). Uma landing de projeto não deve depender de terceiro para
renderizar, e um `<script>` remoto numa página pública é superfície de ataque
sem contrapartida.

## Manutenção

- Mexeu em `docs/index.html` → push na `main` republica.
- Mudou o nome dos ambientes ou das imagens? A seção *Instalar* da página
  repete essa informação. Os testes de contrato
  (`tests/integration/test_ci_contrato.py`) cobrem o CI, **não** a página —
  confira manualmente.
- A seção *Limites* precisa refletir os ADRs. Quando um item de Fase 2 for
  implementado, atualize a página no mesmo commit.
