"""그린워싱 리스크 체커 — 웹 화면. 판정 로직은 checker.py"""

import pandas as pd
import streamlit as st

from checker import DEFAULT_MODEL, LEGAL_NAMES, PRINCIPLE_NAMES, analyze

def is_blank(s: str) -> bool:
    """AI가 '없음'을 '-', '_', '－', '해당없음' 등 여러 모양으로 적는 경우를 모두 빈 값으로 본다"""
    s = s.strip()
    return s in ("", "없음", "해당없음") or all(c in "-_－—–" for c in s)


RISK_STYLE = {"높음": "🔴", "중간": "🟠", "낮음": "🟢", "해당없음": "⚪", "판단보류": "❔"}

# 심사위원·처음 쓰는 사람이 바로 눌러 볼 수 있는 예시 (가상의 문구)
EXAMPLES = {
    "① 제품 광고 (위험 예시)": {
        "text": "지구를 생각한 친환경 물티슈. 100% 생분해되는 원단, 프레온가스 무첨가. 업계 최초 에코 인증 획득!",
        "target": "제품",
        "image": "숲 배경, 녹색 글씨, 잎사귀 모양 자체 제작 마크",
        "info": "",
    },
    "② 소재 정보와 대조": {
        "text": "리사이클 오버사이즈 스웨트셔츠. 페트병을 재활용한 리사이클 폴리에스터 원사가 포함된 원단으로 제작했다. 100% 리사이클 소재로 우수한 품질을 갖추었다.",
        "target": "제품",
        "image": "",
        "info": "소재: 면 60%, 폴리에스터 40%",
    },
    "③ 기업 ESG 홍보": {
        "text": "○○그룹은 2040 탄소중립을 선언했습니다. 사업장 사용 전력을 재생에너지로 전환하고, 사내 카페에 종이 빨대를 도입해 플라스틱 저감에 앞장서고 있습니다.",
        "target": "기업",
        "image": "",
        "info": "",
    },
    "④ 모범 문구 (투명한 공개)": {
        "text": "2020년 대비 2023년 제품 1톤당 용수 사용량 18% 절감 (제3자 검증: ○○검증원, 상세 내용은 홈페이지 참고)",
        "target": "제품",
        "image": "",
        "info": "",
    },
}

st.set_page_config(page_title="그린워싱 리스크 체커", page_icon="🌿", layout="wide")

# ---------- 사이드바: 도구 설명 ----------
with st.sidebar:
    st.header("이 도구는")
    st.write(
        "마케팅 담당자가 환경 관련 광고 문구를 **게시 전에 스스로 점검**하는 1차 필터입니다. "
        "국내 규제 3종의 공통 **기본원칙 9개**로 문장마다 위험도를 판정하고, "
        "**무엇을 보완하면 써도 되는지** 알려 줍니다."
    )
    st.markdown(
        "**판정 근거**\n"
        "- 환경성 표시·광고 관리제도에 관한 고시 (기후에너지환경부)\n"
        "- 친환경 경영활동 표시·광고 가이드라인 (환경부·KEITI)\n"
        "- 환경 관련 표시·광고에 관한 심사지침 (공정위)"
    )
    with st.expander("9개 기본원칙"):
        for code, name in PRINCIPLE_NAMES.items():
            st.write(f"**{code}** {name}")
    st.markdown(
        "**검증**: 실제로 공정위·환경부의 제재·지도를 받은 광고 문구 12건을 "
        "모두 '중간 이상' 위험으로 탐지했습니다."
    )
    st.caption(
        "⚠️ 결과는 참고용이며 법률 자문을 대신하지 않습니다. 문구만으로는 실제 사실(소재·수치)을 알 수 없으므로, "
        "최종 판단은 실증자료 확인이 필요합니다. 수정안의 ○○는 반드시 실제 근거로 채우세요."
    )

st.title("🌿 그린워싱 리스크 체커")
st.caption("광고 문구를 넣으면 국내 환경성 표시·광고 규제 기준으로 문장별 위험도·근거·수정안을 알려 드립니다.")

try:
    api_key = st.secrets["GEMINI_API_KEY"]
except (KeyError, FileNotFoundError):
    api_key = ""
if not api_key:
    st.error("Gemini API 키가 설정되지 않았습니다. `.streamlit/secrets.toml` 파일에 GEMINI_API_KEY 를 넣어 주세요.")
    st.stop()
model = st.secrets.get("GEMINI_MODEL", DEFAULT_MODEL)

# ---------- 예시 불러오기 ----------
st.write("**예시로 바로 해 보기**")
ex_cols = st.columns(len(EXAMPLES))
for col, (label, ex) in zip(ex_cols, EXAMPLES.items()):
    if col.button(label, use_container_width=True):
        st.session_state.update(
            text=ex["text"], target=ex["target"], image=ex["image"], info=ex["info"]
        )

# ---------- 입력 ----------
with st.form("input"):
    text = st.text_area(
        "검토할 광고 문구 (원문 그대로)",
        key="text",
        height=150,
        placeholder="예) 지구를 생각한 친환경 텀블러! 재활용 소재로 만들었어요.",
    )
    c1, c2 = st.columns([1, 3])
    target = c1.radio("광고대상", ["기업", "제품"], key="target", horizontal=True,
                      help="기업 이미지·ESG 홍보인지, 특정 제품 광고인지")
    info = c2.text_input(
        "제품 소재·구성 등 사실 정보 (선택, 권장)",
        key="info",
        placeholder="예) 소재: 면 60%, 폴리에스터 40% / 재생 플라스틱 함량 30%",
        help="광고 문구와 실제 사실이 다른지 대조할 수 있어 판정이 정확해집니다.",
    )
    image_desc = st.text_input(
        "이미지·디자인 설명 (선택)",
        key="image",
        placeholder="예) 숲 배경, 녹색 글씨, 잎사귀 모양 자체 마크",
        help="문구가 없어도 자연 이미지·녹색·자체 마크로 친환경 인상을 주는지 점검합니다.",
    )
    submitted = st.form_submit_button("점검하기", type="primary")

# ---------- 결과 ----------
MAX_CHECKS_PER_SESSION = 30  # 공개 배포 시 무료 호출 한도를 한 사람이 다 쓰지 않도록

if submitted:
    if not text.strip():
        st.warning("광고 문구를 입력해 주세요.")
        st.stop()
    if len(text) > 2000:
        st.warning("한 번에 2,000자 이내로 입력해 주세요.")
        st.stop()
    st.session_state["checks"] = st.session_state.get("checks", 0) + 1
    if st.session_state["checks"] > MAX_CHECKS_PER_SESSION:
        st.warning("이번 접속에서 점검 가능 횟수를 모두 사용했습니다. 페이지를 새로 열어 주세요.")
        st.stop()
    with st.spinner("기준표에 따라 문장별로 판정 중... (보통 10~30초)"):
        try:
            report, model_used = analyze(api_key, text, target, image_desc, model=model, product_info=info)
        except Exception as e:  # API 오류를 사용자에게 그대로 보여 줌
            st.error(f"AI 호출 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요. ({e})")
            st.stop()

    st.subheader("총평")
    st.write(report.overall)
    if report.is_campaign:
        st.info("캠페인성 콘텐츠로 판단됨: 환경보전 의지를 고취하는 캠페인은 미래 목표 요건의 예외가 적용될 수 있습니다 ([공정위] Ⅴ.1 단서).")

    counts = pd.Series([f.risk for f in report.findings]).value_counts()
    cols = st.columns(5)
    for col, level in zip(cols, ["높음", "중간", "낮음", "판단보류", "해당없음"]):
        col.metric(f"{RISK_STYLE[level]} {level}", int(counts.get(level, 0)))

    st.subheader("문장별 판정")
    for f in report.findings:
        with st.expander(f"{RISK_STYLE[f.risk]} [{f.risk}] {f.sentence}", expanded=f.risk in ("높음", "중간")):
            principles = ", ".join(f"{p} {PRINCIPLE_NAMES.get(p, '')}" for p in f.principles) or "없음"
            # AI가 위반 없음을 '-' 대신 'l2', '_' 등으로 적는 경우가 있어 코드표에 있는 값만 표시
            code = f.legal_type.strip().upper()
            legal = f"{code} {LEGAL_NAMES[code]}" if code in LEGAL_NAMES and f.principles else "없음"
            sins = [s for s in f.terrachoice if not is_blank(s)]
            st.markdown(f"**위반원칙** {principles}  \n**예상위반유형** {legal} · **TerraChoice** {', '.join(sins) or '-'}")
            st.markdown(f"**판단근거** {f.rationale}")
            if not is_blank(f.similar_case):
                st.markdown(f"**유사사례** {f.similar_case}")
            if not is_blank(f.needed_info):
                st.markdown(f"**보완하면 쓸 수 있어요** {f.needed_info}")
            if f.risk not in ("해당없음",) and f.revision.strip() != f.sentence.strip():
                st.success(f"수정안: {f.revision}")

    st.caption(f"판정 모델: {model_used} · 수정안의 ○○는 실제 근거 자료로 채워야 합니다.")
    df = pd.DataFrame([f.model_dump() for f in report.findings])
    st.download_button(
        "결과 CSV 다운로드",
        df.to_csv(index=False).encode("utf-8-sig"),
        file_name="greenwashing_check.csv",
        mime="text/csv",
    )
