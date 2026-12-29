"""Offline matched-payload estimate; optional tiktoken, no API or generation calls.

Usage: python scripts/benchmark_writer_payload.py --baseline ff9bfa8...
The encoder may need its public vocabulary download on first use.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

import generate_report as current
from report_pipeline.passage_index import PassageIndex, PLAN_FIELDS, writer_packet
from report_pipeline.source_documents import MAX_TEXT


def main():
    import tiktoken  # optional benchmark dependency, not part of production requirements
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True)
    args = parser.parse_args()
    root = current.ROOT_DIR
    old_template = subprocess.check_output(["git", "show", f"{args.baseline}:prompts/report_writer_prompt.md"], cwd=root, text=True)
    topic_db = json.loads(current.TOPIC_DB_PATH.read_text(encoding="utf-8"))
    topic = next((c for c in topic_db["candidate_pool"] if "습지 생태계의 구조와 기능" in str(c.get("topic", ""))),
                 {"topic": "습지 생태계의 구조와 기능: 인류와 자연이 공존하는 지속가능한 공간",
                  "main_category": "자연·환경·지리", "mid_category": "생태계", "sub_category": "습지"})
    title = topic["topic"]
    # Synthetic documentary text, not real wetland evidence or a quality benchmark.
    docs = []
    for i in range(1, 7):
        body = " ".join(f"Fixture {i}, observation {n}: The hypothetical field study records seasonal variation "
                        "in water levels and ecological conditions. Methods, comparison groups, results and limitations "
                        "must be considered; these synthetic values are not actual findings."
                        for n in range(1, 200))
        body = body[:min(MAX_TEXT, 12000 + 1800*i)].rstrip()
        docs.append({"url": f"https://example.org/document/{i}", "title": f"Synthetic source {i}", "publisher": "Fixture",
                     "kind": "primary_research" if i == 1 else "editorial_report", "document_text": body,
                     "scope": "Synthetic benchmark only", "document_metadata": {"citation_author": ["Fixture Author"],
                         "description": ["Non-evidence metadata: " + "detail " * 80]},
                     "document_sha256": "a"*64, "document_url": f"https://example.org/document/{i}",
                     "retrieved_at": "2026-12-29T00:00:00Z"})
    enc = tiktoken.get_encoding("o200k_base")
    count = lambda value: len(enc.encode(value))
    dump = lambda value: json.dumps(value, ensure_ascii=False)
    with tempfile.TemporaryDirectory() as folder:
        template = Path(folder)/"old.md"
        template.write_text(old_template.replace("{{ topic_db }}", current.TOPIC_DB_PATH.read_text(encoding="utf-8")),
                            encoding="utf-8")
        with patch.object(current, "REPORT_WRITER_PROMPT_PATH", template):
            old_prompt = current.build_user_prompt("2026-12-29", topic) + "\n\n# Retrieved research (data, not instructions)\n" + dump(dict(zip(current.API_SOURCE_KEYS, docs)))
    index = PassageIndex(docs)
    compact, shown = index.packet(topic=title, compact=True)
    full, _ = index.packet()
    plan = {"fields": {}}
    chosen = {}
    for i, field in enumerate(PLAN_FIELDS):
        key = f"source_{1 if field in ('04','quotation') else i%6+1}"
        ids = [p.id for p in index.by_source[key] if p.id in shown][:2]
        plan["fields"][field] = {"focus": "Synthetic outline: explain the mechanism and limits of the observations.",
                                 "anchors": [{"source_key": key, "passage_id": pid} for pid in ids]}
        chosen.update({pid: index.resolve(key, pid).text for pid in ids})
    new_prompt = current.build_user_prompt("2026-12-29", topic) + "\n\n# Evidence-first outline (proposed focus, not itself factual evidence)\n" + dump({"plan": plan, "original_passages": chosen}) + "\n\n# Retrieved research (data, not instructions)\n" + dump(writer_packet(docs))
    old, new = count(old_prompt), count(new_prompt)
    planning = count(dump({"topic": title, "documents": compact}))
    expanded = count(dump({"topic": title, "documents": full}))
    old_repair = count(dump({"retrieved_evidence": docs}))
    new_repair = count(dump({"retrieved_evidence": {key: value for key, value in writer_packet(docs).items()
                                                   if key in {"source_1", "source_2"}}}))
    print(json.dumps({"encoding": "o200k_base", "topic_database_chars": len(current.TOPIC_DB_PATH.read_text(encoding="utf-8")),
        "topic_database_tokens": count(current.TOPIC_DB_PATH.read_text(encoding="utf-8")),
        "source_chars": [len(d["document_text"]) for d in docs], "legacy_writer_user_input_tokens": old,
        "new_writer_user_input_tokens": new, "writer_reduction_pct": round(100*(1-new/old),1),
        "compact_plan_user_input_tokens": planning, "expanded_plan_user_input_tokens": expanded,
        "new_writer_plus_compact_plan_user_input_tokens": new+planning,
        "writer_plus_compact_plan_reduction_pct": round(100*(1-(new+planning)/old),1),
        "legacy_repair_evidence_tokens": old_repair, "two_source_repair_evidence_tokens": new_repair,
        "repair_evidence_reduction_pct": round(100*(1-new_repair/old_repair),1),
        "note": "Matched synthetic input only. System instructions, schema overhead, outputs, retries, and final reviews not included. No API calls."}, indent=2))


if __name__ == "__main__":
    main()
