"""STT-Stream 클라이언트의 비동기 API 요청 Worker.

ASP는 녹취 목록 조회에만 사용한다.
AI 분석 요청은 선택된 record_file 목록을 클라이언트에서 DGX로 직접 전송한다.
"""

import os

import requests
from PySide6.QtCore import QThread, Signal


class AnalysisWorker(QThread):
    """선택한 녹취 ID를 DGX 분석 API에 전송하고 접수 응답을 받는다."""

    success = Signal(dict)
    error = Signal(str)
    failed = Signal(str)  # 기존 AnalysisRequestWorker 연동 코드에서도 사용 가능
    status_message = Signal(str)

    def __init__(self, record_files, parent=None):
        super().__init__(parent)
        # 화면에서 받은 선택 목록의 스냅샷을 보관한다.
        self.record_files = list(record_files)

    def run(self):
        try:
            record_files = list(dict.fromkeys(
                str(record_file or "").strip() for record_file in self.record_files
            ))
            if not record_files or any(not record_file for record_file in record_files):
                raise ValueError("전송할 녹취의 record_file 값이 올바르지 않습니다.")

            from app import config

            url = getattr(config, "DGX_ANALYSIS_API_URL", None) or os.getenv("DGX_ANALYSIS_API_URL")
            if not url:
                raise RuntimeError("app/config.py 또는 환경변수에 DGX_ANALYSIS_API_URL을 설정해 주세요.")

            self.status_message.emit(f"DGX 서버에 {len(record_files)}건의 분석을 요청하고 있습니다.")
            api_key = getattr(config, "DGX_API_KEY", None) or os.getenv("DGX_API_KEY")
            if not api_key:
                raise RuntimeError("app/config.py 또는 환경변수에 DGX_API_KEY를 설정해 주세요.")
            response = requests.post(
                url,
                json={"record_files": record_files},
                headers={"X-API-Key": api_key},
                timeout=(10, 30),
            )
            # 오류 응답의 JSON 메시지를 가능한 한 보존한다.
            if not response.ok:
                try:
                    data = response.json()
                    detail = data.get("detail") or data.get("message") if isinstance(data, dict) else None
                except ValueError:
                    detail = None
                raise RuntimeError(str(detail or f"DGX API 오류 (HTTP {response.status_code})"))

            result = response.json()
            if not isinstance(result, dict):
                raise ValueError("DGX API 응답이 JSON 객체가 아닙니다.")
            # 일부 파일 실패 시에도 정상 접수된 녹취의 결과 조회를 계속한다.
            files = result.get("files")
            accepted = [item for item in files if isinstance(item, dict) and item.get("success")] if isinstance(files, list) else []
            if result.get("success") is False and not accepted:
                raise RuntimeError(str(result.get("message") or "DGX 분석 요청이 거부되었습니다."))

            self.status_message.emit("DGX 서버에서 분석 요청을 접수했습니다.")
            self.success.emit(result)
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            self.error.emit(str(exc))
            self.failed.emit(str(exc))


class AnalysisResultWorker(QThread):
    """DGX 분석 상태를 주기적으로 조회하고 완료된 JSON을 GUI 스레드로 전달한다."""

    result_ready = Signal(str, dict)
    progress = Signal(str)
    failed = Signal(str)

    def __init__(self, record_files, parent=None):
        super().__init__(parent)
        self.record_files = list(dict.fromkeys(record_files))

    def run(self):
        import time
        from urllib.parse import urlsplit, quote
        from app import config

        api_url = getattr(config, "DGX_ANALYSIS_API_URL", "") or os.getenv("DGX_ANALYSIS_API_URL", "")
        api_key = getattr(config, "DGX_API_KEY", "") or os.getenv("DGX_API_KEY", "")
        if not api_url or not api_key:
            self.failed.emit("DGX API 주소 또는 인증키가 설정되지 않았습니다.")
            return

        parsed = urlsplit(api_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            self.failed.emit("DGX API 주소 형식이 올바르지 않습니다.")
            return

        base_url = f"{parsed.scheme}://{parsed.netloc}"
        headers = {"X-API-Key": api_key}
        pending = set(self.record_files)
        deadline = time.monotonic() + 600  # 분석 10분 경과 시 무한 대기를 종료한다.
        completed_count = 0

        try:
            with requests.Session() as session:
                while pending and time.monotonic() < deadline and not self.isInterruptionRequested():
                    for record_file in list(pending):
                        if self.isInterruptionRequested():
                            return
                        key = quote(record_file, safe="")
                        try:
                            response = session.get(
                                f"{base_url}/api/v1/analysis/status/{key}",
                                headers=headers, timeout=(5, 10),
                            )
                            if response.status_code == 404:
                                continue  # 작업 등록 직후에는 상태 파일이 없을 수 있다.
                            response.raise_for_status()
                            status_data = response.json()
                            if not isinstance(status_data, dict):
                                raise ValueError("분석 상태 응답이 JSON 객체가 아닙니다.")
                            status = str(status_data.get("status") or "").upper()
                            if status in {"FAILED", "ERROR"}:
                                pending.remove(record_file)
                                self.failed.emit(f"{record_file}: {status_data.get('message') or '분석 실패'}")
                                continue
                            if status != "COMPLETED":
                                continue
                            result_response = session.get(
                                f"{base_url}/api/v1/analysis/results/{key}",
                                headers=headers, timeout=(5, 20),
                            )
                            result_response.raise_for_status()
                            result = result_response.json()
                            if not isinstance(result, dict):
                                raise ValueError("분석 결과 JSON 형식이 올바르지 않습니다.")
                            pending.remove(record_file)
                            completed_count += 1
                            self.result_ready.emit(record_file, result)
                        except (requests.RequestException, ValueError) as error:
                            pending.remove(record_file)
                            self.failed.emit(f"{record_file}: 결과 조회 실패 - {error}")
                    if pending:
                        self.progress.emit(f"AI 분석 진행 중... {completed_count}/{len(self.record_files)}건 완료")
                        self.msleep(3000)
            if pending and not self.isInterruptionRequested():
                self.failed.emit(f"분석 결과 확인 제한시간(10분) 초과: {len(pending)}건")
        except Exception as error:
            self.failed.emit(f"분석 결과 조회 중 오류: {error}")


# 이전 화면 연동 예시에서 사용했던 이름과의 호환성을 위한 별칭.
AnalysisRequestWorker = AnalysisWorker


class AgentLoadWorker(QThread):
    """ASP API에서 상담사 목록을 비동기로 조회한다."""

    loaded = Signal(list)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)

    def run(self):
        from app.config import AGENTS_API_URL

        try:
            response = requests.get(AGENTS_API_URL, timeout=10)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or not data.get("success", False):
                raise RuntimeError(data.get("message", "상담사 목록 조회 실패") if isinstance(data, dict) else "잘못된 API 응답")
            items = data.get("items", [])
            if not isinstance(items, list):
                raise ValueError("잘못된 상담사 목록 형식입니다.")
            self.loaded.emit(items)
        except Exception as error:
            self.failed.emit(str(error))


class RecordingLoadWorker(QThread):
    """검색어를 포함한 조건으로 ASP 녹취 목록 API를 비동기 호출한다."""

    loaded = Signal(list)
    failed = Signal(str)

    def __init__(self, date_type, start_date, end_date, loginid, parent=None, keyword=""):
        super().__init__(parent)
        self.params = {
            "date_type": date_type,
            "start_date": start_date,
            "end_date": end_date,
            "loginid": loginid,
            "keyword": str(keyword or "").strip(),
        }

    def run(self):
        from app.config import RECORDINGS_API_URL

        try:
            response = requests.get(RECORDINGS_API_URL, params=self.params, timeout=30)
            # HTTP 오류에서도 ASP의 JSON 오류 메시지를 우선 표시한다.
            try:
                data = response.json()
            except ValueError:
                response.raise_for_status()
                raise ValueError("녹취 조회 API 응답이 JSON 형식이 아닙니다.")
            if not isinstance(data, dict) or not data.get("success", False):
                raise RuntimeError(data.get("message", "녹취 목록 조회 실패") if isinstance(data, dict) else "잘못된 API 응답")
            response.raise_for_status()
            items = data.get("items", [])
            if not isinstance(items, list):
                raise ValueError("녹취 목록 형식이 올바르지 않습니다.")
            self.loaded.emit(items)
        except Exception as error:
            self.failed.emit(str(error))


class RecordingCallsWorker(QThread):
    """MSSQL 통화 기록 ASP API를 별도 스레드에서 조회한다."""

    loaded = Signal(list)
    failed = Signal(str)

    def __init__(self, cid, start_date, end_date, parent=None):
        super().__init__(parent)
        self.params = {"cid": cid, "start_date": start_date, "end_date": end_date}

    def run(self):
        from app.config import ASP_BASE_URL

        try:
            response = requests.get(f"{ASP_BASE_URL}/recording_calls.asp", params=self.params, timeout=30)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or not data.get("success", False):
                raise RuntimeError(data.get("message", "통화 기록 조회 실패") if isinstance(data, dict) else "잘못된 API 응답")
            items = data.get("items", [])
            if not isinstance(items, list):
                raise ValueError("통화 기록 형식이 올바르지 않습니다.")
            self.loaded.emit(items)
        except Exception as error:
            self.failed.emit(str(error))
