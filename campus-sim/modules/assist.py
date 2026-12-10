# assist 모듈 — 5주차 AX 실습: AI 학기 요약(Assisted) · AI 제안 카드(Augmented) · 근거 보기 · AI 사용 기록(거버넌스)
# 지금은 교안의 'A · 예시 응답' 방식입니다. 실제 AI 대신 선택지 결과와 계산식으로 응답을 만들고,
# 나중에 실제 AI API로 바꿀 수 있게 응답을 만드는 함수(summary, suggest)를 화면 코드와 분리했습니다.
# 사람이 승인 · 수정하기 전에는 계획 표(ai_plan.csv)를 절대 바꾸지 않습니다.
import csv
from datetime import datetime
from pathlib import Path

from modules.scenario import PRIORITY_LEVELS
from modules.simulation import gpa_for, target_plan

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
AI_LOG_PATH = DATA_DIR / "ai_log.csv"
PLAN_PATH = DATA_DIR / "ai_plan.csv"
AI_LOG_FIELDS = ["시간", "기능", "입력 내용", "AI 결과", "나의 결정"]
PLAN_FIELDS = ["시간", "선택지", "바꿀 내용", "시간(주)", "근거"]
FEATURE_SUMMARY, FEATURE_SUGGEST, FEATURE_COUNSEL = "AI 학기 요약", "AI 제안", "AI 상담"
NOT_APPLICABLE = "해당 없음"
RULE_TEXT = "목표 학점보다 낮거나 자유 시간을 넘는 선택지를 우선순위(높음 → 보통 → 낮음) 순서로 찾아 제안"
TEXT_LIMIT = 300   # 사용 기록 한 칸에 남기는 최대 글자 수


def _name(row: dict) -> str:
    return row.get("label") or row["scenario_option"]


def _fmt(value: float) -> str:
    return f"{value:g}"


# ---------- ① AI 학기 요약 (Assisted: 사용자가 누를 때만 일합니다) ----------
def summary(table: dict, profile: dict) -> dict:
    """선택지 결과로 3줄 요약과 근거를 만듭니다."""
    rows = table["rows"]
    free = table["weekly_free_hours"]
    hours = [row["scenario_hours"] for row in rows]
    best = max(rows, key=lambda r: r["expected_gpa"])
    worst = min(rows, key=lambda r: r["expected_gpa"])
    short = [row for row in rows if row["short"]]
    span = f"{_fmt(min(hours))} ~ {_fmt(max(hours))}시간" if len(rows) > 1 else f"{_fmt(hours[0])}시간"
    line1 = f"주 자유 시간 {_fmt(free)}시간으로 선택지 {len(rows)}개를 비교했습니다. 선택지 투입 시간은 {span}입니다."
    if len(rows) > 1:
        line2 = (f"예상 학점이 가장 높은 선택지는 {_name(best)}({best['expected_gpa']:.2f}), "
                 f"가장 낮은 선택지는 {_name(worst)}({worst['expected_gpa']:.2f})입니다.")
    else:
        line2 = f"{_name(best)}의 예상 학점은 {best['expected_gpa']:.2f}입니다."
    if short:
        line3 = "시간이 모자라는 선택지: " + ", ".join(f"{_name(r)}({_fmt(-r['free_left'])}시간 부족)" for r in short) + "."
    else:
        line3 = "모든 선택지가 자유 시간 안에 들어갑니다."
    return {
        "lines": [line1, line2, line3],
        "basis": {
            "사용한 데이터": f"{profile['term']} 프로필(현재 학점 {profile['current_gpa']}, 수강 {profile['course_credits']}학점, 자유 시간 {_fmt(free)}시간)",
            "참고한 기록": f"선택지 {len(rows)}개의 계산 결과",
            "계산 방식": "남는 시간 = 자유 시간 − 투입 시간, 예상 학점 = 계산식 + 내 기록 보정 + AI 보정(±0.3)",
        },
    }


# ---------- ③ AI 제안 카드 (Augmented: 시스템이 먼저 찾고, 사람이 승인합니다) ----------
def _order(rows: list) -> list:
    rank = {level: i for i, level in enumerate(PRIORITY_LEVELS)}
    return sorted(range(len(rows)), key=lambda i: (rank.get(rows[i].get("priority", "보통"), 1), i))


def suggestion_key(option: str, kind: str, target: float) -> str:
    return f"{option} · {kind} · 목표 {target:.2f}"


def suggest(table: dict, profile: dict, target: float, decided=()) -> dict:
    """제안 하나를 만듭니다. 이미 결정한 제안(decided)은 건너뛰고, 없으면 None을 돌려줍니다.
    규칙: ① 자유 시간을 넘는 선택지 → 공부 외 활동 줄이기, ② 목표 학점 미달 → 공부 시간 늘리기."""
    rows = table["rows"]
    free = float(profile["weekly_free_hours"])
    for i in _order(rows):
        row = rows[i]
        name = _name(row)
        correction = row.get("personal_adjust", 0)
        plan = target_plan(profile, row, target, correction)
        other, study = plan["other"], plan["study"]
        if row["short"] and other > 0:
            cut = min(-row["free_left"], other)
            key = suggestion_key(name, "공부 외 활동 줄이기", target)
            if key not in decided:
                return {
                    "key": key, "index": i, "option": name, "kind": "공부 외 활동 줄이기", "hours": cut, "sign": -1,
                    "text": f"{name}: 투입 시간이 자유 시간보다 {_fmt(cut)}시간 많습니다. 공부 외 활동을 주 {_fmt(cut)}시간 줄일까요?",
                    "basis": {
                        "자유 시간": f"{_fmt(free)}시간", "투입 시간": f"{_fmt(row['scenario_hours'])}시간",
                        "부족한 시간": f"{_fmt(cut)}시간",
                        "줄인 뒤 예상 학점(계산식 + 내 기록)": f"{gpa_for(profile, other - cut, study, correction):.2f}",
                    },
                }
        if not plan["ok"]:
            if plan["min_study"] is not None:
                add = round(plan["min_study"] - study, 2)
                kind, sign, after = "공부 시간 늘리기", 1, gpa_for(profile, other, plan["min_study"], correction)
                text = (f"{name}: 예상 학점 {plan['now']:.2f}, 목표 {target:.2f}보다 {plan['gap']:.2f} 낮습니다. "
                        f"공부 시간을 주 {_fmt(add)}시간 늘려 {_fmt(plan['min_study'])}시간으로 할까요?")
            elif plan["max_other"] is not None and plan["max_other"] >= 0:
                add = round(other - plan["max_other"], 2)
                kind, sign, after = "공부 외 활동 줄이기", -1, gpa_for(profile, plan["max_other"], study, correction)
                text = (f"{name}: 예상 학점 {plan['now']:.2f}, 목표 {target:.2f}보다 {plan['gap']:.2f} 낮습니다. "
                        f"공부 외 활동을 주 {_fmt(add)}시간 줄일까요?")
            else:
                continue   # 시간을 바꿔도 목표에 닿지 않으면 제안하지 않습니다
            key = suggestion_key(name, kind, target)
            if add > 0 and key not in decided:
                return {
                    "key": key, "index": i, "option": name, "kind": kind, "hours": add, "sign": sign, "text": text,
                    "basis": {
                        "목표 학점": f"{target:.2f}", "지금 예상 학점(계산식 + 내 기록)": f"{plan['now']:.2f}",
                        "부족한 학점": f"{plan['gap']:.2f}", "바꾼 뒤 예상 학점": f"{after:.2f}",
                        "남는 자유 시간": f"{_fmt(row['free_left'])}시간",
                    },
                }
    return None


# ---------- ④ AI 사용 기록과 계획 표 (새로고침해도 남도록 data 폴더에 저장) ----------
def _read(path: Path, fields: list) -> list:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if reader.fieldnames != fields:
            return []
        return list(reader)


def _append(path: Path, fields: list, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8-sig" if new else "utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        if new:
            writer.writeheader()
        writer.writerow(row)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _cut(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= TEXT_LIMIT else text[: TEXT_LIMIT - 1] + "…"


def log_use(feature: str, given: str, result: str, decision: str = NOT_APPLICABLE, path: Path = AI_LOG_PATH) -> dict:
    row = {"시간": _now(), "기능": feature, "입력 내용": _cut(given), "AI 결과": _cut(result), "나의 결정": decision}
    _append(path, AI_LOG_FIELDS, row)
    return row


def ai_log(path: Path = AI_LOG_PATH) -> list:
    return _read(path, AI_LOG_FIELDS)


def plan_rows(path: Path = PLAN_PATH) -> list:
    return _read(path, PLAN_FIELDS)


def decided_keys(path: Path = AI_LOG_PATH) -> set:
    return {row["입력 내용"] for row in ai_log(path) if row["기능"] == FEATURE_SUGGEST}


def _basis_text(item: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in item["basis"].items())


def decide(item: dict, decision: str, hours=None, reason: str = "",
           log_path: Path = AI_LOG_PATH, plan_path: Path = PLAN_PATH) -> dict:
    """승인 · 수정 · 거절을 기록합니다. 승인 · 수정만 계획 표에 한 줄을 더합니다."""
    if decision == "승인":
        hours = item["hours"]
    elif decision == "수정":
        if hours is None or not 0 < float(hours) <= 168:
            raise ValueError("수정할 시간은 0보다 크고 168 이하로 입력해야 합니다.")
        hours = float(hours)
    elif decision == "거절":
        if not reason.strip():
            raise ValueError("거절 이유를 한 줄 적어 주세요.")
    else:
        raise ValueError("결정은 승인 · 수정 · 거절 중 하나입니다.")
    if decision in ("승인", "수정"):
        _append(plan_path, PLAN_FIELDS, {
            "시간": _now(), "선택지": item["option"],
            "바꿀 내용": f"{item['kind']} ({'+' if item['sign'] > 0 else '−'}{_fmt(hours)}시간)",
            "시간(주)": _fmt(hours), "근거": _cut(_basis_text(item)),
        })
        label = "승인" if decision == "승인" else f"수정({_fmt(hours)}시간)"
    else:
        label = f"거절: {reason.strip()}"
    return log_use(FEATURE_SUGGEST, item["key"], item["text"], label, path=log_path)
