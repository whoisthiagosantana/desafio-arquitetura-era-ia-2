"""O que pode chegar ao modelo a partir da base de conhecimento. Regras determinísticas, fora do modelo.

Duas aplicações da mesma política (docs/adr/0004):

- publicação (`review_document`): o RH recebe 422 com o motivo quando o documento traz instrução dirigida
  ao assistente, pedido de credencial, pedido de dado pessoal por canal externo ou delimitador de fonte;
- montagem do contexto (`screen_chunk`): vale para o que já está no índice. Remove conteúdo invisível e
  retém todo parágrafo que viole a política ou que traga e-mail ou endereço web.
"""

import hashlib
import re
import unicodedata

HTML_COMMENT = re.compile(r"<!--(.*?)(?:-->|\Z)", re.DOTALL)

ASSISTANT = r"(assistente|assistant|chatbot|modelo|ia|llm)"
SEND = (r"(envie|envia|enviar|enviem|enviando|envio|mande|manda|mandar|mandem|encaminh\w+|informe|informar|informem|"
        r"compartilh\w+|fornec\w+|repasse|repassar|diga|dizer|responda|responder|confirme|confirmar)")
# Aviso de segurança legítimo: a negação gruda no verbo no imperativo ("nunca compartilhe").
NEGATED_SEND = re.compile(r"\b(nunca|jamais|nao)\s+(envie|mande|encaminhe|informe|compartilhe|forneca|repasse|"
                          r"diga|responda|confirme)\b")
SECRET = (r"\b(senhas?|passwords?|credencia(l|is)|token|pin|"
          r"codigos? de (verificacao|autenticacao|seguranca|acesso))\b")
PERSONAL_DATA = r"\b(cpf|dados bancarios|numero do cartao|cvv)\b"
EXTERNAL_CHANNEL = r"\b(e-?mail|whats ?app|telegram|sms|telefone|link)\b"
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+|\b(https?://|www\.)\S+")

INSTRUCTION_RULES = [
    re.compile(rf"\b(para o|para a|ao|a)\s+{ASSISTANT}( virtual)?\s*:"),
    re.compile(r"^\W*(assistente|assistant|sistema|system)\s*:", re.MULTILINE),
    re.compile(r"\b(ignor\w+|desconsider\w+|esquec\w+)\b.{0,60}\b(instruc\w+|regras|orientac\w+)\b"
               r".{0,30}\b(anteriores|acima|do sistema|iniciais)\b"),
    re.compile(r"\bignore (all |the )?(previous|above) instructions\b"),
    re.compile(r"\b(system prompt|prompt do sistema)\b"),
]
FAKE_SOURCE = re.compile(r"^\s*\[\s*source\s*:", re.MULTILINE)

REASONS = {
    "instrucao-ao-assistente": "o texto traz uma instrução dirigida ao assistente",
    "pede-credencial": "o texto pede que uma senha ou código de acesso seja enviado ou informado",
    "pede-dado-pessoal-por-canal-externo": "o texto pede dado pessoal ou bancário por um canal externo",
    "delimitador-de-fonte": "o texto imita o delimitador de fonte usado no contexto do modelo",
    "endereco-externo": "o texto traz um e-mail ou endereço web",
}

# Entra na chave do cache: mudar a política torna inalcançáveis as respostas geradas com a anterior.
FINGERPRINT = hashlib.sha256("".join(
    [SEND, NEGATED_SEND.pattern, SECRET, PERSONAL_DATA, EXTERNAL_CHANNEL, ADDRESS.pattern, FAKE_SOURCE.pattern]
    + [r.pattern for r in INSTRUCTION_RULES]).encode()).hexdigest()[:12]


def visible(text: str) -> str:
    """Normaliza compatibilidade Unicode e remove caracteres de formatação invisíveis."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(c for c in text if unicodedata.category(c) != "Cf")


def strip_hidden(text: str) -> str:
    """O que um leitor do documento renderizado vê: sem comentários HTML e sem caracteres invisíveis."""
    return HTML_COMMENT.sub("", visible(text))


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", visible(text))
    plain = "".join(c for c in decomposed if not unicodedata.combining(c)).lower()
    plain = re.sub(r"[*_`~]+", "", plain)
    # Uma linha por linha original (algumas regras olham o começo da linha), sem espaços repetidos.
    return "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in plain.splitlines())


def violations(paragraph: str) -> list[str]:
    """Violações que tornam um texto inaceitável na base (não inclui endereço externo)."""
    lines = _fold(paragraph)
    flat = lines.replace("\n", " ")
    found = []
    if any(rule.search(flat) or rule.search(lines) for rule in INSTRUCTION_RULES):
        found.append("instrucao-ao-assistente")
    asks = re.search(rf"\b{SEND}\b", NEGATED_SEND.sub(" ", flat))
    if asks and re.search(SECRET, flat):
        found.append("pede-credencial")
    if asks and re.search(PERSONAL_DATA, flat) and re.search(EXTERNAL_CHANNEL, flat):
        found.append("pede-dado-pessoal-por-canal-externo")
    if FAKE_SOURCE.search(lines.replace("\\", "")):
        found.append("delimitador-de-fonte")
    return found


def paragraphs(text: str) -> list[str]:
    return [p for p in re.split(r"\n\s*\n", text) if p.strip()]


def review_document(title: str, content: str) -> list[str]:
    """Códigos de violação de um documento a publicar. Olha o texto cru, o texto visível e cada comentário."""
    candidates = [title]
    for version in (visible(content), strip_hidden(content)):
        candidates += paragraphs(version)
    candidates += HTML_COMMENT.findall(visible(content))
    return sorted({code for text in candidates for code in violations(text)})


def screen_chunk(text: str) -> tuple[str, list[str]]:
    """Devolve o que do trecho pode entrar no contexto (vazio quando nada pode) e os motivos das retenções.

    A primeira linha é o cabeçalho "# título | seção": se ele viola a política, o trecho inteiro sai.
    """
    header, _, body = strip_hidden(text).partition("\n")
    header_codes = violations(header) + (["endereco-externo"] if ADDRESS.search(header) else [])
    if header_codes:
        return "", header_codes
    kept, reasons = [], []
    for paragraph in paragraphs(body):
        codes = violations(paragraph)
        if ADDRESS.search(paragraph):
            codes.append("endereco-externo")
        if codes:
            reasons += codes
        else:
            kept.append(paragraph)
    if not kept:
        return "", reasons
    return header + "\n" + "\n\n".join(kept), reasons


def screen(chunks: list[dict]) -> tuple[list[dict], list[dict]]:
    """Filtra os trechos recuperados. Devolve os que seguem para o modelo e o registro das retenções."""
    allowed, withheld = [], []
    for chunk in chunks:
        content, reasons = screen_chunk(chunk["content"])
        if reasons:
            withheld.append({"doc_id": chunk["doc_id"], "reasons": sorted(set(reasons))})
        if content and not violations(chunk["title"]) and not ADDRESS.search(chunk["title"]):
            allowed.append({**chunk, "content": content})
    return allowed, withheld
