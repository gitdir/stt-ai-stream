import json
import re
from datetime import datetime
import sys
import time
from pathlib import Path

from app.llm.qwen_service import QwenService
from config.settings import get_client_dirs



def parse_call_filename(filename: str) -> dict:
    """파일명에서 확인 가능한 통화 메타데이터만 안전하게 추출한다."""
    stem = Path(filename or "").stem
    info = {"qc_date": "", "call_time": "", "customer_name": "",
            "customer_code": "", "agent_name": "", "agent_code": ""}
    date_match = re.search(r"(?<!\d)(20\d{6})[_ -]?(\d{6})(?!\d)", stem)
    if date_match:
        try:
            parsed = datetime.strptime("".join(date_match.groups()), "%Y%m%d%H%M%S")
            info["qc_date"] = parsed.strftime("%Y-%m-%d")
            info["call_time"] = parsed.strftime("%H:%M:%S")
        except ValueError:
            pass
    else:
        date_match = re.search(r"(?<!\d)(20\d{6})(?!\d)", stem)
        if date_match:
            try:
                info["qc_date"] = datetime.strptime(date_match.group(1), "%Y%m%d").strftime("%Y-%m-%d")
            except ValueError:
                pass

    # CU 코드가 있는 괄호를 기준으로 바로 앞 이름을 읽는다.
    customer = re.search(r"([^_\s()]+)\s*\(\s*(CU[A-Za-z0-9]+)\s*\)", stem, re.I)
    if customer:
        info["customer_name"] = customer.group(1).strip()
        info["customer_code"] = customer.group(2).upper()
        # 상담원은 고객 정보 뒤에 명확한 '이름(숫자코드)'가 있을 때만 인정한다.
        suffix = stem[customer.end():]
        agent = re.search(r"(?:^|[_\s-])([^_\s()]+)\((\d{4,})\)", suffix)
        if agent:
            info["agent_name"], info["agent_code"] = agent.groups()
    return info

def build_qa_summary(analysis: dict, evaluation: dict) -> dict:
    """상담 요약과 실제 감점 내역만 반환한다."""
    summary = str((analysis or {}).get("summary") or "").strip()
    result = {"consultation_summary": summary}
    if not isinstance(evaluation, dict) or evaluation.get("error"):
        return result

    deductions = []
    for item in evaluation.get("evaluations", []):
        if not isinstance(item, dict):
            continue
        try:
            points = max(0, int(item.get("max_score") or 0) - int(item.get("score") or 0))
        except (ValueError, TypeError):
            continue
        if not points:
            continue
        name = str(item.get("item_name") or item.get("item_code") or "평가항목")
        details = item.get("deductions") or []
        reasons = [str(d.get("reason") or "").strip() for d in details
                   if isinstance(d, dict) and str(d.get("reason") or "").strip()]
        reason = "; ".join(reasons)
        deductions.append(f"{name} -{points}점" + (f": {reason}" if reason else ""))

    if deductions:
        result["deduction_summary"] = "; ".join(deductions)
    return result


def update_status(
    status_dir: Path,
    client_key: str,
    customer_key: str,
    filename: str,
    status: str,
    message: str,
):
    status_path = (
        status_dir
        / f"{customer_key}.json"
    )

    data = {}
    if status_path.is_file():
        try:
            with open(status_path, "r", encoding="utf-8") as file:
                existing = json.load(file)
            if isinstance(existing, dict):
                data.update(existing)
        except (OSError, ValueError):
            pass

    data.update({
        "client_key": client_key,
        "customer_key": customer_key,
        "filename": filename,
        "status": status,
        "message": message,
    })

    with open(
        status_path,
        "w",
        encoding="utf-8",
    ) as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            indent=2,
        )



def get_status(status_dir: Path, customer_key: str) -> str:
    """작업의 현재 상태를 읽어 중복 평가를 방지한다."""
    status_path = status_dir / f"{customer_key}.json"
    try:
        with open(status_path, "r", encoding="utf-8") as file:
            return str(json.load(file).get("status", ""))
    except (OSError, ValueError, TypeError):
        return ""


def main():
    # ------------------------------------------------
    # client_key 확인
    # ------------------------------------------------
    if len(sys.argv) < 2:
        print(
            "[QWEN] client_key가 없습니다."
        )
        print(
            "[QWEN] 사용법: "
            "python -m "
            "app.workers.batch_qwen_worker "
            "<client_key>"
        )
        sys.exit(1)

    client_key = sys.argv[1].strip()

    if not client_key:
        print(
            "[QWEN] client_key가 올바르지 않습니다."
        )
        sys.exit(1)

    # ------------------------------------------------
    # client_key별 디렉터리
    # ------------------------------------------------
    try:
        dirs = get_client_dirs(
            client_key
        )
    except ValueError as error:
        print(
            f"[QWEN] client_key 오류: {error}"
        )
        sys.exit(1)

    work_dir = dirs["work"]
    completed_dir = dirs["completed"]
    status_dir = dirs["status"]

    # ------------------------------------------------
    # 해당 client_key의 work 파일만 조회
    # ------------------------------------------------
    # 화자분리가 완료된 작업만 평가한다.
    # 완료한 분석용 복사본은 결과 저장 후 정리하고 실패한 파일은 보관한다.
    work_files = sorted(
        path for path in work_dir.glob("*.json")
        if get_status(status_dir, path.stem) == "DIARIZATION_DONE"
    )

    if not work_files:
        print(
            "[QWEN] 처리할 파일이 없습니다. "
            f"(client_key={client_key})"
        )
        return

    print(
        f"[QWEN] client_key: {client_key}"
    )

    print(
        f"[QWEN] 처리 대상: "
        f"{len(work_files)}개"
    )

    qwen = QwenService()

    for work_index, work_path in enumerate(
        work_files,
        start=1,
    ):
        customer_key = work_path.stem
        source_file = work_path.name

        try:
            # ------------------------------------------
            # STT + 화자분리 중간 데이터 읽기
            # ------------------------------------------
            with open(
                work_path,
                "r",
                encoding="utf-8",
            ) as file:
                work_data = json.load(file)

            # 다른 client의 데이터가 잘못 들어온 경우
            # 분석하지 않는다.
            work_client_key = str(
                work_data.get(
                    "client_key",
                    client_key,
                )
            )

            if work_client_key != client_key:
                print(
                    "[QWEN] 건너뜀: "
                    f"{work_path.name} "
                    "(client_key 불일치)"
                )
                continue

            if str(work_data.get("customer_key", customer_key)) != customer_key:
                raise ValueError("작업 파일의 customer_key가 파일명과 일치하지 않습니다.")

            source_file = str(
                work_data.get(
                    "source_file",
                    source_file,
                )
            )

            result_path = completed_dir / f"{customer_key}.json"
            if result_path.exists():
                print(f"[QWEN] 기존 결과가 있어 건너뜀: {result_path.name}")
                continue

            call_metadata = parse_call_filename(source_file)

            transcript = str(
                work_data.get(
                    "transcript",
                    "",
                )
            )

            dialogue = work_data.get(
                "dialogue",
                [],
            )

            # 화자분리 worker가 정상적으로
            # 처리되었는지 확인한다.
            if not dialogue:
                raise RuntimeError(
                    "화자 분리 대화 데이터가 없습니다."
                )

            print()

            print(
                f"[QWEN] 시작 "
                f"({work_index}/{len(work_files)}): "
                f"{source_file}"
            )

            update_status(
                status_dir,
                client_key,
                customer_key,
                source_file,
                "LLM_PROCESSING",
                "AI가 상담 내용을 분석하고 있습니다.",
            )

            start_time = time.time()

            # ==========================================
            # 1. SPEAKER_00 / SPEAKER_01 역할 판별
            # ==========================================
            print(
                "[QWEN] 화자 역할 판별 중..."
            )

            speaker_mapping = (
                qwen.detect_speakers(
                    dialogue,
                    agent_name=call_metadata["agent_name"],
                )
            )

            print(
                "[QWEN] 화자 역할:",
                speaker_mapping,
            )

            # ==========================================
            # 2. 화자 대화 2차 보정
            #
            # Pyannote 결과를 기본으로 사용하되,
            # 짧은 맞장구 등 문맥상 명백한 화자 배정 오류만
            # Qwen이 보정한다.
            # 원문 텍스트와 대화 순서는 변경하지 않는다.
            # ==========================================
            print(
                "[QWEN] 화자 대화 보정 중..."
            )

            mapped_dialogue = (
                qwen.refine_dialogue(
                    dialogue,
                    speaker_mapping,
                )
            )

            # ==========================================
            # 3. 상담 내용 분석
            # ==========================================
            print(
                "[QWEN] 상담 내용 분석 중..."
            )

            analysis_error = None
            analysis = None

            # qwen.analyze() 자체의 재시도와 별개로
            # 한 파일의 최종 분석이 실패했을 경우
            # 해당 파일만 다시 분석한다.
            max_analysis_attempts = 3

            for analysis_attempt in range(
                1,
                max_analysis_attempts + 1,
            ):
                try:
                    print(
                        "[QWEN] 상담 분석 시도 "
                        f"{analysis_attempt}/"
                        f"{max_analysis_attempts}"
                    )

                    analysis = qwen.analyze(
                        transcript=transcript,
                        dialogue=mapped_dialogue,
                    )

                    analysis_error = None

                    print(
                        "[QWEN] 상담 분석 성공"
                    )

                    break

                except Exception as error:
                    analysis_error = str(error)

                    print(
                        "[QWEN] 상담 분석 실패 "
                        f"({analysis_attempt}/"
                        f"{max_analysis_attempts}): "
                        f"{analysis_error}"
                    )

                    if (
                        analysis_attempt
                        < max_analysis_attempts
                    ):
                        print(
                            "[QWEN] 3초 후 "
                            "상담 분석을 다시 시도합니다."
                        )

                        time.sleep(3)

            # 모든 상담 분석 재시도가 실패한 경우
            # 상담 분석만 실패 처리하고
            # 화자분리 결과는 그대로 보존한다.
            if analysis is None:
                print(
                    "[QWEN] 상담 분석 최종 실패 "
                    "(화자 결과는 보존)"
                )

                analysis = {
                    "summary": "",
                    "category": "",
                    "sentiment": "",
                    "keywords": [],
                    "issues": [],
                    "follow_up_required": False,
                    "follow_up_reason": "",
                    "error": (
                        analysis_error
                        or "상담 분석 실패"
                    ),
                }

            # ==========================================
            # 4. 상담 품질 평가
            # ==========================================
            print(
                "[QWEN] 상담 품질 평가 중..."
            )

            evaluation_error = None
            evaluation = None
            max_evaluation_attempts = 3

            for evaluation_attempt in range(
                1,
                max_evaluation_attempts + 1,
            ):
                try:
                    print(
                        "[QWEN] 품질 평가 시도 "
                        f"{evaluation_attempt}/"
                        f"{max_evaluation_attempts}"
                    )

                    evaluation = (
                        qwen.evaluate_consultation(
                            transcript=transcript,
                            dialogue=mapped_dialogue,
                        )
                    )

                    evaluation_error = None

                    print(
                        "[QWEN] 상담 품질 평가 성공: "
                        f"{evaluation.get('base_score', 0)}/"
                        f"{evaluation.get('base_max_score', 0)} "
                        f"+ 가점 "
                        f"{evaluation.get('bonus', {}).get('score', 0)}"
                    )

                    break

                except Exception as error:
                    evaluation_error = str(error)

                    print(
                        "[QWEN] 상담 품질 평가 실패 "
                        f"({evaluation_attempt}/"
                        f"{max_evaluation_attempts}): "
                        f"{evaluation_error}"
                    )

                    if (
                        evaluation_attempt
                        < max_evaluation_attempts
                    ):
                        print(
                            "[QWEN] 3초 후 "
                            "품질 평가를 다시 시도합니다."
                        )
                        time.sleep(3)

            # 품질평가 실패가 기존 상담 분석 결과까지
            # 실패시키지 않도록 빈 평가 결과를 저장한다.
            if evaluation is None:
                print(
                    "[QWEN] 상담 품질 평가 최종 실패 "
                    "(기존 상담 분석 결과는 보존)"
                )

                evaluation = {
                    "base_max_score": 0,
                    "base_score": 0,
                    "bonus": {
                        "item_code":
                            "excellent_customer_care",
                        "item_name":
                            "칭찬/공감표현/불만케어",
                        "score": 0,
                        "max_score": 3,
                        "reason": "",
                        "evidence": "",
                    },
                    "total_score": 0,
                    "evaluations": [],
                    "error": (
                        evaluation_error
                        or "상담 품질 평가 실패"
                    ),
                }

            # 분석 일부가 실패했다면 실패 상태로 남겨 재처리할 수 있게 한다.
            # 빈 분석/평가 결과를 정상 완료로 저장하고 음성을 삭제하지 않는다.
            if analysis.get("error") or evaluation.get("error"):
                raise RuntimeError(
                    "Qwen 분석 또는 품질 평가 실패: "
                    + str(analysis.get("error") or evaluation.get("error"))
                )

            qa_summary = build_qa_summary(analysis, evaluation)
            # 기존 평가 결과/점수는 유지하고 별도 요약만 추가한다.
            evaluation["qa_summary"] = qa_summary

            llm_seconds = round(
                time.time() - start_time,
                2,
            )

            # ==========================================
            # 4. 최종 결과 생성
            # ==========================================
            result_data = {
                "client_key": client_key,

                "customer_key":
                    customer_key,

                "source_file":
                    source_file,

                "metadata": call_metadata,
                **call_metadata,
                "code": call_metadata["customer_code"],

                "transcript":
                    transcript,

                "segments":
                    work_data.get(
                        "segments",
                        [],
                    ),

                # pyannote의 원본 화자 구간
                "diarization":
                    work_data.get(
                        "diarization",
                        [],
                    ),

                # SPEAKER -> agent/customer 매핑
                "speaker_mapping":
                    speaker_mapping,

                # PySide6 채팅 UI에서 사용할 데이터
                "dialogue":
                    mapped_dialogue,

                # 상담 내용 분석 결과
                "analysis":
                    analysis,

                # 상담 품질 평가 결과
                "evaluation":
                    evaluation,
                "qa_summary": qa_summary,

                "processing_time": {
                    "stt_seconds":
                        work_data.get(
                            "stt_seconds",
                            0,
                        ),

                    "diarization_seconds":
                        work_data.get(
                            "diarization_seconds",
                            0,
                        ),

                    "llm_seconds":
                        llm_seconds,
                },
            }

            result_path = (
                completed_dir
                / f"{customer_key}.json"
            )

            with open(
                result_path,
                "x",
                encoding="utf-8",
            ) as file:
                json.dump(
                    result_data,
                    file,
                    ensure_ascii=False,
                    indent=2,
                )

            update_status(
                status_dir,
                client_key,
                customer_key,
                source_file,
                "COMPLETED",
                "분석이 완료되었습니다.",
            )

            # 최종 JSON 저장에 성공한 뒤에만 DGX 분석용 복사본을 정리한다.
            # 녹취 서버 원본 경로는 절대로 삭제 대상으로 사용하지 않는다.
            ready_dir = dirs["ready"].resolve()
            wav_dir = work_dir.resolve()
            audio_path_value = work_data.get("audio_path")
            wav_path_value = work_data.get("wav_path")
            cleanup_paths = []
            if audio_path_value:
                audio_path = Path(audio_path_value).resolve()
                if audio_path.parent == ready_dir and audio_path.stem == customer_key:
                    cleanup_paths.append(audio_path)
                else:
                    print(f"[QWEN] 안전하지 않은 MP3 경로, 삭제 생략: {audio_path}")
            if wav_path_value:
                wav_path = Path(wav_path_value).resolve()
                if wav_path.parent == wav_dir and wav_path.name == f"{customer_key}.wav":
                    cleanup_paths.append(wav_path)
                else:
                    print(f"[QWEN] 안전하지 않은 WAV 경로, 삭제 생략: {wav_path}")
            cleanup_paths.append(work_path)

            # 정리 오류가 발생해도 이미 저장한 분석 결과를 FAILED로 바꾸지 않는다.
            for cleanup_path in cleanup_paths:
                try:
                    cleanup_path.unlink(missing_ok=True)
                except OSError as cleanup_error:
                    print(f"[QWEN] 임시파일 정리 실패: {cleanup_path}: {cleanup_error}")

            print(
                f"[QWEN] 완료: "
                f"{source_file} "
                f"({llm_seconds}초)"
            )

            if analysis_error:
                print(
                    "[QWEN] 참고: "
                    "상담 내용 분석에는 오류가 있었지만 "
                    "화자 구분 결과는 정상 저장되었습니다."
                )

        except FileExistsError:
            print(f"[QWEN] 기존 결과 파일 보호: {customer_key}.json")

        except Exception as error:
            print(
                f"[QWEN] 실패: "
                f"{source_file}: {error}"
            )

            update_status(
                status_dir,
                client_key,
                customer_key,
                source_file,
                "FAILED",
                str(error),
            )

            # 실패 시에는 DGX 복사본과 중간 작업 파일을 보관한다.

        # 마지막 파일 뒤에는 기다릴 필요가 없다.
        if work_index < len(work_files):
            print(
                "[QWEN] 다음 파일 처리 전 "
                "3초 대기..."
            )

            time.sleep(3)


if __name__ == "__main__":
    main()
