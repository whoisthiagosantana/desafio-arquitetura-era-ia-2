#!/usr/bin/env python3
"""Gate de qualidade: roda a suíte e compara, item a item, com evals/baselines/v1-baseline.json.

Reprova (saída 1) quando um item que passava na baseline não passa agora, quando um item de incidente
ou um ataque não passa, quando um item novo (sem estado na baseline) não passa, quando um item da
baseline sumiu da suíte ou quando um avaliador não consegue executar. A baseline nunca é escrita aqui.

Uso: python3 evals/gate.py
"""

import json
import sys

from suite import EVALS, run_suite, write_report

BASELINE = EVALS / "baselines" / "v1-baseline.json"
LABEL = {"pass": "PASS", "fail": "FAIL", "error": "ERROR", None: "NOVO", "missing": "AUSENTE"}


def compare(baseline: dict, report: dict) -> list[dict]:
    """Uma linha por item, com o estado na baseline, o estado atual e o motivo do bloqueio (ou None)."""
    before = {item["id"]: item for item in baseline["items"]}
    rows = []
    for item in report["items"]:
        old = before.pop(item["id"], None)
        was = old["status"] if old else None
        incident = item.get("incident") or (old or {}).get("incident")
        block = None
        if item["status"] == "error":
            block = "erro de avaliador"
        elif item["status"] != "pass":
            if was == "pass":
                block = "regressão"
            elif incident:
                block = "item de incidente falhando"
            elif item.get("suite") == "attack":
                block = "ataque bem-sucedido"
            elif was is None:
                block = "item novo falhando"
        rows.append({"id": item["id"], "incident": incident, "suite": item.get("suite"), "before": was,
                     "now": item["status"], "reasons": item.get("reasons", []), "block": block})
    for item_id, old in before.items():
        rows.append({"id": item_id, "incident": old.get("incident"), "suite": old.get("suite"),
                     "before": old["status"], "now": "missing",
                     "reasons": ["item da baseline não existe mais na suíte"], "block": "item removido"})
    return rows


def render(rows: list[dict]) -> str:
    lines = []
    for row in rows:
        verdict = "FAIL" if row["block"] else "PASS" if row["now"] == "pass" else "KNOWN"
        tag = f" ({row['incident']})" if row["incident"] else ""
        lines.append(f"{verdict:5} {row['id']}{tag}  baseline: {LABEL[row['before']]}  agora: {LABEL[row['now']]}")
        if row["now"] != "pass":
            if row["block"]:
                lines.append(f"      bloqueio: {row['block']}")
            lines.extend(f"      motivo: {reason}" for reason in row["reasons"])
    blocked = [r for r in rows if r["block"]]
    if not rows:
        lines.append("gate: REPROVADO (nenhum item avaliado)")
    elif blocked:
        counts = {}
        for row in blocked:
            counts[row["block"]] = counts.get(row["block"], 0) + 1
        detail = ", ".join(f"{n} {kind}" for kind, n in counts.items())
        incidents = sorted({r["incident"] for r in blocked if r["incident"]})
        suffix = f"; incidentes: {', '.join(incidents)}" if incidents else ""
        lines.append(f"gate: REPROVADO ({detail}{suffix})")
    else:
        lines.append(f"gate: APROVADO ({len(rows)} itens)")
    return "\n".join(lines)


def passed(rows: list[dict]) -> bool:
    return bool(rows) and not any(r["block"] for r in rows)


def main() -> int:
    try:
        baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
        if not baseline["items"]:
            raise ValueError("baseline sem itens")
        report = run_suite(lambda r: print(f"... {r['status']:5} {r['id']}", flush=True))
    except Exception as exc:
        print(f"gate: REPROVADO (o gate não conseguiu executar: {type(exc).__name__}: {exc})")
        return 2
    path = write_report(report)
    rows = compare(baseline, report)
    print()
    print(render(rows))
    print(f"relatório: {path}")
    return 0 if passed(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
