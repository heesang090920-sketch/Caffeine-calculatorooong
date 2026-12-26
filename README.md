# 카페인·수면 기록 및 분석 앱

## 실행
```bash
pip install -r requirements.txt
streamlit run caffeine_app.py
```

## 배포
GitHub 저장소의 기존 `caffeine_app.py`를 이 폴더의 파일로 교체한 뒤 Commit/Push 하세요.
Streamlit Community Cloud에서 앱을 재실행하면 반영됩니다.

## 이번 수정
`st.data_editor`의 동적 행 상태 문제를 제거하고, 음료별 독립 입력 위젯으로 변경했습니다.
음료 종류를 선택하거나 바꾸면 해당 음료의 기본 카페인 함량이 자동 입력되며,
수량 × 1회 카페인 함량을 합산합니다.
