#!/bin/bash
# run_app.command
# macOS에서 더블클릭으로 Streamlit 앱을 실행합니다.

cd "$(dirname "$0")"
echo "========================================"
echo "  나라장터 입찰가 추천 엔진 시작 중..."
echo "========================================"
echo ""
echo "브라우저에서 http://localhost:8501 로 접속하세요."
echo "종료하려면 이 창에서 Ctrl+C 를 누르세요."
echo ""
python3 -m streamlit run app.py --server.port 8501 --server.runOnSave=true
