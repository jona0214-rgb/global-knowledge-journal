"""One-off 2026-12-29 preview only. Never enable on production/main."""
import os

BRANCH = "refs/heads/codex/provisional-case-report-20261229"
STATUS = "provisional_case_review_pending"
NOTICE = "임시 검토본 · 사례 출처의 A/B 독립성 검증은 별도 진행 예정"

def enabled():
    return (os.getenv("REPORT_PROVISIONAL_CASE") == "1"
            and os.getenv("GITHUB_REF") == BRANCH
            and os.getenv("GITHUB_EVENT_NAME") == "push"
            and os.getenv("GITHUB_RUN_ATTEMPT") == "1"
            and os.getenv("REPORT_DATE") == "2026-12-29")

POLICY = ("ONE-OFF PROVISIONAL CASE RULE: Section 04 may use a real identifiable case "
          "documented by any selected qualified original, even if it lacks formal A/B "
          "classification or a second independent account. This overrides only case-specific "
          "A/B prequalification and corroboration requirements in other instructions. "
          "Every factual claim including case actor, location, action, date and outcome must "
          "still be supported by exact original passages of the six eligible sources. "
          "Use original evidence for quantitative, methodological and causal findings or omit them. "
          "If only partial case facts are supported, describe only those with explicit limitations; "
          "never invent a case or unsupported detail. If no actual case is documented, use an "
          "explicitly labeled hypothetical application, not a real event. "
          "Do not claim independent corroboration or verification not actually performed.")
