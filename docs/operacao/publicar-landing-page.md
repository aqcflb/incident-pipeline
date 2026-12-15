# Publicar a landing page (GitHub Pages)

A página é `docs/index.html` — HTML único, autocontido, sem build e sem CDN.
O workflow `.github/workflows/pages.yml` valida e publica.

## Ativação (uma vez, pelo dono do repositório)

**Testado em 2026-12-15:** tanto o PAT quanto o `GITHUB_TOKEN` do workflow
retornam `403` / `Resource not accessible by integration` em `POST /pages`.
`enablement: true` no `configure-pages` **não** resolve — a criação do site
exige permissão que o token do repositório não tem. A ativação inicial é
manual, uma vez:

1. **Settings → Pages**
2. Em *Build and deployment* → **Source: GitHub Actions**
3. Salve. O workflow roda em seguida (ou dispare em *Actions → Pages → Run workflow*).

Depois disso o workflow publica sozinho em cada push que mexer em `docs/`.
Enquanto o Pages não estiver ligado, o job `Pages - landing page` fica
**vermelho** — é esperado, não é bug de código.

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
