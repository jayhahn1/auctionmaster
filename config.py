"""
config.py
=========
나라장터 입찰가 추천 엔진 – 전역 설정
모든 조정 가능한 값은 여기서 정의하거나 환경변수로 오버라이드합니다.

환경변수 우선순위:
    G2B_API_KEY          – 조달청 OpenAPI 서비스키 (디코딩된 원문)
    G2B_DB_PATH          – SQLite 파일 경로
    G2B_MODEL_PATH       – 학습된 모델 pickle 경로
    G2B_LOWER_RATE       – 낙찰하한율 (기본 0.89745)
    G2B_TICK_UNIT        – 최소 입찰 단위 원화 (기본 1)
    G2B_TARGET_INVALID_PROB – 허용 무효 투찰 확률 (기본 0.01)
    G2B_MC_SAMPLES       – Monte Carlo 샘플 수 (기본 10000)
"""

import os

# ─── API 인증 ─────────────────────────────────────────────────────────────────
# 공공데이터포털에서 발급받은 서비스키(디코딩 원문)
API_KEY: str = os.getenv(
    "G2B_API_KEY",
    "7f48ca47c425b7ddb808c5896537fe08e37fc3a685cc88f61143550b472ff0cc",
)

# ─── API 엔드포인트 ───────────────────────────────────────────────────────────
# 입찰공고정보서비스 (BidPublicInfoService)
BID_NOTICE_BASE_URL: str = os.getenv(
    "G2B_BID_NOTICE_URL",
    "http://apis.data.go.kr/1230000/ad/BidPublicInfoService",
)
# 낙찰정보서비스 (ScsbidInfoService)
BID_RESULT_BASE_URL: str = os.getenv(
    "G2B_BID_RESULT_URL",
    "http://apis.data.go.kr/1230000/as/ScsbidInfoService",
)

# ─── 오퍼레이션 명칭 ──────────────────────────────────────────────────────────
# 입찰공고정보서비스
OP_BID_CNSTWK       = "getBidPblancListInfoCnstwk"            # 입찰공고 공사조회
OP_BID_BASIS_CNSTWK = "getBidPblancListInfoCnstwkBsisAmount"  # 입찰공고 공사 기초금액조회

# 낙찰정보서비스
OP_AWARD_CNSTWK     = "getScsbidListSttusCnstwk"                      # 낙찰된 목록 현황 공사
OP_OPENG_CNSTWK     = "getOpengResultListInfoCnstwk"                  # 개찰결과 공사 목록
OP_PREPAR_CNSTWK    = "getOpengResultListInfoCnstwkPreparPcDetail"     # 공사 예비가격상세

# ─── 데이터베이스 ─────────────────────────────────────────────────────────────
DB_PATH: str = os.getenv("G2B_DB_PATH", "g2b_data.db")

# ─── 모델 ─────────────────────────────────────────────────────────────────────
MODEL_PATH: str     = os.getenv("G2B_MODEL_PATH", "g2b_model.pkl")

# 분위수 회귀 설정
QUANTILES: list[float] = [0.2, 0.5, 0.8]
N_ESTIMATORS: int      = 300
MAX_DEPTH: int         = 4
LEARNING_RATE: float   = 0.05
SUBSAMPLE: float       = 0.8
MIN_SAMPLES_LEAF: int  = 10

# 안전마진: 학습 잔차의 몇 번째 분위수를 이용할지
SAFETY_MARGIN_QUANTILE: float = 0.85

# ─── 입찰 전략 ────────────────────────────────────────────────────────────────
# 낙찰하한율 (지방자치단체 기준 0.89745; 공고별로 달라질 수 있음)
DEFAULT_LOWER_RATE: float      = float(os.getenv("G2B_LOWER_RATE", "0.89745"))

# 최소 입찰 단위 (원)
DEFAULT_TICK_UNIT: int         = int(os.getenv("G2B_TICK_UNIT", "1"))

# 목표 무효 투찰 확률 (하한미달 + 예가초과 합산)
TARGET_INVALID_PROB: float     = float(os.getenv("G2B_TARGET_INVALID_PROB", "0.01"))

# Monte Carlo 시뮬레이션 샘플 수
MONTE_CARLO_SAMPLES: int       = int(os.getenv("G2B_MC_SAMPLES", "10000"))

# ─── 데이터 필터 (지역·공종 집중 수집/학습) ─────────────────────────────────
# 빈 리스트 = 필터 없음(전체).  값 지정 시 해당 조건을 포함하는 레코드만 처리.
#
# 업종코드 4993 → 나라장터 mainCnsttyNm 텍스트 매핑 예시:
#   4992 조경식재공사업 / 4993 조경시설물설치공사업
#   (실제 공고에서 확인 후 work_type 값을 아래 목록에 그대로 기입하세요)
#
# 환경변수 오버라이드 없음 – CLI --filter-region / --filter-work-type 으로 지정.
DEFAULT_FILTER_REGIONS: list[str]    = []   # 예: ["경기"]
DEFAULT_FILTER_WORK_TYPES: list[str] = []   # 예: ["조경시설물설치공사업", "조경식재공사업"]

# ─── API 클라이언트 ───────────────────────────────────────────────────────────
PAGE_SIZE: int            = 100          # numOfRows per request
MAX_RETRIES: int          = 5            # 최대 재시도 횟수
RETRY_BACKOFF_BASE: float = 2.0          # 재시도 대기 기저 시간 (초)
REQUEST_TIMEOUT: int      = 30           # HTTP 타임아웃 (초)
# 30 tps 제한 대응 → 요청 사이 최소 간격
RATE_LIMIT_DELAY: float   = 0.35         # 초
