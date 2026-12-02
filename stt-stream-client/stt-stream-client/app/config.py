
"""STT-Stream 클라이언트 API 주소 통합 설정."""

import os

ASP_BASE_URL = "http://125.142.39.173:4804/dgx/api"
DGX_BASE_URL = "http://192.168.22.228:8000"

AGENTS_API_URL = f"{ASP_BASE_URL}/agents.asp"
RECORDINGS_API_URL = f"{ASP_BASE_URL}/recordings.asp"
ANALYSIS_RESULT_API_URL = f"{ASP_BASE_URL}/analysis-result.asp"
DGX_HEALTH_URL = f"{DGX_BASE_URL}/health"
DGX_RECORDINGS_URL = f"{DGX_BASE_URL}/recordings"

# DGX 서버 .env와 동일한 인증키
DGX_API_KEY = os.getenv("DGX_API_KEY", "")

# DGX AI 분석 요청 API
DGX_ANALYSIS_API_URL = f"{DGX_BASE_URL}/api/v1/analysis/jobs"
