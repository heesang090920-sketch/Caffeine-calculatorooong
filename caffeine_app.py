
from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo
import math, sqlite3, json
import pandas as pd
import streamlit as st

KST = ZoneInfo("Asia/Seoul")
MW = 194.19
BASE_HALF_LIFE_H = 5.0
Vd_L_PER_KG = 0.65
THRESHOLD_UM = 7.3

# 제품별 대표값. 특히 에너지음료는 1캔 80 mg으로 설정.
DRINKS = {
    "에너지음료 (250 mL/캔)": 80,
    "아메리카노 (240 mL/잔)": 150,
    "드립 커피 (240 mL/잔)": 95,
    "에스프레소 (1샷)": 63,
    "인스턴트 커피 (1잔)": 60,
    "홍차 (240 mL/잔)": 47,
    "콜라 (355 mL/캔)": 34,
    "녹차 (240 mL/잔)": 30,
    "디카페인 커피 (240 mL/잔)": 5,
    "직접 입력": 0,
}
DB_PATH = "caffeine_sleep_logs.sqlite"

st.set_page_config(page_title="카페인·수면 분석", page_icon="🌙", layout="wide")
st.title("카페인·수면 기록 및 분석")
st.caption("3단계 입력 · 수면 기록 · 우측 중도절단을 고려한 교육용 분석 | 한국 표준시")

def init_state():
    defaults = {
        "step": 1, "age_group": "13~17세", "weight": 55.0,
        "caffeine_rows": pd.DataFrame([{
            "음료": "에너지음료 (250 mL/캔)", "수량": 1.0,
            "1회 카페인(mg)": 80, "섭취 시각": "15:00"
        }]),
        "wake_time": time(7, 0),
        "sleep_rows": pd.DataFrame([{
            "날짜": (date.today()-timedelta(days=i)).isoformat(),
            "취침": "23:00", "기상": "07:00", "알람/강제기상": True,
            "잠들기까지(분)": 20, "아침 피로(1~5)": 3
        } for i in range(7, 0, -1)]),
        "result": None
    }
    for k,v in defaults.items():
        if k not in st.session_state: st.session_state[k] = v
init_state()

def parse_clock(v):
    return datetime.strptime(str(v), "%H:%M").time()

def sleep_duration(row):
    try:
        d = date.fromisoformat(str(row["날짜"]))
        b = datetime.combine(d, parse_clock(row["취침"]))
        w = datetime.combine(d, parse_clock(row["기상"]))
        if w <= b: w += timedelta(days=1)
        h = (w-b).total_seconds()/3600
        return h if 0 < h <= 20 else None
    except Exception:
        return None

def km_curve(durations, events):
    # event=1: 자연 기상(사건 관측), event=0: 알람 등으로 강제 종료(우측 중도절단)
    data = sorted(zip(durations, events), key=lambda x: x[0])
    at_risk, surv, points = len(data), 1.0, [(0.0, 1.0)]
    for t in sorted(set(x[0] for x in data)):
        d = sum(1 for x,e in data if x == t and e == 1)
        c = sum(1 for x,e in data if x == t and e == 0)
        if at_risk > 0 and d:
            surv *= (1 - d/at_risk)
            points.append((t, surv))
        at_risk -= (d+c)
    return points

def save_log(payload):
    con = sqlite3.connect(DB_PATH)
    con.execute("""CREATE TABLE IF NOT EXISTS analysis_log
      (saved_at TEXT, age_group TEXT, weight REAL, caffeine_mg REAL,
       wake_time TEXT, forced_ratio REAL, mean_sleep REAL, sleep_debt REAL,
       half_life REAL, details TEXT)""")
    con.execute("INSERT INTO analysis_log VALUES (?,?,?,?,?,?,?,?,?,?)", payload)
    con.commit(); con.close()

st.progress(st.session_state.step/3)
st.markdown(f"### {['1단계 · 기본 정보','2단계 · 카페인 섭취 기록','3단계 · 수면 기록 및 결과'][st.session_state.step-1]}")

if st.session_state.step == 1:
    st.subheader("사용자 기본 정보")
    st.selectbox("연령대", ["13~17세","18~60세","61세 이상"], key="age_group")
    st.number_input("체중(kg)", 20.0, 200.0, step=0.5, key="weight")
    st.info("연령대별 수면 권고 범위를 결과에 반영합니다. 청소년은 8~10시간, 성인은 7~9시간을 참고합니다.")
    if st.button("다음 단계 →", type="primary", use_container_width=True):
        st.session_state.step=2; st.rerun()

elif st.session_state.step == 2:
    st.subheader("오늘 마신 카페인 음료를 모두 기록하세요")
    st.caption("음료를 선택하면 기본 카페인 함량이 자동 입력됩니다. 제품 라벨과 다르면 함량을 직접 수정할 수 있습니다.")

    # st.data_editor의 동적 행/위젯 캐시 문제를 피하기 위해
    # 각 음료를 독립된 Streamlit 입력 위젯으로 관리합니다.
    if "caffeine_row_ids" not in st.session_state:
        st.session_state.caffeine_row_ids = []
        st.session_state.caffeine_next_id = 0
        initial = st.session_state.caffeine_rows
        for _, old in initial.iterrows():
            rid = st.session_state.caffeine_next_id
            st.session_state.caffeine_next_id += 1
            st.session_state.caffeine_row_ids.append(rid)
            st.session_state[f"drink_{rid}"] = old.get("음료", "에너지음료 (250 mL/캔)")
            st.session_state[f"qty_{rid}"] = float(old.get("수량", 1) or 1)
            old_amount = old.get("1회 카페인(mg)", None)
            default_amount = DRINKS.get(st.session_state[f"drink_{rid}"], 0)
            st.session_state[f"amount_{rid}"] = float(default_amount if pd.isna(old_amount) else old_amount)
            old_time = old.get("섭취 시각", "15:00")
            st.session_state[f"time_{rid}"] = "15:00" if pd.isna(old_time) else str(old_time)

    def sync_caffeine_amount(rid):
        selected = st.session_state.get(f"drink_{rid}", "직접 입력")
        st.session_state[f"amount_{rid}"] = float(DRINKS.get(selected, 0))

    for row_number, rid in enumerate(st.session_state.caffeine_row_ids, start=1):
        if f"drink_{rid}" not in st.session_state:
            st.session_state[f"drink_{rid}"] = "에너지음료 (250 mL/캔)"
        if f"qty_{rid}" not in st.session_state:
            st.session_state[f"qty_{rid}"] = 1.0
        if f"amount_{rid}" not in st.session_state:
            st.session_state[f"amount_{rid}"] = float(DRINKS.get(st.session_state[f"drink_{rid}"], 0))
        if f"time_{rid}" not in st.session_state:
            st.session_state[f"time_{rid}"] = "15:00"

        st.markdown(f"**음료 {row_number}**")
        col1, col2 = st.columns([2, 1])
        with col1:
            st.selectbox(
                "음료 종류", options=list(DRINKS.keys()),
                key=f"drink_{rid}", on_change=sync_caffeine_amount, args=(rid,)
            )
        with col2:
            st.number_input(
                "잔/캔 수", min_value=0.0, max_value=30.0, step=1.0,
                key=f"qty_{rid}"
            )
        col3, col4 = st.columns([1, 1])
        with col3:
            st.number_input(
                "1회 카페인(mg)", min_value=0.0, max_value=1000.0, step=1.0,
                key=f"amount_{rid}",
                help="음료 종류를 바꾸면 기본값으로 자동 변경됩니다. 실제 제품 라벨에 맞게 수정할 수 있습니다."
            )
        with col4:
            st.text_input("섭취 시각(HH:MM)", key=f"time_{rid}")
        st.divider()

    add_col, remove_col = st.columns(2)
    if add_col.button("＋ 음료 추가", use_container_width=True):
        rid = st.session_state.caffeine_next_id
        st.session_state.caffeine_next_id += 1
        st.session_state.caffeine_row_ids.append(rid)
        st.session_state[f"drink_{rid}"] = "에너지음료 (250 mL/캔)"
        st.session_state[f"qty_{rid}"] = 1.0
        st.session_state[f"amount_{rid}"] = float(DRINKS["에너지음료 (250 mL/캔)"])
        st.session_state[f"time_{rid}"] = "15:00"
        st.rerun()
    if remove_col.button("마지막 음료 삭제", use_container_width=True, disabled=len(st.session_state.caffeine_row_ids) <= 1):
        rid = st.session_state.caffeine_row_ids.pop()
        for key in (f"drink_{rid}", f"qty_{rid}", f"amount_{rid}", f"time_{rid}"):
            st.session_state.pop(key, None)
        st.rerun()

    normalized_rows = []
    for rid in st.session_state.caffeine_row_ids:
        normalized_rows.append({
            "음료": st.session_state[f"drink_{rid}"],
            "수량": st.session_state[f"qty_{rid}"],
            "1회 카페인(mg)": st.session_state[f"amount_{rid}"],
            "섭취 시각": st.session_state[f"time_{rid}"],
        })
    df = pd.DataFrame(normalized_rows)
    st.session_state.caffeine_rows = df.copy()

    total = sum(
        float(row["수량"]) * float(row["1회 카페인(mg)"])
        for row in normalized_rows
    )
    st.metric("현재 입력된 총 카페인", f"{total:.0f} mg")
    st.caption("계산 예시: 에너지음료 5캔 × 80 mg + 콜라 5캔 × 34 mg = 570 mg")
    st.caption("제품마다 함량이 다르므로 실제 제품 라벨을 확인하고 1회 카페인 함량을 수정하세요.")

    c1,c2=st.columns(2)
    if c1.button("← 이전 단계", use_container_width=True):
        st.session_state.step=1; st.rerun()
    if c2.button("다음 단계 →", type="primary", use_container_width=True):
        valid=True
        for _,r in df.iterrows():
            try:
                parse_clock(r["섭취 시각"])
                if float(r["수량"])<0 or float(r["1회 카페인(mg)"])<0: valid=False
            except Exception: valid=False
        if not valid:
            st.error("수량·카페인 함량은 0 이상의 숫자, 섭취 시각은 HH:MM 형식으로 입력해 주세요.")
        else:
            st.session_state.step=3
            st.rerun()

else:
    st.subheader("기상 시각과 최근 수면 기록")
    st.time_input("다음 기상 예정 시각", key="wake_time")
    st.markdown("#### 최근 7일 수면 기록")
    st.write("각 날짜의 취침·기상 시각을 기록하고, 알람이나 등교 시간 때문에 자연스럽게 깨기 전에 일어났다면 강제기상에 체크하세요.")
    sleepdf = st.data_editor(
        st.session_state.sleep_rows, num_rows="dynamic", use_container_width=True,
        column_config={
            "날짜": st.column_config.TextColumn("날짜(YYYY-MM-DD)"),
            "취침": st.column_config.TextColumn("취침(HH:MM)"),
            "기상": st.column_config.TextColumn("기상(HH:MM)"),
            "알람/강제기상": st.column_config.CheckboxColumn("알람/강제기상"),
            "잠들기까지(분)": st.column_config.NumberColumn("잠들기까지(분)", min_value=0, max_value=300, step=5),
            "아침 피로(1~5)": st.column_config.NumberColumn("아침 피로(1~5)", min_value=1, max_value=5, step=1)
        }, key="sleep_editor"
    )
    st.session_state.sleep_rows=sleepdf
    st.caption("강제기상 여부는 '자연스럽게 깨어나는 시점까지의 수면시간'이 관측되지 않았음을 표시합니다. 수면시간 자체가 우측 중도절단된 관측으로 취급됩니다.")
    c1,c2=st.columns(2)
    if c1.button("← 이전 단계", use_container_width=True):
        st.session_state.step=2; st.rerun()
    go=c2.button("분석 결과 확인", type="primary", use_container_width=True)
    if go:
        durations=[]; events=[]; valid_rows=[]
        for _,r in sleepdf.iterrows():
            h=sleep_duration(r)
            if h is not None:
                durations.append(h); events.append(0 if bool(r["알람/강제기상"]) else 1); valid_rows.append(r)
        if len(durations)<1:
            st.error("유효한 수면 기록이 최소 1개 필요합니다. 날짜와 HH:MM 시각을 확인해 주세요.")
        else:
            age=st.session_state.age_group
            if age=="13~17세": min_s,max_s,target=8,10,9
            elif age=="18~60세": min_s,max_s,target=7,9,8
            else: min_s,max_s,target=7,8,7.5
            weight=float(st.session_state.weight)
            wake_dt=datetime.combine(datetime.now(KST).date(),st.session_state.wake_time,tzinfo=KST)
            if wake_dt<=datetime.now(KST): wake_dt+=timedelta(days=1)
            bed_target=wake_dt-timedelta(hours=target)
            caffeine_df=st.session_state.caffeine_rows
            total_mg=0.0; intakes=[]
            for _, r in caffeine_df.iterrows():
                if pd.isna(r["수량"]) or pd.isna(r["섭취 시각"]):
                    continue
                drink = r.get("음료")
                amount = r.get("1회 카페인(mg)")
                if pd.isna(amount):
                    amount = DRINKS.get(drink, 0)
                mg = float(r["수량"]) * float(amount)
                total_mg += mg
                dt = datetime.combine(
                    datetime.now(KST).date(), parse_clock(r["섭취 시각"]), tzinfo=KST
                )
                if dt > datetime.now(KST):
                    dt -= timedelta(days=1)
                intakes.append((dt, mg))
            residual=0.0
            for dt,mg in intakes:
                elapsed=max(0,(bed_target-dt).total_seconds()/3600)
                residual += mg*(0.5**(elapsed/BASE_HALF_LIFE_H))
            concentration=(residual/(Vd_L_PER_KG*weight))*1000/MW
            daily_limit=weight*2.5
            forced_n=sum(1 for e in events if e==0)
            forced_ratio=forced_n/len(events)
            mean_sleep=sum(durations)/len(durations)
            debt=sum(max(0,target-h) for h in durations)
            avg_latency=sum(float(r["잠들기까지(분)"]) for r in valid_rows)/len(valid_rows)
            avg_fatigue=sum(float(r["아침 피로(1~5)"]) for r in valid_rows)/len(valid_rows)
            # 강제기상·수면부족이 누적되면 카페인 중단 권고에 여유시간을 더함.
            buffer_h=min(2.0, 0.5*(debt/7) + (0.5 if forced_ratio>=0.5 else 0))
            points=km_curve(durations,events)
            st.session_state.result={
                "min_s":min_s,"max_s":max_s,"target":target,"wake":wake_dt,
                "bed_target":bed_target,"total_mg":total_mg,"daily_limit":daily_limit,
                "residual":residual,"concentration":concentration,"forced_ratio":forced_ratio,
                "mean_sleep":mean_sleep,"debt":debt,"latency":avg_latency,"fatigue":avg_fatigue,
                "buffer":buffer_h,"durations":durations,"events":events,"km":points,
                "n":len(durations),"details":caffeine_df.to_dict(orient="records")
            }
            try:
                save_log((datetime.now(KST).isoformat(),age,weight,total_mg,wake_dt.isoformat(),
                          forced_ratio,mean_sleep,debt,BASE_HALF_LIFE_H,json.dumps(caffeine_df.to_dict(orient="records"),ensure_ascii=False)))
            except Exception: pass

if st.session_state.result:
    r=st.session_state.result
    st.divider()
    st.header("분석 결과")
    st.success(f"연령대 기준 권장 수면시간: 하루 {r['min_s']}~{r['max_s']}시간")
    a,b=st.columns(2)
    a.metric("추천 취침 시각",r["bed_target"].strftime("%m월 %d일 %H:%M"))
    b.metric("입력한 기상 시각",r["wake"].strftime("%m월 %d일 %H:%M"))
    st.write(f"권장 수면 범위에 맞추려면 약 **{r['target']}시간**의 수면을 확보하는 것을 목표로 합니다.")
    x,y=st.columns(2)
    x.metric("총 카페인 섭취량",f"{r['total_mg']:.0f} mg")
    y.metric("체중 기반 참고량(2.5 mg/kg)",f"{r['daily_limit']:.1f} mg")
    if r["total_mg"]>r["daily_limit"]: st.warning("입력한 양이 체중 기반 참고량을 초과했습니다.")
    else: st.info("입력한 양은 체중 기반 참고량 이내입니다. 이 비교만으로 안전성을 보장하지는 않습니다.")
    x,y=st.columns(2)
    x.metric("추천 취침 시점 카페인 잔량(추정)",f"{r['residual']:.1f} mg")
    y.metric("혈중 농도 단순 추정",f"{r['concentration']:.2f} μM")
    st.caption("잔량은 반감기 5시간, 분포용적 0.65 L/kg, 분자량 194.19 g/mol을 가정한 근사치입니다. 7.3 μM은 프로젝트에서 설정한 참고 임계값이며 보편적인 수면 안전 기준으로 확정된 값은 아닙니다.")
    st.subheader("수면 기록 기반 보정")
    a,b,c=st.columns(3)
    a.metric("평균 실제 수면시간",f"{r['mean_sleep']:.1f}시간")
    b.metric("최근 기록 수면 부족 누적(목표 대비)",f"{r['debt']:.1f}시간")
    c.metric("강제기상 비율",f"{r['forced_ratio']*100:.0f}%")
    st.write(f"평균 잠들기까지 걸린 시간: **{r['latency']:.0f}분** · 평균 아침 피로도: **{r['fatigue']:.1f}/5**")
    st.write(f"수면 부족과 강제기상 이력을 고려한 추가 여유시간(실험적 규칙): **{r['buffer']:.1f}시간**")
    st.info("강제기상 비율과 수면 부족 누적이 높으면 카페인 섭취 중단 시점을 기본 계산보다 더 앞당기도록 여유시간을 둡니다. 이는 검증된 임상 공식이 아닌 프로젝트용 규칙 기반 보정입니다.")
    st.subheader("우측 중도절단(Kaplan–Meier 개념)")
    st.write(f"분석에 사용한 수면 기록은 **{r['n']}일**입니다. 자연 기상은 사건(event), 알람·등교 등 강제기상은 자연 기상 시점이 관측되지 않은 우측 중도절단(censored)으로 표시했습니다.")
    km_df=pd.DataFrame(r["km"],columns=["수면 경과시간(시간)","자연 기상 생존확률"])
    st.line_chart(km_df.set_index("수면 경과시간(시간)"))
    st.caption("곡선은 입력된 소수의 개인 기록으로 계산한 설명용 Kaplan–Meier 형태입니다. 표본이 적고 날짜별 조건이 달라 추론·집단 비교용으로 해석하면 안 됩니다.")
    st.subheader("개인별 카페인 반감기")
    st.write(f"현재 계산은 초기 기본값 **{BASE_HALF_LIFE_H:.1f}시간**을 사용합니다. 수면 기록만으로 카페인 대사 반감기를 신뢰성 있게 역추정할 수는 없으므로, 이 버전은 임의로 개인 반감기를 바꾸지 않습니다.")
    st.info("개인 반감기 추정에는 섭취량·시각뿐 아니라 혈중 농도 측정 또는 충분히 통제된 반복 관측이 필요합니다. 잠드는 데 걸린 시간과 피로도는 카페인 외 요인의 영향을 크게 받으므로 민감도 지표로만 활용하는 것이 타당합니다.")
    st.subheader("기록 데이터")
    st.download_button("수면·카페인 입력 기록 다운로드(CSV)",
        data=pd.DataFrame([{"sleep_hours":h,"forced_wake_censored":not bool(e)} for h,e in zip(r["durations"],r["events"])]).to_csv(index=False).encode("utf-8-sig"),
        file_name="sleep_caffeine_summary.csv",mime="text/csv")
    if st.button("새 분석 시작",use_container_width=True):
        st.session_state.step=1; st.session_state.result=None; st.rerun()

st.divider()
st.caption("교육·프로젝트 시연용 도구입니다. 카페인·수면에 관한 의학적 진단이나 안전성 판정이 아닙니다. 실제 음료 라벨, 개인 건강 상태, 생활 패턴을 우선하세요.")
