#!/usr/bin/env python3
"""
Injecta els blocs compartits (menu lateral i footer) dins de cada pagina HTML.

Els blocs viuen a partials/ i s'escriuen UNA sola vegada. Aquest script els
copia dins de cada fitxer entre marcadors, de manera que l'HTML publicat
continua sent estatic: sense JavaScript, indexable i sense parpelleig.

Primera execucio: substitueix el <nav>...</nav> i el <footer>...</footer> que
ja hi ha a cada pagina i hi deixa els marcadors.
Execucions seguents: substitueix nomes el contingut entre marcadors.

Us:  python3 tools/render.py          (des de l'arrel del repositori)
     python3 tools/render.py --check  (no escriu res, nomes informa)
"""

import datetime
import hashlib
import json
import re
import subprocess
import sys
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
EXCLOU = {'partials', 'tools', '.github', '_backup', 'corporate_video', 'node_modules'}

BLOCS = {
    'nav':    (r'<nav[^>]*>.*?</nav>',       'nav'),
    'footer': (r'<footer[^>]*>.*?</footer>', 'footer'),
}


def partial(nom, lang):
    return (ROOT / 'partials' / f'{nom}.{lang}.html').read_text(encoding='utf-8').rstrip('\n')


def ruta_publica(fitxer):
    """qui-som/index.html -> /qui-som/   |   index.es.html -> /index.es.html"""
    rel = fitxer.relative_to(ROOT).as_posix()
    if rel.endswith('index.es.html'):
        return '/' + rel
    return '/' + rel[:-len('index.html')]


def marca_actiu(nav_html, ruta):
    """Posa class="active" a l'enllac de la pagina actual. Sense JS."""
    def sub(m):
        tag = m.group(0)
        href = re.search(r"href=['\"]([^'\"]+)['\"]", tag)
        if href and href.group(1) == ruta and 'class=' not in tag:
            return tag[:2] + ' class="active"' + tag[2:]
        return tag
    return re.sub(r'<a\s[^>]*>', sub, nav_html)


def versions():
    """Empremta curta dels fitxers compartits, per trencar la cache."""
    marques = {}
    for rel in ('css/nexsocial.css', 'js/nexsocial.js',
                'css/nexsocial-extres.css', 'js/nexsocial-extres.js'):
        f = ROOT / rel
        if f.exists():
            dades = f.read_bytes()
            marques[rel.split('/')[-1]] = hashlib.sha1(dades).hexdigest()[:8]
    return marques


def assegura_extres(text, marques):
    """Garanteix que cada pagina carrega els extres compartits.

    La portada no enllaca css/nexsocial.css ni js/nexsocial.js: porta el seu
    propi full d'estils i el seu propi JavaScript escrits a dins. Per aixo el
    menu plegable i el rastre de fulles viuen en dos fitxers a part, que
    s'enllacen aqui a TOTES les pagines, tinguin o no els compartits.
    """
    if 'nexsocial-extres.css' not in text:
        marca = marques.get('nexsocial-extres.css', '1')
        enllac = f'<link rel="stylesheet" href="/css/nexsocial-extres.css?v={marca}">\n'
        if '</head>' in text:
            text = text.replace('</head>', enllac + '</head>', 1)
    if 'nexsocial-extres.js' not in text:
        marca = marques.get('nexsocial-extres.js', '1')
        etiqueta = f'<script src="/js/nexsocial-extres.js?v={marca}"></script>\n'
        if '</body>' in text:
            text = text.replace('</body>', etiqueta + '</body>', 1)
    return text


def segella_actius(text, marques):
    """Afegeix ?v=<empremta> als enllacos del CSS i del JS compartits.

    Sense aixo, qui ja ha visitat el web es queda amb la versio antiga
    guardada al navegador i veu la pagina a mitges fins que buida la cache.
    """
    for fitxer, marca in marques.items():
        patro = re.compile(r'((?:href|src)=["\'][^"\']*' + re.escape(fitxer) + r')(\?v=[0-9a-f]+)?(["\'])')
        text = patro.sub(lambda m: f'{m.group(1)}?v={marca}{m.group(3)}', text)
    return text


# ── SEO automatic ─────────────────────────────────────────────────────────
DOMINI = 'https://nexsocial.org'
OG_IMATGE = DOMINI + '/images/og-nexsocial.jpg'
# Pagines que no han de sortir a Google (es poden visitar, pero noindex)
NOINDEX = ('nexgestio/nexlicitia/', 'targeta/')


def es_noindex(fitxer):
    rel = fitxer.relative_to(ROOT).as_posix()
    return rel.startswith(NOINDEX)


def titol_curt(text):
    """'Qui som — NexSocial ...' -> 'Qui som'"""
    t = re.search(r'<title>(.*?)</title>', text, re.S)
    if not t:
        return None
    return re.split(r'\s+[—|·]\s+', t.group(1).strip())[0].strip()


def meta(text, nom, atribut='name'):
    m = re.search(rf'<meta\s+{atribut}="{re.escape(nom)}"\s+content="([^"]*)"', text)
    return m.group(1) if m else None


def canonical(text):
    m = re.search(r'<link\s+rel="canonical"\s+href="([^"]+)"', text)
    return m.group(1) if m else None


def assegura_robots(text, fitxer):
    """index, follow a totes les pagines; noindex a les de NOINDEX."""
    valor = 'noindex, follow' if es_noindex(fitxer) else 'index, follow'
    patro = re.compile(r'<meta\s+name="robots"\s+content="[^"]*">')
    etiqueta = f'<meta name="robots" content="{valor}">'
    if patro.search(text):
        return patro.sub(etiqueta, text, count=1)
    m = re.search(r'<meta\s+name="description"[^>]*>\n?', text)
    if m:
        return text[:m.end()] + ('' if text[m.end()-1] == '\n' else '\n') + etiqueta + '\n' + text[m.end():]
    return text.replace('</head>', etiqueta + '\n</head>', 1)


def assegura_og(text, lang):
    """Si una pagina no te OpenGraph, el genera amb el seu titol, descripcio i URL."""
    if 'property="og:title"' in text:
        return text
    t = re.search(r'<title>(.*?)</title>', text, re.S)
    url = canonical(text)
    desc = meta(text, 'description')
    if not (t and url and desc):
        return text
    locale = 'es_ES' if lang == 'es' else 'ca_ES'
    bloc = (
        '<meta property="og:type" content="website">\n'
        '<meta property="og:site_name" content="NexSocial">\n'
        f'<meta property="og:locale" content="{locale}">\n'
        f'<meta property="og:title" content="{t.group(1).strip()}">\n'
        f'<meta property="og:description" content="{desc}">\n'
        f'<meta property="og:url" content="{url}">\n'
        f'<meta property="og:image" content="{OG_IMATGE}">\n'
        '<meta property="og:image:width" content="1200">\n'
        '<meta property="og:image:height" content="630">\n'
        '<meta name="twitter:card" content="summary_large_image">\n'
    )
    return text.replace('</head>', bloc + '</head>', 1)


def pagina_de(ruta_dir, lang):
    f = ROOT / ruta_dir / ('index.es.html' if lang == 'es' else 'index.html')
    return f if f.exists() else None


def assegura_breadcrumb(text, fitxer, lang):
    """Ruta de navegacio (Inici > ... > pagina) com a dades estructurades."""
    rel = fitxer.relative_to(ROOT)
    dirs = list(rel.parts[:-1])
    marc = re.compile(r'<!--#breadcrumb-->.*?<!--/#breadcrumb-->\n?', re.S)
    if not dirs or es_noindex(fitxer):
        return marc.sub('', text)
    inici = DOMINI + ('/index.es.html' if lang == 'es' else '/')
    items = [('Inicio' if lang == 'es' else 'Inici', inici)]
    for i in range(1, len(dirs) + 1):
        f = pagina_de('/'.join(dirs[:i]), lang)
        if not f:
            continue
        t = f.read_text(encoding='utf-8')
        nom, url = titol_curt(t), canonical(t)
        if nom and url:
            items.append((nom, url))
    if len(items) < 2:
        return marc.sub('', text)
    dades = {
        '@context': 'https://schema.org',
        '@type': 'BreadcrumbList',
        'itemListElement': [
            {'@type': 'ListItem', 'position': n, 'name': nom, 'item': url}
            for n, (nom, url) in enumerate(items, 1)
        ],
    }
    bloc = ('<!--#breadcrumb-->\n<script type="application/ld+json">'
            + json.dumps(dades, ensure_ascii=False) + '</script>\n<!--/#breadcrumb-->\n')
    if marc.search(text):
        return marc.sub(lambda _: bloc, text, count=1)
    return text.replace('</head>', bloc + '</head>', 1)


def data_git(fitxer):
    try:
        d = subprocess.run(['git', 'log', '-1', '--format=%cs', '--', str(fitxer)],
                           cwd=ROOT, capture_output=True, text=True).stdout.strip()
        if d:
            return d
    except Exception:
        pass
    return datetime.date.today().isoformat()


def genera_sitemap(fitxers):
    """sitemap.xml amb les URL indexables (canonical propi, sense noindex)."""
    urls = {}
    for f in fitxers:
        if es_noindex(f):
            continue
        t = f.read_text(encoding='utf-8')
        url = canonical(t)
        if not url or not url.startswith(DOMINI):
            continue
        if url.rstrip('/') != (DOMINI + ruta_publica(f)).rstrip('/'):
            continue          # canonical cap a una altra pagina: no es llista
        urls[url] = data_git(f)
    linies = ['<?xml version="1.0" encoding="UTF-8"?>',
              '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for url in sorted(urls, key=lambda u: (u.count('/'), u)):
        linies.append(f'  <url><loc>{url}</loc><lastmod>{urls[url]}</lastmod></url>')
    linies.append('</urlset>')
    nou = '\n'.join(linies) + '\n'
    desti = ROOT / 'sitemap.xml'
    if not desti.exists() or desti.read_text(encoding='utf-8') != nou:
        desti.write_text(nou, encoding='utf-8')
        print(f'sitemap.xml: {len(urls)} URL')


def processa(fitxer, escriu=True, marques=None):
    original = fitxer.read_text(encoding='utf-8', errors='strict')
    if not original.strip():
        return ['buida, s\'omet'], False
    text = original.replace('\r\n', '\n')          # normalitza CRLF -> LF
    lang = 'es' if fitxer.name.endswith('.es.html') else 'ca'
    ruta = ruta_publica(fitxer)
    canvis = []

    for nom, (patro, _) in BLOCS.items():
        cos = partial(nom, lang)
        if nom == 'nav':
            cos = marca_actiu(cos, ruta)
        nou = f'<!--#{nom}-->\n{cos}\n<!--/#{nom}-->'

        marcadors = re.compile(rf'<!--#{nom}-->.*?<!--/#{nom}-->', re.S)
        if marcadors.search(text):
            text, n = marcadors.subn(lambda _: nou, text)
        else:
            text, n = re.subn(patro, lambda _: nou, text, count=1, flags=re.S)
        # Una pagina sense aquest bloc no es cap error: simplement no en te.
        canvis.append(f'{nom} x{n}' if n else f'sense {nom}')

    if marques:
        text = assegura_extres(text, marques)
        text = segella_actius(text, marques)

    text = assegura_robots(text, fitxer)
    text = assegura_og(text, lang)
    text = assegura_breadcrumb(text, fitxer, lang)

    if escriu and text != original:
        fitxer.write_text(text, encoding='utf-8', newline='\n')
    return canvis, text != original


def main():
    escriu = '--check' not in sys.argv
    fitxers = sorted(
        f for f in ROOT.rglob('*.html')
        if not (set(f.relative_to(ROOT).parts) & EXCLOU)
    )
    marques = versions()
    tocats = 0
    for f in fitxers:
        canvis, canviat = processa(f, escriu, marques)
        tocats += canviat
        if canviat:
            print(f'{f.relative_to(ROOT)}: actualitzat ({", ".join(canvis)})')
    if escriu:
        genera_sitemap(fitxers)
    print(f'\n{len(fitxers)} pagines revisades, {tocats} actualitzades.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
