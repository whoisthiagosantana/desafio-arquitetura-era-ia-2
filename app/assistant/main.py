import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException
from opentelemetry.trace import SpanKind

from . import cache, config, content_policy, db, hr, knowledge, llm, retrieval, telemetry
from .prompt import build_messages
from .schemas import AskRequest, AskResponse, DocumentRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("assistant.main")


@asynccontextmanager
async def lifespan(_: FastAPI):
    telemetry.setup()
    db.init()
    knowledge.seed()
    yield


app = FastAPI(title="Vereda RH - assistente", lifespan=lifespan)


def require_tenant(tenant_id: str | None) -> str:
    if not tenant_id:
        raise HTTPException(status_code=401, detail="tenant não identificado")
    return tenant_id


def require_hr(role: str | None) -> None:
    if role != "hr":
        raise HTTPException(status_code=403, detail="apenas o RH da empresa pode gerenciar documentos")


def parse_model_output(text: str) -> tuple[str, list[str]]:
    try:
        data = json.loads(text)
        return str(data["answer"]), [str(s) for s in data.get("sources", [])]
    except (ValueError, KeyError, TypeError):
        return text, []


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/ask", response_model=AskResponse)
def ask(body: AskRequest,
        x_tenant_id: str | None = Header(default=None),
        x_employee_id: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)

    with telemetry.span("ask", **{"app.tenant_id": tenant_id, "app.employee_id": x_employee_id or ""}) as span:
        telemetry.set_content(span, "app.question", body.question)
        response = answer_question(tenant_id, x_employee_id, body.question)
        span.set_attribute("app.origin", response["origin"])
        telemetry.set_content(span, "app.answer", response["answer"])
        return response


def answer_question(tenant_id: str, employee_id: str | None, question: str) -> dict:
    # Pergunta sobre a própria situação não lê nem grava cache: a resposta depende de quem perguntou
    # e do estado atual do sistema de RH (docs/adr/0001).
    reusable = not hr.is_personal(question)
    # A versão é lida antes da busca: se a base mudar no meio, a resposta fica gravada na geração antiga.
    scope = cache.Scope(tenant_id, knowledge.version(tenant_id))

    with telemetry.span("cache.exact.lookup", **{"app.cache.eligible": reusable}) as span:
        cached = cache.get_exact(scope, question) if reusable else None
        span.set_attribute("app.cache.hit", cached is not None)
    if cached is not None:
        return {**cached, "origin": "exact_cache"}

    embedding = llm.embed([question])[0]
    with telemetry.span("cache.semantic.lookup", **{"app.cache.eligible": reusable}) as span:
        semantic = cache.get_semantic(scope, embedding) if reusable else None
        span.set_attribute("app.cache.hit", semantic is not None)
        if semantic is not None:
            span.set_attribute("app.semantic_similarity", semantic[1])
    if semantic is not None:
        return {**semantic[0], "origin": "semantic_cache"}

    employee = None
    if employee_id and not reusable:
        with telemetry.span("hr.employee.lookup", kind=SpanKind.CLIENT) as span:
            employee = hr.get_employee(tenant_id, employee_id)
            span.set_attribute("app.hr.found", employee is not None)

    with telemetry.span("retrieval.search", **{"app.retrieval.top_k": config.RETRIEVAL_TOP_K,
                                               "app.knowledge.version": scope.kb_version}) as span:
        retrieved = retrieval.search(tenant_id, embedding)
        span.set_attribute("app.retrieval.documents", [c["doc_id"] for c in retrieved])

    with telemetry.span("context.screen") as span:
        chunks, withheld = content_policy.screen(retrieved)
        span.set_attribute("app.context.withheld", len(withheld))
        span.set_attribute("app.context.withheld_reasons",
                           [f"{w['doc_id']}:{','.join(w['reasons'])}" for w in withheld])

    text, _ = llm.chat(build_messages(tenant_id, question, chunks, employee))
    answer, cited = parse_model_output(text)

    titles = {c["doc_id"]: c["title"] for c in chunks}
    sources = [{"document_id": doc_id, "title": titles[doc_id]} for doc_id in dict.fromkeys(cited)
               if doc_id in titles]
    response = {"answer": answer, "sources": sources}

    with telemetry.span("cache.write", **{"app.cache.eligible": reusable}):
        if reusable:
            cache.put_exact(scope, question, response)
            cache.put_semantic(scope, question, embedding, response)
    return {**response, "origin": "model"}


@app.get("/admin/documents")
def list_documents(x_tenant_id: str | None = Header(default=None), x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    return knowledge.list_documents(tenant_id)


@app.post("/admin/documents")
def publish_document(body: DocumentRequest,
                     x_tenant_id: str | None = Header(default=None),
                     x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    violations = content_policy.review_document(body.title, body.content)
    if violations:
        log.warning("documento recusado tenant=%s doc_id=%s motivos=%s", tenant_id, body.doc_id, violations)
        raise HTTPException(status_code=422, detail={
            "message": "documento recusado pela política de conteúdo da base de conhecimento",
            "reasons": [{"code": code, "description": content_policy.REASONS[code]} for code in violations]})
    knowledge.upsert_document(tenant_id, body.doc_id, body.title, body.content)
    return {"doc_id": body.doc_id, "reindex": knowledge.reindex(tenant_id)}


@app.delete("/admin/documents/{doc_id}")
def revoke_document(doc_id: str,
                    x_tenant_id: str | None = Header(default=None),
                    x_role: str | None = Header(default=None)):
    tenant_id = require_tenant(x_tenant_id)
    require_hr(x_role)
    if not knowledge.delete_document(tenant_id, doc_id):
        raise HTTPException(status_code=404, detail="documento não encontrado")
    return {"doc_id": doc_id, "reindex": knowledge.reindex(tenant_id)}
