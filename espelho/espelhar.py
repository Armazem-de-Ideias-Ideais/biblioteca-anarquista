"""Espelho da Biblioteca Anarquista em português.

Lê a lista oficial de arquivos (mirror.txt), baixa só o que é novo ou mudou e guarda em acervo/.
Regra de ouro: se a origem cair ou a lista vier estranha, a nossa cópia fica intacta.
Usa só a biblioteca padrão do Python.
"""
import collections, concurrent.futures as cf, datetime, email.utils, json, os, pathlib, re, sys, time
import urllib.error, urllib.parse, urllib.request

ORIGEM = "https://pt.anarchistlibraries.net"
PREFIXO = "/mirror/"
RAIZ = pathlib.Path(__file__).resolve().parent.parent
ACERVO = RAIZ / "acervo"
ESTADO = RAIZ / "espelho" / "estado.json"
RELATORIO = RAIZ / "espelho" / "relatorio.json"
AGENTE = "EspelhoTeiasOrg/1.0 (+https://tal.teias.org/; fale@teias.org)"
GUARDA = re.compile(r"\.(html|muse|epub|css|png|jpe?g|gif|svg|webp)$", re.I)  # os PDFs ficam na origem
LIMITE_ARQUIVO = 60 * 1024 * 1024
MINIMO = 0.8  # lista com menos de 80% do que já temos é sinal de problema
JUNTOS = 3
PAUSA = 0.15


def pede(url, desde=None, metodo="GET"):
    h = {"User-Agent": AGENTE}
    if desde:
        h["If-Modified-Since"] = desde
    for tentativa in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h, method=metodo), timeout=60) as r:
                corpo = b"" if metodo == "HEAD" else r.read(LIMITE_ARQUIVO + 1)
                return r.status, r.headers, corpo
        except urllib.error.HTTPError as e:
            if e.code == 304 or 400 <= e.code < 500 and e.code != 429:
                return e.code, e.headers, b""
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError):
            pass
        time.sleep(5 * 3 ** tentativa)
    return 0, {}, b""


def caminho(url):
    """Caminho local seguro de um endereço da lista, ou None."""
    u = urllib.parse.urlsplit(url)
    if f"{u.scheme}://{u.netloc}" != ORIGEM or not u.path.startswith(PREFIXO):
        return None
    p = urllib.parse.unquote(u.path[len(PREFIXO):])
    if not p or not re.fullmatch(r"[A-Za-z0-9_./-]+", p) or any(x in ("", ".", "..") or x.startswith(".") for x in p.split("/")):
        return None
    return p


def main():
    agora = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    estado = json.loads(ESTADO.read_text()) if ESTADO.exists() else {}
    cod, _, corpo = pede(ORIGEM + "/mirror.txt")
    urls = {p: l for l in corpo.decode("utf-8", "replace").split() if (p := caminho(l))}
    quero = {p: u for p, u in urls.items() if GUARDA.search(p)}
    if cod != 200 or "index.html" not in quero or len(quero) < MINIMO * len(estado):
        print(f"::warning::Lista oficial com problema (código {cod}, {len(quero)} arquivos). A cópia fica como está.")
        return 0

    conta, erros = collections.Counter(), []

    def baixa(item):
        p, u = item
        alvo = ACERVO / p
        velho = estado.get(p) if alvo.exists() else None
        time.sleep(PAUSA)
        c, h, dados = pede(u, velho)
        if c == 304:
            return p, "igual", velho
        if c != 200 or not dados or len(dados) > LIMITE_ARQUIVO:
            return p, f"erro {c}", velho
        alvo.parent.mkdir(parents=True, exist_ok=True)
        novo = not alvo.exists() or alvo.read_bytes() != dados
        if novo:
            tmp = alvo.with_name(alvo.name + ".parte")
            tmp.write_bytes(dados)
            os.replace(tmp, alvo)
        return p, "baixado" if novo else "igual", h.get("Last-Modified") or email.utils.formatdate(usegmt=True)

    with cf.ThreadPoolExecutor(JUNTOS) as ex:
        for i, (p, r, data) in enumerate(ex.map(baixa, sorted(quero.items())), 1):
            conta[r.split()[0]] += 1
            if r.startswith("erro"):
                erros.append(f"{p}: {r}")
            if data:
                estado[p] = data
            if i % 250 == 0:
                print(i, "de", len(quero), dict(conta), flush=True)

    # o que saiu da biblioteca sai daqui também, mas só quando a rodada foi saudável
    if len(erros) <= 0.02 * len(quero):
        for p in [p for p in estado if p not in quero]:
            (ACERVO / p).unlink(missing_ok=True)
            del estado[p]
            conta["retirado"] += 1

    tam = collections.Counter()
    for f in ACERVO.rglob("*"):
        if f.is_file():
            tam[f.suffix.lstrip(".")] += f.stat().st_size
    anterior = json.loads(RELATORIO.read_text()) if RELATORIO.exists() else {}
    pdf = anterior.get("pdf_na_origem")
    if not pdf:  # uma vez só: quanto pesariam os PDFs, para decidir se cabem
        lista = [u for p, u in urls.items() if re.search(r"(?<!\.a4)(?<!\.lt)(?<!\.c\d)\.pdf$", p)]
        def peso(u):
            time.sleep(PAUSA)
            return int(pede(u, metodo="HEAD")[1].get("Content-Length") or 0)
        with cf.ThreadPoolExecutor(JUNTOS) as ex:
            pesos = list(ex.map(peso, lista))
        pdf = {"arquivos": len(lista), "bytes": sum(pesos), "sem_tamanho": pesos.count(0)}
    ESTADO.write_text(json.dumps(dict(sorted(estado.items())), indent=0, ensure_ascii=False) + "\n")
    RELATORIO.write_text(json.dumps({
        "conferido_em": agora, "origem": ORIGEM,
        "textos": sum(1 for p in quero if p.endswith(".muse")),
        "arquivos_na_lista_oficial": len(urls), "arquivos_guardados": len(estado),
        "rodada": dict(conta), "erros": erros[:50],
        "bytes_por_tipo": dict(tam), "bytes_total": sum(tam.values()), "pdf_na_origem": pdf,
    }, indent=1, ensure_ascii=False) + "\n")
    print(RELATORIO.read_text())
    return 0


if __name__ == "__main__":
    sys.exit(main())
