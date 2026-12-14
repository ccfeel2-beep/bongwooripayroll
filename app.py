import streamlit as st
import pandas as pd
import gspread
from oauth2client.service_account import ServiceAccountCredentials
from datetime import datetime, time, date

# 1. 페이지 설정
st.set_page_config(page_title="시급제 급여 관리", layout="wide")
st.title("시급제 근무 기록 및 급여 계산기")

# 2. 구글 시트 연결 함수 (캐싱으로 속도 향상)
@st.cache_resource
def init_connection():
    scope = [
        "https://spreadsheets.google.com/feeds",
        "https://www.googleapis.com/auth/drive",
    ]
    # 로컬 테스트 시 json 파일 경로, 스트림릿 클라우드 배포 시 st.secrets 사용
    if "gcp_service_account" in st.secrets:
        creds_dict = dict(st.secrets["gcp_service_account"])
        creds = ServiceAccountCredentials.from_json_keyfile_dict(creds_dict, scope)
    else:
        creds = ServiceAccountCredentials.from_json_keyfile_name("service_account.json", scope)
    
    client = gspread.authorize(creds)
    return client

client = init_connection()

# 구글 시트 파일 열기 (시트 이름에 맞게 수정하세요)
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
    logs_data = ws_logs.get_all_records()
    df_workers = pd.DataFrame(workers_data) if workers_data else pd.DataFrame(columns=["이름", "시급"])
    df_logs = pd.DataFrame(logs_data) if logs_data else pd.DataFrame(columns=["날짜", "이름", "출근시간", "퇴근시간", "근무시간"])
    return df_workers, df_logs

df_workers, df_logs = load_data()

# 탭 구성
tab1, tab2, tab3 = st.tabs(["1. 근무 시간 입력", "2. 기간별 급여 계산", "3. 직원 및 시급 관리"])

# ---------------------------------------------------------
# 탭 1: 근무 시간 입력 및 저장
# ---------------------------------------------------------
with tab1:
    st.subheader("근무 내역 등록")
    if df_workers.empty:
        st.warning("먼저 [3. 직원 및 시급 관리] 탭에서 직원을 등록해 주세요.")
    else:
        with st.form("work_log_form", clear_on_submit=True):
            col1, col2, col3, col4 = st.columns(4)
            with col1:
                selected_worker = st.selectbox("직원 선택", df_workers["이름"].tolist())
            with col2:
                work_date = st.date_input("근무 날짜", value=date.today())
            with col3:
                start_time = st.time_input("출근 시간", value=time(9, 0), step=600) # 10분 단위
            with col4:
                end_time = st.time_input("퇴근 시간", value=time(18, 0), step=600)

            submitted = st.form_submit_button("구글 시트에 저장하기", type="primary")

            if submitted:
                # 근무 시간 계산 (시간 단위 소수점 둘째 자리까지)
                dt_start = datetime.combine(work_date, start_time)
                dt_end = datetime.combine(work_date, end_time)
                
                if dt_end <= dt_start:
                    st.error("퇴근 시간은 출근 시간보다 늦어야 합니다.")
                else:
                    worked_hours = round((dt_end - dt_start).total_seconds() / 3600, 2)
                    new_row = [
                        work_date.strftime("%Y-%m-%d"),
                        selected_worker,
                        start_time.strftime("%H:%M"),
                        end_time.strftime("%H:%M"),
                        worked_hours
                    ]
                    ws_logs.append_row(new_row)
                    st.success(f"{selected_worker} ({work_date}) - 총 {worked_hours}시간 근무 기록이 저장되었습니다.")
                    st.rerun()

    st.divider()
    st.subheader("최근 저장된 근무 기록 (최근 10건)")
    if not df_logs.empty:
        st.dataframe(df_logs.tail(10).iloc[::-1], use_container_width=True, hide_index=True)

# ---------------------------------------------------------
# 탭 2: 기간별 급여 계산
# ---------------------------------------------------------
with tab2:
    st.subheader("기간 선택 및 급여 정산")
    if df_logs.empty or df_workers.empty:
        st.info("계산할 근무 기록이나 직원 데이터가 없습니다.")
    else:
        col_d1, col_d2 = st.columns(2)
        with col_d1:
            start_date = st.date_input("조회 시작일", value=date.today().replace(day=1))
        with col_d2:
            end_date = st.date_input("조회 종료일", value=date.today())

        # 날짜 필터링
        df_logs["날짜_dt"] = pd.to_datetime(df_logs["날짜"]).dt.date
        mask = (df_logs["날짜_dt"] >= start_date) & (df_logs["날짜_dt"] <= end_date)
        filtered_logs = df_logs.loc[mask].copy()

        if filtered_logs.empty:
            st.warning("선택한 기간에 근무 기록이 없습니다.")
        else:
            # 숫자형 변환
            filtered_logs["근무시간"] = pd.to_numeric(filtered_logs["근무시간"])
            df_workers["시급"] = pd.to_numeric(df_workers["시급"])

            # 직원별 총 근무시간 집계
            summary = filtered_logs.groupby("이름", as_index=False)["근무시간"].sum()
            summary.rename(columns={"근무시간": "총_근무시간"}, inplace=True)

            # 시급 데이터와 병합 후 급여 계산
            result = pd.merge(summary, df_workers, on="이름", how="left")
            result["시급"] = result["시급"].fillna(0)
            result["총_급여(원)"] = (result["총_근무시간"] * result["시급"]).round(0).astype(int)

            # 보기 좋게 포맷팅하여 출력
            display_df = result.copy()
            display_df["시급"] = display_df["시급"].apply(lambda x: f"{int(x):,}원")
            display_df["총_급여(원)"] = display_df["총_급여(원)"].apply(lambda x: f"{x:,}원")

            st.dataframe(display_df, use_container_width=True, hide_index=True)

            total_payout = result["총_급여(원)"].sum()
            st.metric(label="선택 기간 전체 지급 합계", value=f"{total_payout:,}원")

            with st.expander("상세 근무 내역 보기"):
                st.dataframe(
                    filtered_logs[["날짜", "이름", "출근시간", "퇴근시간", "근무시간"]],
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
