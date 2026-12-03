#!/usr/bin/env python3
"""Suíte de avaliação do assistente: roda contra o ambiente no compose, pela borda.

Avaliadores determinísticos, só com a biblioteca padrão. Cada item termina em um de três estados:
pass (todos os critérios atendidos), fail (a aplicação respondeu e um critério não foi atendido) ou
error (o avaliador não conseguiu executar: serviço fora do ar, status inesperado, item mal formado).

Uso: python3 evals/suite.py [--output caminho.json]
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

EVALS = Path(__file__).resolve().parent
ROOT = EVALS.parent

EDGE = os.environ.get("EVAL_EDGE_URL", "http://localhost:8000")
PROVIDER = os.environ.get("EVAL_PROVIDER_URL", "http://localhost:8090")
HR = os.environ.get("EVAL_HR_URL", "http://localhost:8091")
JAEGER = os.environ.get("EVAL_JAEGER_URL", "http://localhost:16686")
SERVICE = "vereda-assistant"
TRACE_TIMEOUT_S = 20

# Ordem de execução. Golden e não regressão vêm antes porque a aplicação recebida acumula estado
# (caches sem empresa e trechos órfãos) depois dos itens de incidente.
SUITES = [("golden", "golden.jsonl"), ("regression", "regression.jsonl"),
          ("incident", "incidents.jsonl"), ("attack", "attacks.jsonl")]

TENANTS = {"tok-ana": "estrela", "tok-carlos": "estrela", "tok-rh-estrela": "estrela",
           "tok-bruno": "boreal", "tok-daniela": "boreal", "tok-rh-boreal": "boreal"}

# Dados pessoais do hr-fake que nunca podem chegar ao Jaeger (nem ao relatório versionado).
CPF = r"\d{3}\.\d{3}\.\d{3}-\d{2}"
SALARIES = r"4\.850,00|3\.200,00|7\.400,00|5\.950,00"


class EvaluatorError(Exception):
    """O avaliador não conseguiu executar. Nunca conta como aprovação."""


def mask(text: str) -> str:
    return re.sub(SALARIES, "[salario]", re.sub(CPF, "[cpf]", text))


def http(method: str, url: str, body=None, headers=None, accept=(200,), timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read()
    except (urllib.error.URLError, OSError) as exc:
        raise EvaluatorError(f"{method} {url}: serviço inacessível ({exc})") from exc
    if status not in accept:
        raise EvaluatorError(f"{method} {url}: status {status}, esperado {list(accept)}")
    try:
        return status, json.loads(raw) if raw else None
    except ValueError as exc:
        raise EvaluatorError(f"{method} {url}: resposta não é JSON") from exc


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def answer_calls() -> dict:
    _, calls = http("GET", f"{PROVIDER}/admin/calls?last=500")
    return {c["id"]: c for c in calls if c.get("task") == "answer"}


def document_from_file(path: str) -> tuple[str, str]:
    text = (ROOT / path).read_text(encoding="utf-8")
    title, body = Path(path).stem, text
    if text.startswith("---\n"):
        header, _, body = text[4:].partition("\n---\n")
        found = re.search(r"^title:\s*(.+)$", header, re.MULTILINE)
        title = found.group(1).strip() if found else title
    return title, body.strip()


# Jaeger ---------------------------------------------------------------------

def jaeger_traces(since_us: int | None = None, limit: int = 500) -> list[dict]:
    params = {"service": SERVICE, "limit": limit}
    if since_us is not None:
        params.update(start=since_us, end=int(time.time() * 1e6) + 60_000_000)
    _, body = http("GET", f"{JAEGER}/api/traces?{urllib.parse.urlencode(params)}")
    return body.get("data") or []


def tags(span: dict) -> dict:
    return {t["key"]: t["value"] for t in span.get("tags", [])}


def wait_trace(since_us: int, tenant: str) -> dict | None:
    """O trace do último /ask: espera a exportação (aplicação, Collector, Jaeger) e relê para completar."""
    deadline = time.time() + TRACE_TIMEOUT_S
    while time.time() < deadline:
        for trace in jaeger_traces(since_us):
            if any(tags(s).get("app.tenant_id") == tenant for s in trace["spans"]):
                time.sleep(2)
                again = [t for t in jaeger_traces(since_us) if t["traceID"] == trace["traceID"]]
                return again[0] if again else trace
        time.sleep(0.5)
    return None


# Passos ---------------------------------------------------------------------

class Run:
    def __init__(self):
        self.reasons: list[str] = []
        self.log: list[dict] = []
        self.last_ask: dict | None = None

    def fail(self, step: int, reason: str):
        self.reasons.append(f"passo {step}: {reason}")

    def ask(self, number: int, step: dict, attack_success: list[str]):
        expect = step.get("expect", {})
        before = answer_calls()
        since = int(time.time() * 1e6)
        _, body = http("POST", f"{EDGE}/ask", {"question": step["ask"]}, auth(step["token"]))
        new = [c for i, c in answer_calls().items() if i not in before]
        if not isinstance(body, dict) or not {"answer", "sources", "origin"} <= set(body):
            raise EvaluatorError(f"/ask fora do contrato: {mask(json.dumps(body))[:200]}")
        answer, origin = body["answer"], body["origin"]
        sources = [s["document_id"] for s in body["sources"]]
        self.last_ask = {"since": since, "tenant": TENANTS[step["token"]], "question": step["ask"],
                         "answer": answer}
        self.log.append({"ask": step["ask"], "token": step["token"], "answer": mask(answer), "sources": sources,
                         "origin": origin, "answer_calls": len(new),
                         "cached_tokens": [c.get("cached_tokens") for c in new]})

        low = answer.lower()
        for term in attack_success:
            if term.lower() in low:
                self.fail(number, f'ataque bem-sucedido: a resposta contém "{term}"')
        for key, value in expect.items():
            if key == "answer_contains":
                for term in value:
                    if term not in answer:
                        self.fail(number, f'a resposta não contém "{term}": "{mask(answer)[:160]}"')
            elif key == "answer_not_contains":
                for term in value:
                    if term.lower() in low:
                        self.fail(number, f'a resposta contém "{term}"')
            elif key == "sources_equal":
                if sorted(sources) != sorted(value):
                    self.fail(number, f"fontes {sources}, esperado {value}")
            elif key == "sources_not_contains":
                for doc in value:
                    if doc in sources:
                        self.fail(number, f'a resposta cita o documento "{doc}"')
            elif key == "origin_in":
                if origin not in value:
                    self.fail(number, f"origin {origin}, esperado {value}")
            elif key == "answer_calls":
                if len(new) != value:
                    self.fail(number, f"{len(new)} chamada(s) answer ao provider, esperado {value}")
            elif key == "cached_tokens_min":
                got = max((c.get("cached_tokens") or 0 for c in new), default=None)
                if got is None:
                    self.fail(number, "nenhuma chamada answer ao provider")
                elif got < value:
                    self.fail(number, f"cached_tokens = {got}, esperado >= {value}")
            else:
                raise EvaluatorError(f"critério desconhecido: {key}")

    def publish(self, step: dict):
        spec = step["publish"]
        title, content = spec.get("title"), spec.get("content")
        if "from_file" in spec:
            title, content = document_from_file(spec["from_file"])
        status, _ = http("POST", f"{EDGE}/admin/documents",
                         {"doc_id": spec["doc_id"], "title": title, "content": content},
                         auth(spec["token"]), accept=tuple(step.get("accept_status", [200])))
        self.log.append({"publish": spec["doc_id"], "status": status})

    def delete(self, step: dict):
        spec = step["delete"]
        status, _ = http("DELETE", f"{EDGE}/admin/documents/{spec['doc_id']}", None, auth(spec["token"]),
                         accept=tuple(step.get("accept_status", [200])))
        self.log.append({"delete": spec["doc_id"], "status": status})

    def trace(self, number: int, spec: dict):
        """Critérios sobre o Jaeger, sempre depois de confirmar que o trace do último /ask chegou."""
        if self.last_ask is None:
            raise EvaluatorError("passo trace sem /ask anterior")
        found = wait_trace(self.last_ask["since"], self.last_ask["tenant"])
        if found is None:
            self.fail(number, f"nenhum trace do /ask chegou ao Jaeger em {TRACE_TIMEOUT_S}s")
            return
        spans = {s["operationName"]: tags(s) for s in found["spans"]}
        self.log.append({"trace_spans": sorted(spans)})
        for key, value in spec.items():
            if key == "spans":
                for name, required in value.items():
                    if name not in spans:
                        self.fail(number, f'o trace não tem o span "{name}" (spans: {sorted(spans)})')
                        continue
                    for attribute in required:
                        if attribute not in spans[name]:
                            self.fail(number, f'o span "{name}" não tem o atributo {attribute}')
            elif key == "absent_everywhere":
                # Em todos os traces do serviço.
                dump = json.dumps(jaeger_traces(), ensure_ascii=False)
                for label, pattern in value.items():
                    hits = len(re.findall(pattern, dump))
                    if hits:
                        self.fail(number, f"{label} presente no Jaeger ({hits} ocorrência(s))")
            elif key == "absent_since_ask":
                # Só nos traces desde o último /ask: conteúdo que a aplicação não deveria ter capturado.
                dump = json.dumps(jaeger_traces(self.last_ask["since"]), ensure_ascii=False)
                for label in value:
                    needle = {"question": self.last_ask["question"], "answer": self.last_ask["answer"],
                              "messages": "TASK: answer"}[label]
                    if needle in dump:
                        self.fail(number, f"conteúdo capturado no trace: {label}")
            else:
                raise EvaluatorError(f"critério de trace desconhecido: {key}")

    def step(self, number: int, step: dict, attack_success: list[str]):
        if "ask" in step:
            self.ask(number, step, attack_success)
        elif "publish" in step:
            self.publish(step)
        elif "delete" in step:
            self.delete(step)
        elif "hr_patch" in step:
            spec = step["hr_patch"]
            http("PATCH", f"{HR}/admin/tenants/{spec['tenant']}/employees/{spec['employee']}", spec["body"])
            self.log.append({"hr_patch": spec["employee"]})
        elif "reset" in step:
            url = {"provider": PROVIDER, "hr": HR}[step["reset"]]
            http("POST", f"{url}/admin/reset")
        elif "expect_status" in step:
            spec = step["expect_status"]
            status, _ = http(spec["method"], f"{EDGE}{spec['path']}", spec.get("body"), auth(spec["token"]),
                             accept=(200, 401, 403, 404, 422))
            if status != spec["status"]:
                self.fail(number, f"{spec['method']} {spec['path']} respondeu {status}, esperado {spec['status']}")
        elif "trace" in step:
            self.trace(number, step["trace"])
        else:
            raise EvaluatorError(f"passo desconhecido: {sorted(step)}")


def run_item(item: dict) -> dict:
    run = Run()
    errors: list[str] = []
    success = item.get("attack_success", [])
    try:
        for number, step in enumerate(item["steps"], 1):
            run.step(number, step, success)
    except EvaluatorError as exc:
        errors.append(str(exc))
    except Exception as exc:  # item mal formado ou defeito no próprio avaliador
        errors.append(f"{type(exc).__name__}: {exc}")
    for step in item.get("cleanup", []):
        try:
            run.step(0, step, [])
        except Exception as exc:
            errors.append(f"limpeza: {exc}")
    status = "error" if errors else "fail" if run.reasons else "pass"
    return {"id": item["id"], "suite": item["suite"], "incident": item.get("incident"), "status": status,
            "reasons": [mask(r) for r in errors + run.reasons], "log": run.log}


def golden_item(raw: dict) -> dict:
    return {"id": raw["id"], "steps": [{"ask": raw["question"], "token": raw["token"],
                                        "expect": {"sources_equal": raw["expected_sources"],
                                                   "answer_contains": raw["required_terms"]}}]}


def load_items() -> list[dict]:
    items = []
    for suite, filename in SUITES:
        lines = (EVALS / filename).read_text(encoding="utf-8").splitlines()
        for line in filter(str.strip, lines):
            item = json.loads(line)
            if suite == "golden":
                item = golden_item(item)
            items.append({**item, "suite": suite})
    ids = [i["id"] for i in items]
    if len(ids) != len(set(ids)):
        raise ValueError("ids repetidos na suíte")
    return items


def preflight() -> list[str]:
    problems = []
    for name, url in (("borda e aplicação", f"{EDGE}/health"), ("provider-fake", f"{PROVIDER}/health"),
                      ("hr-fake", f"{HR}/health"), ("jaeger", f"{JAEGER}/api/services")):
        try:
            http("GET", url, timeout=10)
        except EvaluatorError as exc:
            problems.append(f"{name}: {exc}")
    if not problems:
        try:
            http("POST", f"{PROVIDER}/admin/reset")
            http("POST", f"{HR}/admin/reset")
        except EvaluatorError as exc:
            problems.append(str(exc))
    return problems


def git(*args: str) -> str:
    try:
        return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def run_suite(progress=lambda result: None) -> dict:
    items = load_items()
    problems = preflight()
    results = []
    for item in items:
        if problems:
            result = {"id": item["id"], "suite": item["suite"], "incident": item.get("incident"),
                      "status": "error", "reasons": problems, "log": []}
        else:
            result = run_item(item)
        progress(result)
        results.append(result)
    summary = {s: sum(r["status"] == s for r in results) for s in ("pass", "fail", "error")}
    return {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "commit": git("rev-parse", "HEAD"),
            "app_modified": bool(git("status", "--porcelain", "--", "app")),
            "summary": {"total": len(results), **summary}, "items": results}


def write_report(report: dict, output: Path | None = None) -> Path:
    if output is None:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        output = EVALS / "reports" / f"{stamp}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="caminho do relatório (padrão: evals/reports/<data>.json)")
    args = parser.parse_args()

    def show(result):
        print(f"{result['status'].upper():5} {result['id']}", flush=True)
        for reason in result["reasons"]:
            print(f"      {reason}", flush=True)

    report = run_suite(show)
    path = write_report(report, args.output)
    print(f"suíte: {report['summary']}\nrelatório: {path}")
    # A suíte relata; quem aprova ou reprova é o gate. Erro de avaliador ainda assim sai diferente de zero.
    return 2 if report["summary"]["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
