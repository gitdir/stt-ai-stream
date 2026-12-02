# STT AI Stream

음성 녹음 파일을 수집하고 전사, 화자 분리, AI 분석까지 이어서 처리하는 STT 시스템입니다. FastAPI 서버와 Python 작업자, PySide6 데스크톱 클라이언트, 기존 시스템 연동용 ASP API로 구성되어 있습니다.

## 주요 기능

- 녹음 파일 업로드와 처리 상태 조회를 위한 API
- Faster Whisper 기반 음성 전사와 화자 분리
- Ollama의 Qwen 모델을 활용한 후속 분석
- 고객별 작업 디렉터리와 단계별 배치 처리
- Windows 데스크톱에서 녹음 및 분석 작업 관리

## 구성

| 경로 | 역할 |
| --- | --- |
| `stt-stream/stt-stream/` | FastAPI 서버, 전사·화자 분리·분석 작업자 |
| `stt-stream-client/stt-stream-client/` | PySide6 데스크톱 클라이언트 및 설치 프로그램 설정 |
| `API/dgx/api/` | 기존 시스템과 연결하는 ASP API |

## 시작하기

서버 실행 예시 (Python 환경과 모델, GPU 설정은 배포 환경에 맞게 준비):

```bash
cd stt-stream/stt-stream
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
export DGX_API_KEY="your-api-key"  # Windows PowerShell: $env:DGX_API_KEY="your-api-key"
uvicorn app.api.server:app --host 0.0.0.0 --port 8000
```

서버 상태는 `GET /health`로 확인할 수 있습니다. 특정 고객의 배치 분석은 같은 디렉터리에서 `python main.py <client_key>`로 실행합니다. 이 명령은 전사, 화자 분리, Qwen 분석 작업을 차례로 수행합니다. Qwen 분석에는 Ollama와 코드에서 지정한 모델(`qwen3.5:35b`)이 필요합니다.

클라이언트 실행 예시:

```bash
cd stt-stream-client/stt-stream-client
pip install PySide6 requests
python main.py
```

클라이언트의 서버 주소는 `app/config.py`에서 배포 환경에 맞게 설정하세요. 서버와 클라이언트는 같은 `DGX_API_KEY`를 사용해야 합니다.

## 보안 및 배포 참고

`.env`, 로그, 빌드 결과물과 실제 DB 연결 정보는 저장소에서 제외했습니다. `API/dgx/inc/db.asp`는 접속 정보가 들어 있어 포함하지 않았으므로 ASP API를 배포할 때 운영 환경에서 별도로 준비해야 합니다. 기존에 코드에 저장되어 있던 API 키와 DB 암호는 교체한 뒤 사용하세요.

이 저장소는 서버, 클라이언트, 연동 API의 소스 코드입니다. 실제 운영에는 모델 파일, GPU 드라이버, Ollama, 데이터베이스 연결 및 네트워크 설정이 추가로 필요합니다.
