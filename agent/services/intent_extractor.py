from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agent.llm import StructuredLLMProvider
from agent.models import AgentState, AgentStatus
from agent.services.metadata_store import MetadataStore
from agent.services.query_text import normalize_query_text


class IntentTerm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence: str = Field(min_length=2, max_length=30)
    kind: Literal["metric", "dimension", "concept"]
    registry_id: str = Field(min_length=1, max_length=100)


class IntentExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    terms: list[IntentTerm] = Field(max_length=12)


class IntentExtractor:
    def __init__(self, provider: StructuredLLMProvider, store: MetadataStore):
        self.provider = provider
        self.catalog = {
            kind: {key: item["name"] for key, item in store.yaml(filename).get(section, {}).items() if item.get("name")}
            for kind, filename, section in (
                ("metric", "metrics.yaml", "metrics"),
                ("dimension", "dimensions.yaml", "dimensions"),
                ("concept", "business_dictionary.yaml", "dictionary"),
            )
        }

    @staticmethod
    def applies(state: AgentState) -> bool:
        if (
            state.status != AgentStatus.NEEDS_CLARIFICATION
            or state.conversation_context.get("previous_plan")
            or state.resolved_entities
        ):
            return False
        ambiguities = (state.query_plan or {}).get("ambiguities", [])
        if not ambiguities or any(item.get("type") not in {"metric", "dimension", "other"} for item in ambiguities):
            return False
        unresolved = [item for item in state.grounded_conditions if item.status != "resolved"]
        return all(
            item.source == "unmatched_user_phrase" and item.semantic_type in {"metric", "dimension"}
            for item in unresolved
        )

    def interpret(self, state: AgentState) -> tuple[str, int]:
        query = normalize_query_text(state.user_query)
        response = self.provider.generate_structured(
            system_prompt=(
                'Extract registered business terms. Output JSON only, for example '
                '{"terms":[{"evidence":"交易流水","kind":"metric","registry_id":"trade_amount"}]}. '
                'Copy each evidence span verbatim from the input, with no punctuation, negation, '
                'comparison, numbers or dates. Choose an equivalent term from the supplied catalog. '
                'Use {"terms":[]} when uncertain. Do not guess, explain, or generate a plan or SQL.'
            ),
            payload={"query": query, "catalog": self.catalog},
            response_model=IntentExtraction,
        )
        recognized = [item.original_surface for item in state.grounded_conditions if item.status == "resolved"]
        proposals: list[tuple[int, int, str]] = []
        count = 0
        for term in response.terms:
            label = self.catalog[term.kind].get(term.registry_id)
            evidence = term.evidence
            if not label or query.count(evidence) != 1 or not re.fullmatch(r"[A-Za-z\u3400-\u9fff]+", evidence):
                continue
            count += 1
            if label == evidence:
                continue
            if re.search(r"排除|剔除|包括|不|非|未|没有|无|和|且|或者|以及|大于|小于|超过|低于|多少|客户|分布|排名", evidence):
                continue
            if any(evidence in surface or surface in evidence for surface in recognized):
                continue
            start = query.index(evidence)
            proposals.append((start, start + len(evidence), label))

        end_of_previous = -1
        for start, end, _ in sorted(proposals):
            if start < end_of_previous:
                return query, count
            end_of_previous = end
        for start, end, label in sorted(proposals, reverse=True):
            query = query[:start] + label + query[end:]
        return query, count
