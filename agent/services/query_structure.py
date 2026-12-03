from __future__ import annotations

from collections import defaultdict
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from agent.llm import StructuredLLMProvider
from agent.models import AgentState, GroundedCondition
from agent.services.context_manager import ContextManager


KEEP_REMAINDER = re.compile(
    r"(?:[，,。；;]|且|并且|并)?\s*(?:其他|其它|其余|剩余)(?:的)?(?:筛选条件|筛选项|条件|设置|口径)(?:保持)?不变[。！？!?]?$"
)
_EXPLICIT_GROUP = re.compile(r"分别|各自|各有")
_GROUP_EVIDENCE = re.compile(r"分别|各自|各有|各算|拆开|分开|逐一|逐个|每个")
_TOTAL_EVIDENCE = re.compile(r"一共|合计|总共|加起来")
_OR_EVIDENCE = re.compile(r"或者?|任一")
_AND_LIST = re.compile(r"[市省]?\s*(?:和|与|及|、)\s*")
_BRANCH_BOUNDARY = re.compile(r"[，,。；;、？！!?]|并且|同时|以及|且")
_REPLACE = re.compile("|".join(ContextManager.REPLACE_MARKERS))


class QueryStructure(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: Literal["group_values", "combine_values", "replace_value", "unclear"]
    dimension: str
    values: list[str] = Field(max_length=20)
    evidence: str = Field(max_length=80)


def _dimension_values(state: AgentState) -> dict[str, list[GroundedCondition]]:
    values = defaultdict(list)
    for item in state.grounded_conditions:
        if (item.semantic_type == "dimension" and item.status == "resolved" and item.operator == "eq"
            and item.target and item.scope is None and item.original_surface in state.user_query):
            values[item.target].append(item)
    return {key: sorted(items, key=lambda item: state.user_query.index(item.original_surface))
            for key, items in values.items() if len(items) >= 2}


def _resolve_or_scopes(state: AgentState, cues: list[re.Match[str]]) -> None:
    if not cues:
        return
    query = state.user_query
    terms = [item for item in state.grounded_conditions if item.semantic_type == "dimension"
             and item.status == "resolved" and item.target and item.scope is None]
    excluded = [item for item in terms if item.operator == "neq"]
    state.exclusion_or_scoped = all(
        any(
            before.target == after.target
            and re.search(re.escape(before.original_surface) + r"(?:的?客户)?\s*$", query[:cue.start()])
            and re.match(r"\s*" + re.escape(after.original_surface), query[cue.end():])
            for before in excluded for after in excluded if before is not after
        ) for cue in cues
    )
    if state.exclusion_or_scoped or len(cues) != 1:
        return

    cue = cues[0]
    left, right = _BRANCH_BOUNDARY.split(query[:cue.start()])[-1], _BRANCH_BOUNDARY.split(query[cue.end():])[0]
    branches = [[item for item in terms if item.operator == "eq" and item.original_surface in part] for part in (left, right)]
    dimensions = [{item.target for item in branch} for branch in branches]
    if (len(dimensions[0]) >= 2 and dimensions[0] == dimensions[1]
        and all(len(branch) == len(targets) for branch, targets in zip(branches, dimensions))):
        if any(
            item.operator and item.status == "resolved" and (item not in terms or item.operator != "eq")
            and any(item.original_surface in part for part in (left, right))
            for item in state.grounded_conditions
        ):
            state.grounded_conditions.append(GroundedCondition(
                condition_id=f"c{len(state.grounded_conditions) + 1}", original_surface="或条件的范围",
                semantic_type="dimension", status="ambiguous", confidence=0.0, source="query_structure",
                question="请明确哪些条件只适用于其中一组，哪些条件两组都必须满足。",
            ))
        else:
            state.dimension_alternatives = [[(item.target, item.original_surface) for item in branch] for branch in branches]


def resolve_query_structure(
    state: AgentState, dimensions: dict, provider: StructuredLLMProvider | None,
) -> str | None:
    """Interpret coordination without letting the model supply data or a query plan."""
    query = state.user_query
    previous = state.conversation_context.get("previous_plan")
    marker = _REPLACE.search(query) if previous else None
    group_cue = _GROUP_EVIDENCE.search(query) if not previous else None
    total_cue = _TOTAL_EVIDENCE.search(query) if not previous else None
    or_cues = list(_OR_EVIDENCE.finditer(query)) if not previous else []
    _resolve_or_scopes(state, or_cues)
    if state.dimension_alternatives or state.exclusion_or_scoped:
        return None
    if not (marker or group_cue or total_cue or or_cues or _AND_LIST.search(query)):
        return None

    candidates = _dimension_values(state)
    if len(candidates) != 1:
        return None
    dimension, entries = next(iter(candidates.items()))
    surfaces = [item.original_surface for item in entries]
    starts = [query.index(surface) for surface in surfaces]
    adjacent = [query[start + len(surface):end] for start, surface, end in zip(starts, surfaces, starts[1:])]
    local_or = bool(or_cues) and all(
        any(
            start + len(surface) <= cue.start() and cue.end() <= end
            and re.fullmatch(r"[市省]?\s*(?:或者?|任一)\s*", query[start + len(surface):end])
            for start, surface, end in zip(starts, surfaces, starts[1:])
        ) for cue in or_cues
    )
    if marker:
        prefix_match = ContextManager.BA_REPLACEMENT_PREFIX.match(query)
        if len(entries) != 2 or not prefix_match:
            return None
        old, new = entries
        prefix = query[:marker.start()]
        old_text = prefix[prefix_match.end():]
        ending = {"city": "市", "province": "省"}.get(dimension, "")
        if old_text not in {old.original_surface, old.original_surface + ending} or new.original_surface not in query[marker.end():]:
            return None
        old_values = [item.get("value") for item in ContextManager._find_filters(previous, dimension) if item.get("operator") == "eq"]
        if old_values != [old.value]:
            state.replacement_conflict = True
            state.grounded_conditions.append(GroundedCondition(
                condition_id=f"c{len(state.grounded_conditions) + 1}", original_surface="上一问的原筛选值",
                semantic_type="dimension", target=dimension, status="ambiguous", confidence=0.0,
                source="query_structure", reason="原筛选值与上一问不一致。",
                question="要替换的原值与上一问不一致，请确认要改成哪个值。",
            ))
            return None
        operation, cue = "replace_value", marker
    elif group_cue and (not or_cues or local_or):
        operation, cue = "group_values", group_cue
    elif not group_cue and (local_or or (total_cue and not or_cues)):
        operation, cue = "combine_values", total_cue or or_cues[0]
    elif (not (group_cue or or_cues or previous) and not re.search(r"同时在|同时属于|同时满足", query)
          and all(_AND_LIST.fullmatch(gap) for gap in adjacent)):
        state.combined_dimension = dimension
        return None
    else:
        return None

    confirmed = operation != "group_values" or bool(_EXPLICIT_GROUP.search(query))
    if provider is not None:
        try:
            answer = provider.generate_structured(
                system_prompt=(
                    'Interpret how the grounded values relate. Return only JSON with keys operation, dimension, '
                    'values, evidence. Choose group_values for separate results per listed value, combine_values '
                    'for a total or alternatives within this dimension, replace_value '
                    'for changing an old value to a new one, or unclear. Copy dimension and all values from '
                    'grounded_values, in original sentence order (old then new for replacement). Copy a short '
                    'evidence phrase verbatim from the query, such as "分别" or "换成". Never infer new values.'
                ),
                payload={"query": query, "grounded_values": {dimension: surfaces}},
                response_model=QueryStructure,
            )
            approved = (
                answer.operation == operation and answer.dimension == dimension and answer.values == surfaces
                and bool(answer.evidence) and any(
                    match.start() <= cue.start() and match.end() >= cue.end()
                    for match in re.finditer(re.escape(answer.evidence), query)
                )
            )
            state.add_trace("interpret_query_structure", "applied" if approved else "rejected", source="provider",
                            output_summary={"operation": operation, "dimension": dimension})
            confirmed = confirmed or approved
        except Exception:
            state.add_trace("interpret_query_structure", "failed", source="provider",
                            output_summary={"error_code": "STRUCTURE_PROVIDER_ERROR"})

    if not confirmed:
        state.grounded_conditions.append(GroundedCondition(
            condition_id=f"c{len(state.grounded_conditions) + 1}", original_surface="并列条件",
            semantic_type="dimension", target=dimension, status="ambiguous", confidence=0.0,
            source="query_structure", reason="无法确定多个值应如何组合。",
            question="你是想对这些值分别统计，还是一起统计？",
        ))
    elif operation == "group_values":
        state.grouped_dimension = dimension
    elif operation == "combine_values":
        state.combined_dimension = dimension
    else:
        suffix = query[marker.end():]
        if ending and suffix.startswith(new.original_surface + ending):
            suffix = new.original_surface + suffix[len(new.original_surface) + len(ending):]
        return prefix[:-len(old_text)] + dimensions[dimension]["name"] + marker.group() + suffix
    return None
