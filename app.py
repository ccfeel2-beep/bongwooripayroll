import streamlit as st
import pandas as pd
import gspread
from oauth2client.service_account import ServiceAccountCredentials
from datetime import datetime, time, date, timedelta
from decimal import Decimal, ROUND_HALF_UP

# 1. 페이지 설정
st.set_page_config(page_title="시급제 급여 관리", layout="wide")
st.title("시급제 근무 기록 및 급여 계산기")

# 사사오입(0.5 이상 반올림) 정수 변환 헬퍼 함수
def round_half_up(value):
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

# 2. 구글 시트 연결 함수
@st.cache_resource
def init_connection():
    scope = [
        "https://spreadsheets.google.com/feeds",
        "https://www.googleapis.com/auth/drive",
    ]
    if "gcp_service_account" in st.secrets:
        creds_dict = dict(st.secrets["gcp_service_account"])
        creds = ServiceAccountCredentials.from_json_keyfile_dict(creds_dict, scope)
    else:
        creds = ServiceAccountCredentials.from_json_keyfile_name("service_account.json", scope)
    
    client = gspread.authorize(creds)
    return client

client = init_connection()

SHEET_NAME = "시급제_급여관리"
try:
    doc = client.open(SHEET_NAME)
    ws_workers = doc.worksheet("직원명단")
    ws_logs = doc.worksheet("근무기록")
except Exception as e:
    st.error(f"구글 시트를 열 수 없습니다. 시트 이름과 공유 설정을 확인하세요: {e}")
    st.stop()

# 데이터 불러오기 함수
def load_data():
    workers_data = ws_workers.get_all_records()
    df_workers = pd.DataFrame(workers_data) if workers_data else pd.DataFrame(columns=["이름", "시급"])

    raw_logs = ws_logs.get_all_values()
    if len(raw_logs) > 1:
        rows = []
        for idx, r in enumerate(raw_logs[1:], start=2):
            padded = r + [""] * (6 - len(r))
            status = padded[5].strip() if padded[5].strip() else "미지급"
            rows.append({
                "시트행": idx,
                "날짜": padded[0],
                "이름": padded[1],
                "출근시간": padded[2],
                "퇴근시간": padded[3],
                "근무시간": padded[4],
                "지급여부": status
            })
        df_logs = pd.DataFrame(rows)
    else:
        df_logs = pd.DataFrame(columns=["시트행", "날짜", "이름", "출근시간", "퇴근시간", "근무시간", "지급여부"])

    return df_workers, df_logs

df_workers, df_logs = load_data()

# 시간 선택 헬퍼 함수 (0~24시, 0/10/20/30/40/50분 + 직접입력)
def time_selector(label_prefix, default_hour=9):
    hours = list(range(0, 25))
    minute_options = ["00", "10", "20", "30", "40", "50", "직접 입력"]
    
    c_h, c_m = st.columns(2)
    with c_h:
        h = st.selectbox(f"{label_prefix} (시)", hours, index=default_hour, key=f"{label_prefix}_h")
    with c_m:
        m_choice = st.selectbox(f"{label_prefix} (분)", minute_options, index=0, key=f"{label_prefix}_m_sel")
    
    if m_choice == "직접 입력":
        m = st.number_input(f"{label_prefix} 분 직접 입력 (0~59)", min_value=0, max_value=59, value=0, step=1, key=f"{label_prefix}_m_num")
    else:
        m = int(m_choice)

    if h == 24 and m > 0:
        st.caption("※ 24시는 24:00(자정)으로 자동 계산됩니다.")
        m = 0

    return h, m

def to_datetime(base_date, h, m):
    if h == 24:
        return datetime.combine(base_date + timedelta(days=1), time(0, 0))
    return datetime.combine(base_date, time(h, m))

# 탭 구성
tab1, tab2, tab3 = st.tabs(["1. 근무 시간 입력", "2. 기간별 급여 계산 및 지급", "3. 직원 및 시급 관리"])

# ---------------------------------------------------------
# 탭 1: 근무 시간 입력 및 저장
# ---------------------------------------------------------
with tab1:
    st.subheader("근무 내역 등록")
    if df_workers.empty:
        st.warning("먼저 [3. 직원 및 시급 관리] 탭에서 직원을 등록해 주세요.")
    else:
        col1, col2 = st.columns(2)
        with col1:
            selected_worker = st.selectbox("직원 선택", df_workers["이름"].tolist())
        with col2:
            work_date = st.date_input("근무 날짜", value=date.today())

        st.markdown("---")
        col_start, col_end = st.columns(2)
        with col_start:
            st.markdown("**출근 시간**")
            start_h, start_m = time_selector("출근", default_hour=9)
        with col_end:
            st.markdown("**퇴근 시간**")
            end_h, end_m = time_selector("퇴근", default_hour=18)

        st.write("")
        if st.button("구글 시트에 저장하기", type="primary"):
            dt_start = to_datetime(work_date, start_h, start_m)
            dt_end = to_datetime(work_date, end_h, end_m)

            if dt_end <= dt_start:
                st.error("퇴근 시간은 출근 시간보다 늦어야 합니다.")
            else:
                worked_hours = round((dt_end - dt_start).total_seconds() / 3600, 2)
                start_str = f"{start_h:02d}:{start_m:02d}"
                end_str = f"{end_h:02d}:{end_m:02d}"

                new_row = [
                    work_date.strftime("%Y-%m-%d"),
                    selected_worker,
                    start_str,
                    end_str,
                    worked_hours,
                    "미지급"
                ]
                ws_logs.append_row(new_row)
                st.success(f"{selected_worker} ({work_date}) {start_str}~{end_str} (총 {worked_hours}시간) 저장 완료!")
                st.rerun()

    st.divider()
    st.subheader("최근 저장된 근무 기록 (최근 10건)")
    if not df_logs.empty:
        show_cols = ["날짜", "이름", "출근시간", "퇴근시간", "근무시간", "지급여부"]
        st.dataframe(df_logs[show_cols].tail(10).iloc[::-1], use_container_width=True, hide_index=True)

# ---------------------------------------------------------
# 탭 2: 기간별 급여 계산 및 지급 처리
# ---------------------------------------------------------
with tab2:
    st.subheader("기간 선택 및 급여 정산")
    if df_logs.empty or df_workers.empty:
        st.info("계산할 근무 기록이나 직원 데이터가 없습니다.")
    else:
        col_d1, col_d2, col_w = st.columns(3)
        with col_d1:
            start_date = st.date_input("조회 시작일", value=date.today().replace(day=1))
        with col_d2:
            end_date = st.date_input("조회 종료일", value=date.today())
        with col_w:
            worker_filter_options = ["전체 직원"] + df_workers["이름"].tolist()
            selected_filter_worker = st.selectbox("정산 대상 선택", worker_filter_options)

        # 3.3% 세금 공제 체크박스
        deduct_tax = st.checkbox("3.3% 제외 (사업소득세 공제 후 반올림 계산)", value=False)

        # 날짜 필터링
        df_logs["날짜_dt"] = pd.to_datetime(df_logs["날짜"]).dt.date
        mask = (df_logs["날짜_dt"] >= start_date) & (df_logs["날짜_dt"] <= end_date)
        if selected_filter_worker != "전체 직원":
            mask = mask & (df_logs["이름"] == selected_filter_worker)

        period_logs = df_logs.loc[mask].copy()

        if period_logs.empty:
            st.warning("선택한 조건에 해당하는 근무 기록이 없습니다.")
        else:
            paid_logs = period_logs[period_logs["지급여부"] != "미지급"].copy()
            unpaid_logs = period_logs[period_logs["지급여부"] == "미지급"].copy()

            if not paid_logs.empty:
                paid_dates_str = ", ".join(sorted(paid_logs["날짜"].unique()))
                st.warning(
                    f"선택한 기간 중 **이미 지급 완료된 기록 {len(paid_logs)}건({paid_dates_str})은 합계에서 자동 제외**되었습니다."
                )

            if unpaid_logs.empty:
                st.info("선택한 기간의 모든 근무 내역은 이미 급여 지급이 완료되었습니다.")
            else:
                unpaid_logs["근무시간"] = pd.to_numeric(unpaid_logs["근무시간"])
                df_workers["시급"] = pd.to_numeric(df_workers["시급"])

                summary = unpaid_logs.groupby("이름", as_index=False)["근무시간"].sum()
                summary.rename(columns={"근무시간": "총_근무시간"}, inplace=True)

                result = pd.merge(summary, df_workers, on="이름", how="left")
                result["시급"] = result["시급"].fillna(0)
                result["세전_급여"] = (result["총_근무시간"] * result["시급"]).apply(round_half_up)

                if deduct_tax:
                    result["실지급액"] = (result["세전_급여"] * Decimal("0.967")).apply(round_half_up)
                    result["공제액(3.3%)"] = result["세전_급여"] - result["실지급액"]

                    display_df = result[["이름", "총_근무시간", "시급", "세전_급여", "공제액(3.3%)", "실지급액"]].copy()
                    display_df["시급"] = display_df["시급"].apply(lambda x: f"{int(x):,}원")
                    display_df["세전_급여"] = display_df["세전_급여"].apply(lambda x: f"{x:,}원")
                    display_df["공제액(3.3%)"] = display_df["공제액(3.3%)"].apply(lambda x: f"-{x:,}원")
                    display_df["실지급액(원)"] = display_df["실지급액"].apply(lambda x: f"{x:,}원")
                    display_df.drop(columns=["실지급액"], inplace=True)

                    st.dataframe(display_df, use_container_width=True, hide_index=True)

                    total_payout = int(result["실지급액"].sum())
                    st.metric(label="미지급분 총 실지급 합계 (3.3% 제외)", value=f"{total_payout:,}원")
                else:
                    display_df = result[["이름", "총_근무시간", "시급", "세전_급여"]].copy()
                    display_df["시급"] = display_df["시급"].apply(lambda x: f"{int(x):,}원")
                    display_df["지급할_급여(원)"] = display_df["세전_급여"].apply(lambda x: f"{x:,}원")
                    display_df.drop(columns=["세전_급여"], inplace=True)

                    st.dataframe(display_df, use_container_width=True, hide_index=True)

                    total_payout = int(result["세전_급여"].sum())
                    st.metric(label="미지급분 총 지급 합계", value=f"{total_payout:,}원")

                # 지급 완료 처리 버튼
                st.write("")
                if st.button("위 내역 급여 지급 완료 처리하기", type="primary"):
                    today_str = date.today().strftime("%Y-%m-%d")
                    if deduct_tax:
                        status_text = f"지급(사업소득세 공제) - {today_str}"
                    else:
                        status_text = f"지급(세전) - {today_str}"
                    
                    cells_to_update = []
                    for row_num in unpaid_logs["시트행"].tolist():
                        cells_to_update.append(gspread.Cell(row=int(row_num), col=6, value=status_text))
                    
                    ws_logs.update_cells(cells_to_update)
                    st.success(f"총 {len(cells_to_update)}건의 근무 기록이 '{status_text}' 상태로 구글 시트에 반영되었습니다!")
                    st.rerun()

            # 상세 내역(지급/미지급 전체 확인용)
            with st.expander("선택 기간 전체 상세 근무 내역 보기 (지급 여부 포함)"):
                st.dataframe(
                    period_logs[["날짜", "이름", "출근시간", "퇴근시간", "근무시간", "지급여부"]],
                    use_container_width=True,
                    hide_index=True
                )

# ---------------------------------------------------------
# 탭 3: 직원 추가 및 관리
# ---------------------------------------------------------
with tab3:
    st.subheader("신규 직원 추가")
    with st.form("add_worker_form", clear_on_submit=True):
        c1, c2 = st.columns(2)
        with c1:
            new_name = st.text_input("직원 이름")
        with c2:
            new_wage = st.number_input("시급 (원)", min_value=0, value=13000, step=100)
        
        add_btn = st.form_submit_button("직원 등록")
        if add_btn:
            if not new_name.strip():
                st.error("이름을 입력해 주세요.")
            elif not df_workers.empty and new_name.strip() in df_workers["이름"].values:
                st.error("이미 등록된 이름입니다.")
            else:
                ws_workers.append_row([new_name.strip(), int(new_wage)])
                st.success(f"{new_name} 직원이 등록되었습니다.")
                st.rerun()

    st.divider()
    st.subheader("등록된 직원 목록")
    if not df_workers.empty:
        st.dataframe(df_workers, use_container_width=True, hide_index=True)
