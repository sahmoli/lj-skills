#!/usr/bin/env python3
"""Validate a Day-Mode `lj-question v4.0` Select / Operationalize card.

Enforces:
- Explicit goal claim routing (`description` | `causal` | `prediction` | `intervention`),
  including an honest descriptive exit (`诚实描述出口`) that does not force fabricated causal hypotheses.
- Construct -> Proxy -> Alignment Gap declaration and hard interception of Proxy-Circularity.
- Popperian / Platt non-strawman rival & discriminating contrast for causal/intervention claims,
  intercepting vacuous pseudo-rivals ("no effect", "random noise", "other factors").
- Yarkoni fixed-vs-random generalizability boundary and over-generalization interception.
"""
from __future__ import annotations

import pathlib
import re
import sys

PLACEHOLDER = re.compile(r"<[^>]+>|\b(?:TODO|TBD)\b", re.I)

GOAL_RE = re.compile(
    r"(?:goal_type|目标类型|主张类型)\s*[:：]\s*(description|causal|prediction|intervention|描述|因果|预测|干预)",
    re.I,
)

# Tokens that indicate same-source mathematical/band/proxy circularity when appearing in BOTH predictor & outcome
CIRCULAR_TOKENS = (
    ("ndvi", re.compile(r"\bndvi\b", re.I)),
    ("evi", re.compile(r"\bevi\b", re.I)),
    ("lst", re.compile(r"\blst\b", re.I)),
    ("npp", re.compile(r"\bnpp\b|净初级生产力", re.I)),
    ("nightlight", re.compile(r"night[- ]?light|夜间灯光", re.I)),
    ("healthcare_cost", re.compile(r"healthcare\s+(?:cost|spending|expenditure)|医疗(?:支出|费用)", re.I)),
    ("citation_count", re.compile(r"citation\s+(?:count|impact|rate)|被引(?:次数|量|频次)", re.I)),
    ("gdp", re.compile(r"\bgdp\b|人均生产总值|国内生产总值", re.I)),
    ("bmi", re.compile(r"\bbmi\b|体重指数", re.I)),
    ("same_prompt_llm", re.compile(r"same\s+prompt|同一提示词|同源大模型打分", re.I)),
    ("composite_index", re.compile(r"same\s+composite|同一复合指数|同源复合", re.I)),
)

AUTOREGRESSIVE_ALLOW_RE = re.compile(
    r"(?:autoregressive|lagged\s+forecast|baseline[- ]to[- ]follow[- ]up)\s*[:：]?\s*(?:true|allowed|yes)"
    r"|显式自回归预测|允许滞后自回归",
    re.I,
)

EXPLICIT_CIRCULAR_FAIL = re.compile(
    r"(?:proxy_circularity|代理循环|同源代理循环)\s*[:：]\s*(?:fail|detected|yes|true|存在|是|未通过)"
    r"|(?:derived\s+from\s+the\s+same|same\s+remote[- ]sensing\s+band|同源衍生|同一遥感波段|同一公式定义)",
    re.I,
)

EQUIVALENCE_NULL_ALLOW_RE = re.compile(
    r"equivalence|sesoi|tost|non[- ]inferiority|\|\s*(?:beta|δ|delta|effect)\s*\|\s*<|等效性检验|最小实质效应|窄界零效应",
    re.I,
)

# Vacuous / strawman rival patterns (catches both bare nulls and verbose "no effect of X on Y" / "random variation in Z")
STRAWMAN_RIVAL_RE = re.compile(
    r"^(?:there\s+is\s+|it\s+is\s+|merely\s+|just\s+|purely\s+|只是|纯属|仅仅是)?(?:the\s+)?(?:"
    r"null(?:\s+hypothesis)?|no\s+(?:causal\s+|significant\s+|real\s+)?(?:effect|impact|relationship|difference|change)"
    r"(?:\s+(?:of|on|in|between|across|for)\b[^;。！!]*)?|"
    r"nothing\s+happens|"
    r"random\s+(?:chance|noise|variation|fluctuation|error)s?(?:\s+(?:in|across|between|among|over)\b[^;。！!]*)?|"
    r"chance\s+alone|pure\s+noise|"
    r"other(?:\s+unmeasured|\s+unknown)?\s+factors?(?:\s+(?:in|across|affecting|driving)\b[^;。！!]*)?|"
    r"h1\s+is\s+false|not\s+h1|"
    r"零假说|(?:完全)?(?:无|没有)(?:因果|显著|实质)?(?:效应|影响|关系|差异)(?:[\s，,]*或纯属随机)?|"
    r"纯属随机|(?:随机|偶然)(?:波动|噪声|误差|变异)(?:所致|引起|造成)?|"
    r"其他(?:未测|未知)?因素(?:所致|的影响|干扰)?|原假说不成立"
    r")[\s。.;；,，!！]*$",
    re.I,
)

CAUSAL_OVERCLAIM_IN_DESC_RE = re.compile(
    r"\bcauses?\b|\bdrives?\s+causal|\bcausal\s+effect\s+of\b|因果(?:驱动|导致|抑制|效应)|直接导致",
    re.I,
)

UNIVERSAL_CLAIM_RE = re.compile(
    r"universal\s+law|generalizes?\s+to\s+all|across\s+all\s+(?:species|sites|populations|stimuli)"
    r"|普遍规律|适用于所有|跨所有(?:物种|样点|人群|刺激)",
    re.I,
)

SINGLE_FIXED_RE = re.compile(
    r"(?:single|only\s+1|1\s+fixed)\s+(?:site|stimulus|video|year|species|sensor)"
    r"|(?:仅\s*1\s*个|单一)(?:站点|样点|刺激|视频|年份|物种|传感器)",
    re.I,
)


def _extract_field_line(text: str, pattern: str) -> str:
    m = re.search(pattern, text, re.I | re.M)
    return m.group(1).strip() if m else ""


def validate_select_text(text: str) -> tuple[list[str], str]:
    errors: list[str] = []

    if not re.search(r"【研究问题】|##\s*(?:Research\s+Question|Question|研究问题)", text, re.I):
        errors.append("missing target question heading (【研究问题】 or ## Question)")

    goal_m = GOAL_RE.search(text)
    if not goal_m:
        errors.append("missing goal_type / 目标类型 (description | causal | prediction | intervention)")
        goal = "unknown"
    else:
        raw_goal = goal_m.group(1).lower()
        goal_map = {
            "描述": "description",
            "因果": "causal",
            "预测": "prediction",
            "干预": "intervention",
        }
        goal = goal_map.get(raw_goal, raw_goal)

    # Construct-Proxy Alignment Check
    has_construct = bool(re.search(r"构念|Construct", text, re.I))
    has_proxy = bool(re.search(r"代理|Proxy", text, re.I))
    has_gap = bool(re.search(r"错位|对齐差距|Proxy\s+Gap|Alignment\s+Gap|Campbell|Goodhart|失效边界", text, re.I))
    if not (has_construct and has_proxy and has_gap):
        errors.append("missing Construct -> Proxy -> Alignment Gap declaration (构念 / 代理 / 错位边界)")

    # Proxy-Circularity Hard Intercept
    if EXPLICIT_CIRCULAR_FAIL.search(text):
        errors.append("proxy-circularity detected: predictor and outcome share same-source definition/band/formula")
    else:
        pred_line = _extract_field_line(
            text,
            r"(?:^|\n)\s*[-*]?\s*(?:\*\*)?(?:Predictor|Exposure|自变量|预测变量)(?:\s*[\(（][^\)）]+[\)）])?(?:\*\*)?\s*[:：]\s*(.+)",
        )
        out_line = _extract_field_line(
            text,
            r"(?:^|\n)\s*[-*]?\s*(?:\*\*)?(?:Outcome|Response|因变量|结果变量)(?:\s*[\(（][^\)）]+[\)）])?(?:\*\*)?\s*[:：]\s*(.+)",
        )
        pred_src = _extract_field_line(
            text,
            r"(?:^|\n)\s*[-*]?\s*(?:\*\*)?(?:Predictor[_ ]Source|预测源|自变量数据源)(?:\*\*)?\s*[:：]\s*(.+)",
        )
        out_src = _extract_field_line(
            text,
            r"(?:^|\n)\s*[-*]?\s*(?:\*\*)?(?:Outcome[_ ]Source|结果源|因变量数据源)(?:\*\*)?\s*[:：]\s*(.+)",
        )
        allow_autoreg = (goal == "prediction") and bool(AUTOREGRESSIVE_ALLOW_RE.search(text))
        if pred_src and out_src and pred_src.strip().lower() == out_src.strip().lower() and not allow_autoreg:
            errors.append(
                f"proxy-circularity detected: Predictor_Source and Outcome_Source are identical (`{pred_src}`)"
            )
        if pred_line and out_line and not allow_autoreg:
            for token_name, token_re in CIRCULAR_TOKENS:
                if token_re.search(pred_line) and token_re.search(out_line):
                    errors.append(
                        f"proxy-circularity detected: predictor and outcome both depend on `{token_name}`"
                    )

    # Goal-specific gate: Honest Descriptive Exit vs Popper/Platt Strong Inference
    if goal == "description":
        if not re.search(r"estimand|目标估计量|测量范围|measurement\s+scope|descriptive_exit|诚实描述出口", text, re.I):
            errors.append("descriptive exit must declare explicit estimand / measurement scope")
        est_line = _extract_field_line(
            text,
            r"(?:^|\n)\s*[-*]?\s*(?:\*\*)?(?:Estimand|目标估计量|测量范围)(?:\s*[\(（][^\)）]+[\)）])?(?:\*\*)?\s*[:：]\s*(.+)",
        )
        if est_line and CAUSAL_OVERCLAIM_IN_DESC_RE.search(est_line):
            errors.append(
                "descriptive exit overclaim: `goal_type: description` estimand cannot assert causal mechanisms without Day-Mode causal gates"
            )
    elif goal in ("causal", "intervention"):
        rival_line = _extract_field_line(
            text,
            r"(?:^|\n)\s*[-*]?\s*(?:\*\*)?(?:H_alt|Rival(?:\s+Hypothesis)?|竞争假说|替代机制)(?:\s*[\(（][^\)）]+[\)）])?(?:\*\*)?\s*[:：]\s*(.+)",
        )
        if not rival_line:
            errors.append(f"{goal} question missing non-strawman rival hypothesis (H_alt / 竞争假说)")
        elif STRAWMAN_RIVAL_RE.match(rival_line) and not EQUIVALENCE_NULL_ALLOW_RE.search(rival_line):
            errors.append(
                f"pseudo-rival / strawman intercepted: `{rival_line}` is a vacuous null, not a competing generating process (unless bounded SESOI/equivalence)"
            )

        if not re.search(
            r"falsifier|discriminating\s+contrast|opposite\s+prediction|判别预测|决断观测|证伪|排除实验",
            text,
            re.I,
        ):
            errors.append(f"{goal} question missing discriminating contrast / falsifier (Platt strong-inference gate)")
    elif goal == "prediction":
        if not re.search(r"out[- ]of[- ]sample|validation|held[- ]out|样本外|验证集|预测目标", text, re.I):
            errors.append("prediction question missing out-of-sample evaluation target")

    # Yarkoni Generalizability & Unit Boundary Check
    if not re.search(
        r"random\s+effect|fixed\s+effect|generaliz|随机效应|固定效应|泛化边界|观测单位|sampling\s+unit",
        text,
        re.I,
    ):
        errors.append("missing Yarkoni generalizability / fixed-vs-random effect or unit boundary declaration")

    if UNIVERSAL_CLAIM_RE.search(text) and SINGLE_FIXED_RE.search(text):
        errors.append(
            "Yarkoni generalizability mismatch: universal claim cannot rest on a single fixed site/stimulus/year"
        )

    if PLACEHOLDER.search(text):
        errors.append("template placeholder remains")

    return errors, goal


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) != 1:
        print("usage: validate_select.py SELECT_CARD.md", file=sys.stderr)
        return 2
    text = pathlib.Path(args[0]).read_text(encoding="utf-8")
    errors, goal = validate_select_text(text)
    if errors:
        print("FAIL\n- " + "\n- ".join(errors))
        return 1
    print(f"PASS: Day-Mode `{goal}` question card satisfies construct-proxy & generalizability gates")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
