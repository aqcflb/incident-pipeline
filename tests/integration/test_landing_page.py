"""
Contrato da landing page (`docs/index.html`).

A página é a porta de entrada de quem chega pelo GitHub Pages. Duas classes de
regressão são silenciosas e por isso têm teste:

1. **Link para arquivo que não existe** — a página promete documentação que
   sumiu (foi renomeada, movida, ou nunca existiu).
2. **Recurso externo (CDN)** — a página deixa de renderizar offline e passa a
   depender de terceiro numa página pública.

O workflow `.github/workflows/pages.yml` repete a checagem de CDN no CI; aqui
roda sem depender de rede.
"""
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
PAGINA = RAIZ / "docs" / "index.html"
REPO_BASE = "https://github.com/iamcflb/incident-pipeline"


def _html() -> str:
    return PAGINA.read_text(encoding="utf-8")


def test_pagina_existe():
    assert PAGINA.exists(), "docs/index.html ausente — o Pages publicaria vazio"


def test_sem_recurso_externo():
    """Sem CDN: nada de <script src="http..."> nem <link href="http...">."""
    externos = re.findall(r'<(?:script|link)[^>]+(?:src|href)="https?://[^"]+"', _html())
    assert not externos, f"a landing não pode depender de terceiro: {externos}"


def test_links_para_documentacao_apontam_para_arquivos_reais():
    """Todo link para arquivo do repo precisa existir neste checkout."""
    alvos = set(re.findall(re.escape(REPO_BASE) + r"/blob/main/([^\"#?]+)", _html()))
    assert alvos, "a página deveria apontar para a documentação do repositório"
    faltando = sorted(a for a in alvos if not (RAIZ / a).exists())
    assert not faltando, f"a página aponta para arquivos inexistentes: {faltando}"


def test_anchors_internos_existem():
    """`href="#x"` precisa de um `id="x"` na própria página."""
    html = _html()
    ids = set(re.findall(r'id="([^"]+)"', html))
    anchors = set(re.findall(r'href="#([^"]+)"', html))
    assert not (anchors - ids), f"anchors quebrados: {sorted(anchors - ids)}"


def test_pagina_declara_licenca_e_modelo_open_source():
    """A definição do projeto é open source; a landing não pode sugerir SaaS."""
    html = _html().lower()
    assert "apache 2.0" in html
    assert "open source" in html


def test_limites_declarados_na_pagina():
    """Se a página omite os limites, ela vende o que não existe (foi o bug dos ADRs)."""
    html = _html().lower()
    for limite in ("hpa", "kafka", "postgres"):
        assert limite in html, (
            f"a seção de limites deveria citar {limite.upper()} como não implementado"
        )
