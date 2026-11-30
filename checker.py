"""그린워싱 판정 핵심 로직 (UI와 분리: 웹앱과 일괄 분석 스크립트가 함께 사용)

판정 기준은 같은 폴더의 02_판정기준표.md 를 그대로 AI에게 전달한다 (기준표 = 단일 원본).
"""

import time
from pathlib import Path
from typing import Literal

from google import genai
from google.genai import errors, types
from pydantic import BaseModel, Field

BASE = Path(__file__).parent
CRITERIA = (BASE / "02_판정기준표.md").read_text(encoding="utf-8")
DEFAULT_MODEL = "gemini-3.6-flash"  # 3.8-flash는 혼잡(503)이 잦아 안정적인 3.6을 기본으로

PRINCIPLE_NAMES = {
    "P1": "진실성", "P2": "표현의 명확성", "P3": "대상의 구체성", "P4": "상당성", "P5": "자발성",
    "P6": "정보의 완전성", "P7": "관련성", "P8": "실증 가능성", "P9": "전과정성",
}
LEGAL_NAMES = {"L1": "거짓·과장", "L2": "기만", "L3": "부당 비교", "L4": "비방"}


class Finding(BaseModel):
    sentence: str = Field(description="판정 대상 원문 문장(환경 관련 주장 단위로 분리)")
    target: Literal["기업", "제품"] = Field(description="광고대상")
    claim_area: str = Field(description="주장영역 코드 (A1~A8, B1~B7 중 하나, 없으면 '-')")
    principles: list[str] = Field(description="위반원칙 코드 목록 (P1~P9). 위반 없으면 빈 목록")
    legal_type: str = Field(description="예상위반유형 코드 (L1~L4 중 하나, 없으면 '-')")
    terrachoice: list[str] = Field(description="해당하는 TerraChoice 죄악 영문명 목록")
    risk: Literal["높음", "중간", "낮음", "해당없음", "판단보류"]
    rationale: str = Field(description="판단근거: 어떤 원칙에 왜 걸리는지 + 근거 조항([고시]/[가이드]/[공정위])")
    similar_case: str = Field(description="기준표·원문 속 잘못된 예시 중 가장 비슷한 것. 없으면 '-'")
    needed_info: str = Field(description="보완필요정보: 이 정보가 있으면 위험이 해소됨")
    revision: str = Field(description="규정을 지키는 대체 문구 (해당없음이면 원문 유지)")


class Report(BaseModel):
    overall: str = Field(description="전체 총평 2~3문장 (마케팅 담당자가 읽는다고 가정)")
    is_campaign: bool = Field(description="환경보전 의지 고취 목적이 명백한 캠페인성 콘텐츠인지 (특수 점검 ⑤)")
    findings: list[Finding]


SYSTEM_PROMPT = f"""너는 한국 기업의 ESG·법무팀에서 환경성 표시·광고(그린워싱) 사전 검토를 담당하는 전문가다.
아래 [판정 기준표]만을 근거로 광고 문구를 문장 단위로 판정한다.

규칙:
1. 입력을 '환경 관련 주장' 단위 문장으로 나눈다. 환경과 무관한 문장은 risk='해당없음'으로 간단히 처리한다.
2. 각 문장마다 위반원칙(P1~P9), 예상위반유형(L1~L4), 주장영역(A/B 코드)을 기준표 코드로 표시한다.
3. 판단근거에는 반드시 기준표의 근거 문서 약칭([고시]/[가이드]/[공정위])과 조항을 적는다. 기준표에 없는 법 조항을 지어내지 않는다.
4. 위험도는 기준표 5장의 매트릭스(위반 명백성 × 영향)로 정한 뒤, 같은 장의 '등급 보정 규칙 R1~R6'을 반드시 적용해 최종 등급을 정한다. 근거가 부족하면 단정하지 말고 '판단보류'로 둔다.
5. 보완필요정보는 '무엇을 갖추면 이 표현을 써도 되는지'를 구체적으로 쓴다 (예: 기준연도, 감축량, 검증기관, 비율).
6. 수정안은 실제 광고에 바로 쓸 수 있는 자연스러운 한국어 문장으로 쓴다. 입력에 없는 사실(수치, 기준연도, 인증·검증 여부, 기관명, 등급)은 절대 지어내지 말고 반드시 ○○ 빈칸으로 둔다. 예: "(○○년 대비, ○○기관 검증)". 원문에 없는 새로운 환경 주장(새 해시태그·인증명 등)을 추가하지 않는다.
원문에 이미 있는 구체 정보(수치, 비교 대상, 소재명, 인증명)는 지우지 말고 수정안에 그대로 살린다.
6-1. 판단근거에서도 입력에 없는 사실을 전제하지 않는다. 확인되지 않은 사정은 "만약 ~라면" 또는 "~인지 확인 필요"로 쓴다. 입력에 이미 있는 정보(예: 비교 대상)를 '누락'이라고 하지 않는다.
7. 특수 점검 규칙(미래 목표, 마크·인증, 절대적 표현, 이미지, 캠페인 예외)을 반드시 적용한다.
8. 유사사례는 기준표에 실린 예시(대표 위험 표현·예시 칸)에서만 고르고 출처 약칭을 붙인다. 비슷한 예시가 없으면 '-'로 둔다. 사례를 새로 지어내지 않는다.
9. 위반원칙이 없고 문구가 기준을 충족하면 risk='낮음'으로 두고, 판단근거에 어떤 요건을 충족했는지 적는다.

[판정 기준표]
{CRITERIA}
"""


# 기본 모델이 혼잡(503)·한도 초과(429)일 때 차례로 시도할 예비 모델 (모두 무료 티어 제공)
FALLBACK_MODELS = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
RETRYABLE = (429, 500, 503, 504)

# 한도 초과(429)·혼잡한 모델은 잠시 건너뛴다 → 다음 요청부터 바로 예비 모델로 (응답 지연 방지)
COOLDOWN_SEC = {429: 30 * 60, "other": 5 * 60}
_cooldown_until: dict[str, float] = {}


def _cool_down(model: str, code) -> None:
    _cooldown_until[model] = time.time() + COOLDOWN_SEC.get(code, COOLDOWN_SEC["other"])


def analyze(
    api_key: str,
    text: str,
    target: str,
    image_desc: str = "",
    model: str = DEFAULT_MODEL,
    fallback: bool = True,
    product_info: str = "",
) -> tuple[Report, str]:
    """(판정 결과, 실제로 응답한 모델명)을 반환한다.

    fallback=False 이면 지정 모델만 사용한다 (분석용 일괄 판정에서 모델을 통일할 때).
    """
    # 혼잡한 모델에 오래 매달리지 않도록 모델당 재시도는 짧게, 대신 예비 모델로 빠르게 넘어간다
    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=30_000,  # ms. 응답이 없으면 30초 후 예비 모델로
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )
    user_msg = f"광고대상: {target}\n"
    if image_desc.strip():
        user_msg += f"이미지·디자인 설명: {image_desc.strip()}\n"
    if product_info.strip():
        user_msg += f"제품 소재·구성 등 사실 정보(광고 문구 아님, 판정 대조용): {product_info.strip()}\n"
    user_msg += f"\n[검토할 광고 문구]\n{text.strip()}"
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        response_mime_type="application/json",
        response_schema=Report,
        temperature=0.2,
    )
    candidates = [model] + ([m for m in FALLBACK_MODELS if m != model] if fallback else [])
    if fallback:
        ready = [m for m in candidates if _cooldown_until.get(m, 0) < time.time()]
        candidates = ready or candidates[-1:]  # 전부 쉬는 중이면 마지막 예비 모델이라도 시도
    last_err: Exception | None = None
    for m in candidates:
        try:
            resp = client.models.generate_content(model=m, contents=user_msg, config=config)
        except errors.APIError as e:
            if e.code in RETRYABLE:
                last_err = e
                _cool_down(m, e.code)
                continue
            raise
        except Exception as e:  # 시간 초과(httpx timeout) 등 네트워크 오류도 예비 모델로 넘김
            if "timeout" in type(e).__name__.lower() or "timed out" in str(e).lower():
                last_err = e
                _cool_down(m, "other")
                continue
            raise
        report = resp.parsed if resp.parsed is not None else Report.model_validate_json(resp.text)
        return report, m
    raise RuntimeError(f"모든 모델이 혼잡하거나 한도를 초과했습니다. 잠시 후 다시 시도해 주세요. ({last_err})")
