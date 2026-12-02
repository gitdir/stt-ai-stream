import re
import json
import time
import urllib.request

from config.evaluation_rules import BONUS_RULE, BONUS_RULES, EVALUATION_POLICY, EVALUATION_RULES
from datetime import datetime
from pathlib import Path
from config.settings import BASE_DIR


class QwenService:
    def __init__(self):
        self.url = "http://127.0.0.1:11434/api/chat"
        self.model = "qwen3.5:35b"

    # ============================================================
    # Ollama 기본 요청
    # ============================================================
    def _request_ollama(
        self,
        payload: dict,
    ) -> dict:
        # 실제 Ollama 전송 payload를 날짜별 파일로 기록한다.
        # 현재 QA 스키마/프롬프트가 서버에 정확히 전달되는지
        # 확인하기 위한 임시 진단 로그다.
        log_dir = BASE_DIR / "logs"
        log_dir.mkdir(
            parents=True,
            exist_ok=True,
        )
        request_log_path = log_dir / (
            "qwen_request_"
            + datetime.now().strftime("%Y-%m-%d")
            + ".log"
        )

        with request_log_path.open(
            "a",
            encoding="utf-8",
        ) as log_file:
            log_file.write(
                "\n========================================\n"
            )
            log_file.write(
                "[QWEN REQUEST] "
                + datetime.now().isoformat(
                    timespec="seconds"
                )
                + "\n"
            )
            log_file.write(
                json.dumps(
                    payload,
                    ensure_ascii=False,
                    indent=2,
                )
            )
            log_file.write(
                "\n========================================\n"
            )

        request_data = json.dumps(
            payload,
            ensure_ascii=False,
        ).encode("utf-8")

        request = urllib.request.Request(
            self.url,
            data=request_data,
            headers={
                "Content-Type": "application/json",
            },
            method="POST",
        )

        with urllib.request.urlopen(
            request,
            timeout=300,
        ) as response:
            raw_response = (
                response.read().decode("utf-8")
            )

        try:
            response_data = json.loads(
                raw_response
            )

        except json.JSONDecodeError as error:
            raise RuntimeError(
                "Ollama 응답 JSON 파싱 실패: "
                f"{error}"
            )

        return response_data

    # ============================================================
    # JSON 응답 요청
    #
    # 상담 내용 분석에서만 사용한다.
    # 화자 판별에서는 사용하지 않는다.
    # ============================================================
    def _request_json(
        self,
        system_prompt: str,
        user_prompt: str,
        output_schema: dict,
        validator=None,
    ) -> dict:
        """
        Ollama에 JSON Schema 형식으로 요청한다.

        Qwen이 JSON 대신 일반 설명문/Markdown을 반환하면
        잘못된 응답을 대화 이력에 넣고 JSON 형식으로 다시
        출력하도록 교정한다.
        """
        payload = {
            "model": self.model,
            "stream": False,
            "think": False,
            "format": output_schema,
            "options": {
                "temperature": 0,
            },
            "messages": [
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": user_prompt,
                },
            ],
        }

        last_error = None

        for attempt in range(1, 4):
            content = ""

            try:
                response_data = self._request_ollama(
                    payload
                )

                content = (
                    response_data
                    .get("message", {})
                    .get("content", "")
                    .strip()
                )

                if not content:
                    raise RuntimeError(
                        "Qwen 응답 내용이 비어 있습니다."
                    )

                # 드물게 ```json ... ``` 코드펜스를 붙이는 경우
                # JSON 본문만 추출해서 파싱한다.
                json_content = content.strip()

                if json_content.startswith("```"):
                    lines = json_content.splitlines()

                    if lines and lines[0].strip().startswith(
                        "```"
                    ):
                        lines = lines[1:]

                    if (
                        lines
                        and lines[-1].strip() == "```"
                    ):
                        lines = lines[:-1]

                    json_content = "\n".join(
                        lines
                    ).strip()

                try:
                    result = json.loads(
                        json_content
                    )

                except json.JSONDecodeError as error:
                    raise RuntimeError(
                        "Qwen content JSON "
                        "파싱 실패: "
                        f"{error} / "
                        f"content="
                        f"{content[:500]!r}"
                    )

                if not isinstance(
                    result,
                    dict,
                ):
                    raise RuntimeError(
                        "Qwen 분석 결과가 "
                        "JSON 객체가 아닙니다."
                    )

                # JSON 형식뿐 아니라 호출별 필수 내용도 검증한다.
                # 검증 실패 시 실제 Qwen 원본 응답과 파싱된 JSON을
                # 로그에 남겨 원인을 확인할 수 있게 한다.
                if validator is not None:
                    try:
                        validator(result)
                    except Exception as validation_error:
                        # subprocess stdout과 무관하게 반드시 파일로 남긴다.
                        log_dir = BASE_DIR / "logs"
                        log_dir.mkdir(
                            parents=True,
                            exist_ok=True,
                        )
                        log_path = log_dir / (
                            "qwen_debug_"
                            + datetime.now().strftime("%Y-%m-%d")
                            + ".log"
                        )

                        with log_path.open(
                            "a",
                            encoding="utf-8",
                        ) as log_file:
                            log_file.write(
                                "\n"
                                "========================================\n"
                            )
                            log_file.write(
                                "[QWEN DEBUG] "
                                + datetime.now().isoformat(
                                    timespec="seconds"
                                )
                                + "\n"
                            )
                            log_file.write(
                                "[검증 오류]\n"
                                + str(validation_error)
                                + "\n\n"
                            )
                            log_file.write(
                                "[Qwen 원본 content]\n"
                                + str(content)
                                + "\n\n"
                            )
                            log_file.write(
                                "[파싱 JSON]\n"
                                + json.dumps(
                                    result,
                                    ensure_ascii=False,
                                    indent=2,
                                )
                                + "\n"
                            )
                            log_file.write(
                                "========================================\n"
                            )

                        raise

                return result

            except Exception as error:
                last_error = error

                print(
                    "[QWEN] JSON 분석 요청 실패 "
                    f"({attempt}/3): "
                    f"{error}"
                )

                if attempt < 3:
                    # 같은 요청을 그대로 반복하지 않는다.
                    # Qwen이 잘못 출력한 내용을 보여주고
                    # JSON Schema 형식으로 다시 출력하도록 한다.
                    if content:
                        payload["messages"].append({
                            "role": "assistant",
                            "content": content,
                        })

                    payload["messages"].append({
                        "role": "user",
                        "content": (
                            "방금 응답은 검증에 실패했습니다.\n\n"
                            "[검증 실패 원인]\n"
                            f"{error}\n\n"
                            "[수정 지시]\n"
                            "1. 위 검증 실패 원인을 정확히 수정하세요.\n"
                            "2. 처음 요청한 현재 JSON Schema를 다시 정확히 "
                            "확인하세요.\n"
                            "3. 이전 응답의 구조나 필드명을 따라 하지 마세요.\n"
                            "4. 현재 JSON Schema에 정의된 필드만 사용하세요.\n"
                            "5. 현재 JSON Schema의 required 필드를 모두 "
                            "빠짐없이 작성하세요.\n"
                            "6. 배열로 정의된 필드는 반드시 JSON 배열([])로, "
                            "객체로 정의된 필드는 반드시 JSON 객체({})로 "
                            "반환하세요.\n"
                            "7. 각 필드의 type, enum 등 현재 JSON Schema의 "
                            "제약조건을 정확히 지키세요.\n"
                            "8. 설명문, 보고서, Markdown, 표, 코드펜스는 "
                            "절대로 출력하지 마세요.\n"
                            "9. JSON 객체 하나만 처음부터 다시 반환하세요.\n"
                            "10. 응답의 첫 글자는 반드시 { 이고 마지막 글자는 "
                            "반드시 } 이어야 합니다."
                        ),
                    })

                    time.sleep(2)

        raise RuntimeError(
            "Qwen 상담 분석 요청 실패: "
            f"{last_error}"
        )


    # ============================================================
    # 화자 역할 판별
    # ============================================================
    def detect_speakers(
        self,
        dialogue: list,
        agent_name: str = "",
    ) -> dict:
        """
        Pyannote가 분리한 화자의 역할을 판별한다.

        1화자는 Qwen 역할 판별을 생략한다.
        2화자는 Qwen으로 agent/customer를 판별한다.
        응답 형식 오류는 재시도하고, 최종 실패해도 전체 분석은 계속한다.
        """

        speakers = []
        for item in dialogue:
            speaker = str(
                item.get("speaker", "UNKNOWN")
            ).strip()
            if (
                speaker
                and speaker != "UNKNOWN"
                and speaker not in speakers
            ):
                speakers.append(speaker)

        if len(speakers) == 1:
            print(
                "[QWEN] 단일 화자 감지: "
                f"{speakers[0]}"
            )
            return {
                speakers[0]: "unknown",
            }

        if len(speakers) < 2:
            print("[QWEN] 유효한 화자를 찾지 못했습니다.")
            return {}

        speaker_0 = speakers[0]
        speaker_1 = speakers[1]

        # 명확한 상담원 자기소개가 있으면 Qwen 추론보다 우선한다.
        # 예: "안녕하세요. 한우물 정수기 이계숙입니다."
        # STT가 브랜드명을 조금 틀릴 수 있으므로 등록 상담원 이름과
        # 자기소개 문맥을 함께 확인한다.
        agent_names = (
            *([agent_name.strip()] if agent_name and agent_name.strip() else []),
            "민경주",
            "오정미",
            "강성경",
            "이계숙",
            "안지원",
            "윤현수",
            "윤영준",
            "정진희",
            "이근정",
            "김근아",
            "고경선",
        )

        intro_markers = (
            "입니다",
            "상담사",
            "상담원",
            "정수기",
            "한우물",
        )

        agent_intro_scores = {
            speaker_0: 0,
            speaker_1: 0,
        }

        # 통화 초반부를 우선 확인한다. 상담원 자기소개는 일반적으로
        # 초반에 나오며, 고객이 상담원 이름을 나중에 언급하는 경우와
        # 구분하기 위해 전체 통화를 무조건 검색하지 않는다.
        for item in dialogue[:30]:
            speaker = str(
                item.get("speaker", "UNKNOWN")
            ).strip()
            text = str(
                item.get("text", "")
            ).strip()

            if speaker not in agent_intro_scores or not text:
                continue

            matched_name = next(
                (
                    name
                    for name in agent_names
                    if name in text
                ),
                None,
            )

            if not matched_name:
                continue

            marker_count = sum(
                1
                for marker in intro_markers
                if marker in text
            )

            # 등록 상담원 이름 + "입니다"는 매우 강한 자기소개 근거.
            if "입니다" in text:
                agent_intro_scores[speaker] += 10

            # 정수기/한우물/상담원 등의 문맥도 보조 근거로 사용.
            agent_intro_scores[speaker] += marker_count

        strong_agents = [
            speaker
            for speaker, score in agent_intro_scores.items()
            if score >= 10
        ]

        if len(strong_agents) == 1:
            detected_agent = strong_agents[0]
            detected_customer = (
                speaker_1
                if detected_agent == speaker_0
                else speaker_0
            )

            print(
                "[QWEN] 상담원 자기소개 패턴으로 화자 역할 확정: "
                f"{detected_agent}=agent, "
                f"{detected_customer}=customer"
            )

            return {
                detected_agent: "agent",
                detected_customer: "customer",
            }

        dialogue_text = self.build_dialogue_text(dialogue)

        first_pattern = (
            f"{speaker_0}=agent,"
            f"{speaker_1}=customer"
        )
        second_pattern = (
            f"{speaker_0}=customer,"
            f"{speaker_1}=agent"
        )

        system_prompt = f"""
당신의 임무는 고객 상담 통화에서 두 화자의 역할만 판별하는 것입니다.

화자는 다음 두 명입니다.
{speaker_0}
{speaker_1}

역할:
agent = 상담원
customer = 고객

파일명에서 확인된 상담원 이름: {agent_name or "정보 없음"}
이 이름은 상담원의 자기소개를 확인하는 보조 근거이며, 이름만으로 화자를 단정하지 마세요.

상담원은 일반적으로 상담 인사, 상품 설명, 고객 정보 확인,
가격 및 조건 안내, 주문/계약 절차 안내, 고객 질문에 대한 답변을 합니다.

고객은 일반적으로 상품 문의, 질문, 요구사항 전달,
동의 또는 거절, 구매 의사 표현, 불만 또는 요청을 합니다.

두 화자는 반드시 서로 다른 역할이어야 합니다.

응답은 반드시 다음 두 형식 중 하나만 사용하세요.

{first_pattern}

또는

{second_pattern}

설명하지 마세요.
상담 내용을 요약하지 마세요.
JSON을 사용하지 마세요.
Markdown을 사용하지 마세요.
다른 문장을 추가하지 마세요.
""".strip()

        user_prompt = f"""
다음 고객 상담 대화를 읽고 두 화자의 역할만 판별하세요.

{dialogue_text}

상담 내용을 요약하지 말고 반드시 지정된 한 줄 형식으로만 답하세요.
""".strip()

        payload = {
            "model": self.model,
            "stream": False,
            "think": False,
            "options": {
                "temperature": 0,
            },
            "messages": [
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": user_prompt,
                },
            ],
        }

        last_error = None

        for attempt in range(1, 4):
            content = ""

            try:
                response_data = self._request_ollama(payload)

                content = (
                    response_data
                    .get("message", {})
                    .get("content", "")
                    .strip()
                )

                if not content:
                    raise RuntimeError(
                        "화자 판별 응답이 비어 있습니다."
                    )

                print(
                    "[QWEN] 화자 판별 응답:",
                    repr(content),
                )

                normalized = (
                    content
                    .replace(" ", "")
                    .replace("\n", "")
                    .replace("\r", "")
                    .replace("`", "")
                )

                if first_pattern in normalized:
                    return {
                        speaker_0: "agent",
                        speaker_1: "customer",
                    }

                if second_pattern in normalized:
                    return {
                        speaker_0: "customer",
                        speaker_1: "agent",
                    }

                raise RuntimeError(
                    "화자 판별 응답 형식 오류: "
                    f"{content!r}"
                )

            except Exception as error:
                last_error = error

                print(
                    "[QWEN] 화자 판별 실패 "
                    f"({attempt}/3): {error}"
                )

                if attempt < 3:
                    if content:
                        payload["messages"].append({
                            "role": "assistant",
                            "content": content,
                        })

                    payload["messages"].append({
                        "role": "user",
                        "content": (
                            "방금 응답은 형식이 잘못되었습니다. "
                            "상담 내용을 요약하지 마세요. "
                            "반드시 아래 두 형식 중 하나만 "
                            "한 줄로 출력하세요.\n"
                            f"{first_pattern}\n"
                            f"{second_pattern}"
                        ),
                    })

                    time.sleep(2)

        print(
            "[QWEN] 화자 역할 판별 최종 실패. "
            "unknown으로 계속 진행합니다: "
            f"{last_error}"
        )

        return {
            speaker_0: "unknown",
            speaker_1: "unknown",
        }


    # ============================================================
    # 화자 대화 보정
    # ============================================================
    def refine_dialogue(
        self,
        dialogue: list,
        mapping: dict,
    ) -> list:
        """
        Pyannote의 화자 분리 결과를 Qwen이 문맥으로 2차 보정한다.

        중요한 원칙:
        - 원문 텍스트를 수정/요약/추가하지 않는다.
        - 대화 블록의 순서를 변경하지 않는다.
        - 각 블록의 speaker/role만 필요할 때 교정한다.
        - Qwen 응답이 이상하면 원본 dialogue를 그대로 반환한다.
        """

        if not dialogue:
            return dialogue

        speakers = []
        for item in dialogue:
            speaker = str(
                item.get("speaker", "UNKNOWN")
            ).strip()
            if (
                speaker
                and speaker != "UNKNOWN"
                and speaker not in speakers
            ):
                speakers.append(speaker)

        if len(speakers) != 2:
            return self.apply_speaker_mapping(
                dialogue,
                mapping,
            )

        speaker_0 = speakers[0]
        speaker_1 = speakers[1]

        numbered_lines = []
        for index, item in enumerate(dialogue):
            text = str(
                item.get("text", "")
            ).strip()

            if not text:
                continue

            speaker = str(
                item.get("speaker", "UNKNOWN")
            ).strip()

            role = mapping.get(
                speaker,
                "unknown",
            )

            numbered_lines.append(
                f"{index}|{speaker}|{role}|{text}"
            )

        if not numbered_lines:
            return self.apply_speaker_mapping(
                dialogue,
                mapping,
            )

        system_prompt = f"""
당신은 고객 상담 통화의 화자 배정 오류만 교정하는 AI입니다.

화자는 정확히 두 명입니다.
{speaker_0}
{speaker_1}

역할:
agent = 상담원
customer = 고객

입력은 다음 형식입니다.
번호|현재 화자|현재 역할|원문

Pyannote 음성 화자분리 결과가 기본 기준입니다.
대부분의 화자 배정은 그대로 유지하세요.

전화 상담에서는 예/네/아/음 같은 짧은 맞장구와
화자 전환 직후의 짧은 발화가 앞뒤 화자에게 잘못 붙을 수 있습니다.
이런 '화자 경계' 주변을 특히 주의해서 확인하세요.

예를 들어 다음처럼 보일 수 있습니다.
고객: 이전 제품을 오래 사용했어요.
상담원: 예. 근데
고객: 그게 요즘 문제가 있어서요.

이 경우 '근데'가 다음 고객 발화의 시작일 가능성이 있지만,
현재 입력 블록의 원문을 분할하거나 이동할 수는 없습니다.
따라서 블록 전체 화자가 명백히 잘못된 경우에만 speaker를 변경하세요.
블록 안에 서로 다른 두 화자의 말이 섞였다고 판단되더라도
블록 전체를 억지로 다른 화자로 바꾸지 말고 현재 화자를 유지하세요.

문맥만으로 확신할 수 없는 예/네/아/음 등의 짧은 발화도
현재 화자를 그대로 유지하세요.
단순히 문장이 더 자연스럽다는 이유만으로 화자를 변경하지 마세요.

절대 원문을 수정하지 마세요.
절대 원문을 요약하지 마세요.
절대 문장을 추가하거나 삭제하지 마세요.
대화 순서를 변경하지 마세요.

각 입력 번호에 대해 화자만 출력하세요.
출력 형식은 반드시 아래와 같습니다.

0={speaker_0}
1={speaker_1}
2={speaker_0}

실제 번호와 화자는 입력에 맞게 출력하세요.
모든 입력 번호를 정확히 한 번씩 출력하세요.
설명, JSON, Markdown, 역할명(agent/customer)은 출력하지 마세요.
""".strip()

        user_prompt = (
            "다음 대화의 화자 배정만 보정하세요.\n\n"
            + "\n".join(numbered_lines)
        )

        payload = {
            "model": self.model,
            "stream": False,
            "think": False,
            "options": {
                "temperature": 0,
            },
            "messages": [
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": user_prompt,
                },
            ],
        }

        try:
            response_data = self._request_ollama(
                payload
            )

            content = (
                response_data
                .get("message", {})
                .get("content", "")
                .strip()
            )

            if not content:
                raise RuntimeError(
                    "화자 보정 응답이 비어 있습니다."
                )

            print(
                "[QWEN] 화자 보정 응답:",
                repr(content[:2000]),
            )

            assignments = {}

            for line in content.splitlines():
                line = line.strip()

                if not line or "=" not in line:
                    continue

                index_text, speaker = line.split(
                    "=",
                    1,
                )

                index_text = index_text.strip()
                speaker = speaker.strip()

                if not index_text.isdigit():
                    continue

                index = int(index_text)

                if speaker not in {
                    speaker_0,
                    speaker_1,
                }:
                    continue

                assignments[index] = speaker

            expected_indexes = {
                index
                for index, item in enumerate(dialogue)
                if str(item.get("text", "")).strip()
            }

            if set(assignments.keys()) != expected_indexes:
                raise RuntimeError(
                    "화자 보정 응답의 번호가 "
                    "입력 대화와 일치하지 않습니다."
                )

            refined = []

            for index, item in enumerate(dialogue):
                original_speaker = str(
                    item.get(
                        "speaker",
                        "UNKNOWN",
                    )
                )

                speaker = assignments.get(
                    index,
                    original_speaker,
                )

                refined.append({
                    "speaker": speaker,
                    "role": mapping.get(
                        speaker,
                        "unknown",
                    ),
                    "start": item.get(
                        "start",
                        0,
                    ),
                    "end": item.get(
                        "end",
                        0,
                    ),
                    "text": item.get(
                        "text",
                        "",
                    ),
                })

            return refined

        except Exception as error:
            print(
                "[QWEN] 화자 보정 실패. "
                "기존 화자 분리 결과를 사용합니다: "
                f"{error}"
            )

            return self.apply_speaker_mapping(
                dialogue,
                mapping,
            )


    # ============================================================
    # 상담 내용 분석 + 품질평가 통합
    # ============================================================
    def analyze_and_evaluate(
        self,
        transcript: str,
        dialogue: list,
    ) -> dict:
        """
        상담 분석과 CSC QA 평가를 서로 독립된 Qwen 요청으로 수행한다.

        1차: 상담 분석 7개 필드
        2차: 기본평가 14개 + 가점 3개

        하나의 큰 구조화 출력으로 묶지 않아 Qwen 모델의
        필드 누락 가능성을 줄인다.
        """
        dialogue_text = self.build_dialogue_text(dialogue)

        # ============================================================
        # 1. 상담 내용 분석
        #    Qwen은 단순 텍스트 형식만 출력하고 Python이 구조화한다.
        # ============================================================
        analysis_system_prompt = (
            "당신은 한우물 정수기 고객상담 분석 담당자입니다. "
            "제공된 실제 상담 내용만 근거로 분석하세요. "
            "상담 성공/실패 여부는 판단하지 마세요. "
            "반드시 아래 7개 항목만 한 줄씩 출력하세요. "
            "JSON, Markdown, 제목, 표, 코드펜스, 추가 설명은 "
            "절대로 출력하지 마세요.\n\n"
            "SUMMARY=상담 핵심 요약\n"
            "CATEGORY=상담 분류\n"
            "SENTIMENT=고객 감정\n"
            "KEYWORDS=키워드1|키워드2|키워드3\n"
            "ISSUES=상담 과정에서 확인된 고객 불만, 우려, 장애요인, 일정·설치·결제·계약 관련 주의사항, 추가 확인이 필요한 사항, 상담 과정에서 발생한 문제를 작성합니다. 단순한 상담 주제나 정상적으로 완료된 일반 안내는 이슈로 만들지 않습니다. 여러 개면 | 로 구분하고 실제 이슈가 없으면 없음\n"
            "FOLLOW_UP_REQUIRED=true 또는 false\n"
            "FOLLOW_UP_REASON=후속 조치가 필요한 이유\n\n"
            "SUMMARY는 고객 요청과 상담사가 안내한 핵심 내용을 "
            "구체적으로 작성하세요. "
            "CATEGORY와 SENTIMENT는 반드시 작성하세요. "
            "KEYWORDS는 검색과 통계에 유용한 핵심 키워드를 "
            "가능하면 3~5개 작성하고 | 문자로 구분하세요. "
            "특별한 이슈가 없으면 ISSUES=없음 으로 작성하세요. "
            "후속 조치가 필요하지 않으면 "
            "FOLLOW_UP_REQUIRED=false, FOLLOW_UP_REASON=없음으로 "
            "작성하세요."
        )

        analysis_user_prompt = (
            "아래 상담을 분석하세요.\n\n"
            "[화자 구분 상담 대화]\n"
            f"{dialogue_text}\n\n"
            "[원본 STT 참고]\n"
            f"{transcript}"
        )

        analysis_payload = {
            "model": self.model,
            "stream": False,
            "think": False,
            "options": {
                "temperature": 0,
            },
            "messages": [
                {
                    "role": "system",
                    "content": analysis_system_prompt,
                },
                {
                    "role": "user",
                    "content": analysis_user_prompt,
                },
            ],
        }

        analysis = None
        last_analysis_error = None

        for attempt in range(1, 4):
            try:
                response_data = self._request_ollama(
                    analysis_payload
                )

                content = (
                    response_data
                    .get("message", {})
                    .get("content", "")
                    .strip()
                )

                if not content:
                    raise RuntimeError(
                        "Qwen 상담 분석 응답이 비어 있습니다."
                    )

                print(
                    "[QWEN] 상담 분석 텍스트 응답:",
                    repr(content[:1500]),
                )

                fields = {}

                valid_keys = {
                    "SUMMARY",
                    "CATEGORY",
                    "SENTIMENT",
                    "KEYWORDS",
                    "ISSUES",
                    "FOLLOW_UP_REQUIRED",
                    "FOLLOW_UP_REASON",
                }

                for line in content.splitlines():
                    line = line.strip()

                    if not line or "=" not in line:
                        continue

                    key, value = line.split("=", 1)
                    key = key.strip().upper()
                    value = value.strip()

                    if key in valid_keys:
                        fields[key] = value

                summary = fields.get("SUMMARY", "").strip()
                category = fields.get("CATEGORY", "").strip()
                sentiment = fields.get("SENTIMENT", "").strip()

                if not summary:
                    raise RuntimeError(
                        "Qwen 상담 분석 SUMMARY가 비어 있습니다."
                    )

                if not category:
                    raise RuntimeError(
                        "Qwen 상담 분석 CATEGORY가 비어 있습니다."
                    )

                if not sentiment:
                    raise RuntimeError(
                        "Qwen 상담 분석 SENTIMENT가 비어 있습니다."
                    )

                keywords = [
                    item.strip()
                    for item in fields.get(
                        "KEYWORDS",
                        "",
                    ).split("|")
                    if item.strip()
                    and item.strip() != "없음"
                ]

                issues = [
                    item.strip()
                    for item in fields.get(
                        "ISSUES",
                        "",
                    ).split("|")
                    if item.strip()
                    and item.strip() != "없음"
                ]

                follow_up_text = fields.get(
                    "FOLLOW_UP_REQUIRED",
                    "false",
                ).strip().lower()

                if follow_up_text not in ("true", "false"):
                    raise RuntimeError(
                        "Qwen FOLLOW_UP_REQUIRED는 "
                        "true 또는 false여야 합니다."
                    )

                follow_up_required = (
                    follow_up_text == "true"
                )

                follow_up_reason = fields.get(
                    "FOLLOW_UP_REASON",
                    "",
                ).strip()

                if follow_up_reason == "없음":
                    follow_up_reason = ""

                if (
                    follow_up_required
                    and not follow_up_reason
                ):
                    raise RuntimeError(
                        "후속 조치가 필요한데 "
                        "FOLLOW_UP_REASON이 비어 있습니다."
                    )

                analysis = {
                    "summary": summary,
                    "category": category,
                    "sentiment": sentiment,
                    "keywords": keywords,
                    "issues": issues,
                    "follow_up_required": follow_up_required,
                    "follow_up_reason": follow_up_reason,
                }

                break

            except Exception as error:
                last_analysis_error = error

                print(
                    "[QWEN] 상담 분석 텍스트 처리 실패 "
                    f"({attempt}/3): {error}"
                )

                if attempt < 3:
                    # 실패한 Qwen 응답을 대화 이력에 넣지 않는다.
                    # 원본 요청 + 짧은 형식 지시만 다시 보낸다.
                    analysis_payload["messages"] = [
                        {
                            "role": "system",
                            "content": analysis_system_prompt,
                        },
                        {
                            "role": "user",
                            "content": analysis_user_prompt,
                        },
                        {
                            "role": "user",
                            "content": (
                                "반드시 지정된 7개 KEY=VALUE 줄만 "
                                "출력하세요. JSON이나 Markdown은 "
                                "출력하지 마세요. SUMMARY, CATEGORY, "
                                "SENTIMENT는 비워두지 마세요."
                            ),
                        },
                    ]
                    time.sleep(2)

        if analysis is None:
            raise RuntimeError(
                "Qwen 상담 분석 요청 실패: "
                f"{last_analysis_error}"
            )

        # ============================================================
        # 2. CSC 통화품질 평가
        #    JSON Schema를 사용하지 않는다.
        #    Qwen은 7개씩 단순 텍스트를 출력하고 Python이 검증/구조화한다.
        # ============================================================
        allowed_scores = {}
        rule_text_by_code = {}

        for item in EVALUATION_RULES:
            item_code = str(item.get("code", "")).strip()
            item_name = str(item.get("name", "")).strip()
            max_score = int(item.get("max_score", 0))

            scores = []
            level_lines = []

            for level in item.get("levels", []):
                score = int(level.get("score", 0))
                criteria = str(level.get("criteria", "")).strip()

                scores.append(score)
                level_lines.append(
                    f"- {score}점: {criteria}"
                )

            allowed_scores[item_code] = sorted(
                set(scores),
                reverse=True,
            )

            rule_text = (
                f"[{item_code}] {item_name} "
                f"(최대 {max_score}점)\n"
                + "\n".join(level_lines)
            )

            notes = str(item.get("notes", "")).strip()
            if notes:
                rule_text += f"\n주의: {notes}"

            rule_text_by_code[item_code] = rule_text

        evaluation_item_codes = [
            str(item.get("code", "")).strip()
            for item in EVALUATION_RULES
        ]

        first_codes = evaluation_item_codes[:7]
        second_codes = evaluation_item_codes[7:]

        evaluation_system_prompt = (
            "당신은 한우물 정수기 고객상담의 CSC 통화품질 "
            "QA 평가 담당자입니다. "
            "반드시 실제 상담 대화와 이번 요청에 제공된 "
            "평가기준만 근거로 평가하세요. "
            "이번 요청에 포함된 평가항목만 평가하세요. "
            "각 항목은 정의된 점수 단계 중 정확히 하나만 선택하세요. "
            "임의 중간점수를 만들지 마세요. "
            "낮은 점수는 명확한 근거가 있을 때만 선택하세요. "
            "판단이 불확실하면 상담사에게 불리하게 추측하지 마세요. "
            "STT 오인식, 화자분리 오류, 녹음품질, 전화선 잡음 자체를 "
            "감점 근거로 사용하지 마세요. "
            "텍스트로 확인하기 어려운 음성 특성도 추측하지 마세요. "
            "VOC 유발 -10점은 현재 평가하지 않습니다.\n\n"
            "출력 형식은 반드시 다음 한 줄 형식만 사용하세요.\n"
            "항목코드|점수|평가이유|대화근거\n\n"
            "각 평가항목을 정확히 한 줄씩 출력하세요. "
            "JSON, Markdown, 번호, 제목, 표, 코드펜스, "
            "추가 설명은 절대로 출력하지 마세요. "
            "평가이유와 대화근거 안에는 | 문자를 사용하지 마세요. "
            "명확한 대화근거가 없으면 대화근거에는 없음이라고 작성하세요."
        )

        def parse_evaluation_text(
            content: str,
            group_codes: list,
        ) -> list:
            parsed = {}

            for raw_line in content.splitlines():
                line = raw_line.strip()

                if not line or "|" not in line:
                    continue

                parts = [
                    part.strip()
                    for part in line.split("|", 3)
                ]

                if len(parts) != 4:
                    continue

                item_code, raw_score, reason, evidence = parts

                if item_code not in group_codes:
                    continue

                if item_code in parsed:
                    raise RuntimeError(
                        "Qwen 평가항목 중복: "
                        f"{item_code}"
                    )

                normalized_score = str(raw_score).strip()
                if normalized_score.endswith("점"):
                    normalized_score = normalized_score[:-1].strip()

                try:
                    score = int(normalized_score)
                except (TypeError, ValueError):
                    raise RuntimeError(
                        "Qwen 평가점수 형식 오류: "
                        f"{item_code}={raw_score!r}"
                    )

                if score not in allowed_scores[item_code]:
                    raise RuntimeError(
                        "허용되지 않은 평가점수: "
                        f"{item_code}={score}, "
                        f"허용={allowed_scores[item_code]}"
                    )

                if not reason:
                    raise RuntimeError(
                        "Qwen 평가이유 누락: "
                        f"{item_code}"
                    )

                if not evidence:
                    evidence = "없음"

                parsed[item_code] = {
                    "item_code": item_code,
                    "score": score,
                    "reason": reason,
                    "evidence": evidence,
                }

            missing_codes = [
                code
                for code in group_codes
                if code not in parsed
            ]

            if missing_codes:
                raise RuntimeError(
                    "Qwen 평가항목 누락: "
                    + ", ".join(missing_codes)
                )

            return [
                parsed[code]
                for code in group_codes
            ]

        def request_single_evaluation(
            item_code: str,
        ) -> dict:
            """
            QA Hybrid V3

            Qwen은 숫자 점수를 출력하지 않는다.
            Qwen은 평가기준의 의미상 단계만 LEVEL_1..LEVEL_N으로 판단한다.
            Python이 LEVEL을 EVALUATION_RULES의 실제 점수로 변환한다.

            형식이 깨지거나 판단이 불확실하면 감점하지 않는다.
            """
            rule = next(
                item
                for item in EVALUATION_RULES
                if str(item.get("code", "")).strip() == item_code
            )

            levels = list(rule.get("levels", []))
            if not levels:
                raise RuntimeError(f"평가 단계가 없습니다: {item_code}")

            # config에 정의된 순서를 그대로 사용하되 높은 점수부터 정렬한다.
            levels = sorted(
                levels,
                key=lambda x: int(x.get("score", 0)),
                reverse=True,
            )

            max_score = int(levels[0].get("score", 0))
            dialogue_lines = [
                line.strip()
                for line in dialogue_text.splitlines()
                if line.strip()
            ]

            def make_result(score: int, reason: str, evidence: str) -> dict:
                return {
                    "item_code": item_code,
                    "score": int(score),
                    "reason": reason,
                    "evidence": evidence or "없음",
                }

            # 첫인사/끝인사는 짧은 구간을 Python이 직접 확인한다.
            # STT/화자분리 때문에 명확한 결함이 아니면 감점하지 않는다.
            if item_code == "opening_greeting":
                text = "\n".join(dialogue_lines[:16])
                normalized = text.replace(" ", "")
                has_greeting = any(
                    x in normalized
                    for x in ("안녕하세요", "안녕하십니까", "반갑습니다")
                )
                has_company = "한우물" in normalized
                has_intro = any(
                    x in normalized
                    for x in ("입니다", "상담사", "상담원")
                )

                if has_greeting and has_company and has_intro:
                    return make_result(
                        max_score,
                        "상담 시작부에서 인사말, 소속, 자기소개가 확인됨",
                        text,
                    )

                return make_result(
                    max_score,
                    "STT 기준으로 명확한 첫인사 감점 근거를 확정하기 어려워 감점하지 않음",
                    text,
                )

            if item_code == "closing_greeting":
                text = "\n".join(dialogue_lines[-16:])
                normalized = text.replace(" ", "")
                if any(
                    x in normalized
                    for x in (
                        "감사합니다",
                        "고맙습니다",
                        "좋은하루",
                        "안녕히계세요",
                        "안녕히가세요",
                    )
                ):
                    return make_result(
                        max_score,
                        "상담 종료부에서 감사 또는 종료 인사가 확인됨",
                        text,
                    )

                return make_result(
                    max_score,
                    "STT 기준으로 명확한 끝인사 감점 근거를 확정하기 어려워 감점하지 않음",
                    text,
                )

            # Qwen에게 숫자를 보여주지 않고 의미상 단계만 제공한다.
            level_lines = []
            for idx, level in enumerate(levels, start=1):
                criteria = str(level.get("criteria", "")).strip()
                level_lines.append(f"LEVEL_{idx}: {criteria}")

            notes = str(rule.get("notes", "")).strip()
            criteria_text = "\n".join(level_lines)
            if notes:
                criteria_text += f"\n주의사항: {notes}"

            system_prompt = (
                "당신은 한우물 정수기 고객상담 CSC 통화품질 검토자입니다. "
                "이번에 지정한 평가항목 하나만 의미적으로 판단하세요. "
                "숫자 점수는 절대로 출력하지 마세요. "
                "아래 LEVEL은 Python이 나중에 점수로 변환합니다. "
                "평가의 기본값은 최고 단계 LEVEL_1입니다. "
                "정상적인 상담, 사소한 말실수, 일회성 어색한 표현, "
                "고객에게 실질적 불편을 주지 않은 경미한 상황은 감점하지 마세요. "
                "낮은 단계는 해당 기준의 구체적인 위반이 실제 상담원 발화에서 "
                "명확히 확인될 때만 선택하세요. "
                "최저 단계는 해당 기준의 심각한 위반 또는 반복적인 문제가 "
                "명확히 확인될 때만 선택하세요. "
                "다만 평가기준에서 1회 위반만으로 최저점을 명시한 경우에는 "
                "그 명시적 기준을 우선하세요. "
                "감점 시 실제 상담원 발화를 짧게 인용하고 왜 위반인지 설명하세요. "
                "인용 가능한 구체적 근거가 없으면 감점하지 마세요. "
                "불확실하거나 STT 오류, 화자분리 오류, 녹음 문제로 판단하기 "
                "어려우면 UNKNOWN을 선택하세요. "
                "대화에 없는 사실을 추측하지 마세요. "
                "반드시 세 줄만 출력하세요: "
                "LEVEL=LEVEL_1 (또는 LEVEL_2, LEVEL_3, UNKNOWN), "
                "EVIDENCE=상담원 발화 원문 그대로, "
                "REASON=위반 사유. "
                "감점하지 않을 때는 EVIDENCE=없음으로 작성하세요. "
                "감점 시 EVIDENCE는 상담원이 실제 말한 연속된 원문이어야 합니다."
            )

            user_prompt = (
                f"[평가항목]\n{item_code}\n\n"
                f"[단계 기준]\n{criteria_text}\n\n"
                f"[상담 대화]\n{dialogue_text}\n\n"
                "[판단]\n"
                "숫자 점수는 쓰지 말고 가장 적합한 LEVEL 하나만 선택하세요. "
                "감점 근거가 명확하지 않으면 LEVEL_1 또는 UNKNOWN으로 판단하세요. "
                "LEVEL_2 이하를 선택할 때는 상담원 실제 발화와 위반 이유를 "
                "반드시 LEVEL=, EVIDENCE=, REASON= 세 줄로 제시하세요. "
                "EVIDENCE에는 상담원 발화를 원문 그대로 복사하세요."
            )

            last_error = None

            for attempt in range(1, 4):
                content = ""
                try:
                    payload = {
                        "model": self.model,
                        "stream": False,
                        "think": False,
                        "options": {"temperature": 0},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    }

                    response_data = self._request_ollama(payload)
                    content = (
                        response_data.get("message", {}).get("content", "").strip()
                    )
                    if not content:
                        raise RuntimeError(f"Qwen 빈 응답: {item_code}")

                    # 임의 설명 속 LEVEL 언급을 판정값으로 오인하지 않는다.
                    # 명시적인 LEVEL= 필드만 읽고, 감점에는 실제 상담원 발화가 필요하다.
                    fields = {}
                    for line in content.splitlines():
                        if "=" not in line:
                            continue
                        key, value = line.split("=", 1)
                        key = key.strip().upper()
                        if key in {"LEVEL", "EVIDENCE", "REASON"}:
                            fields[key] = value.strip()

                    match = re.fullmatch(r"LEVEL[_\s-]?(\d+)", fields.get("LEVEL", "").upper())
                    if not match:
                        return make_result(max_score, "평가 단계 형식이 불명확하여 감점하지 않음", content)

                    selected = int(match.group(1))
                    if not 1 <= selected <= len(levels):
                        return make_result(max_score, "평가 단계가 유효하지 않아 감점하지 않음", content)

                    score = int(levels[selected - 1].get("score", max_score))
                    if score == max_score:
                        return make_result(score, "명확한 감점 근거 없음", content)

                    evidence = fields.get("EVIDENCE", "").strip().strip(chr(34)).strip(chr(39))
                    reason = fields.get("REASON", "").strip()
                    agent_texts = [
                        str(line.get("text", "")).strip()
                        for line in dialogue
                        if str(line.get("role", "")).strip() == "agent"
                    ]
                    normalized_evidence = re.sub(r"\s+", "", evidence)
                    verified = (
                        len(normalized_evidence) >= 5
                        and evidence not in {"없음", "해당 없음", "없습니다"}
                        and any(normalized_evidence in re.sub(r"\s+", "", t) for t in agent_texts)
                    )
                    if not verified or len(reason) < 5:
                        return make_result(
                            max_score,
                            "상담원 실제 발화에 근거한 감점 사유가 검증되지 않아 감점하지 않음",
                            content,
                        )
                    return make_result(score, reason, evidence)

                except Exception as error:
                    last_error = error
                    if attempt < 3:
                        time.sleep(2)

            return make_result(
                max_score,
                "QA 의미분석 호출 실패로 감점하지 않음",
                str(last_error) if last_error else "없음",
            )

        # 14개 기본 평가항목을 각각 독립 호출한다.
        # 한 항목의 형식 오류는 해당 항목만 재시도한다.
        raw_evaluations = []

        for item_code in evaluation_item_codes:
            print(
                "[QWEN] QA 항목별 평가 중: "
                f"{item_code}"
            )
            raw_evaluations.append(
                request_single_evaluation(item_code)
            )

        # ============================================================
        # 3. 가점 평가
        #    가점 3개도 각각 독립 호출한다.
        # ============================================================
        bonus_rule_by_code = {}

        for item in BONUS_RULES:
            code = str(item.get("code", "")).strip()
            bonus_rule_by_code[code] = (
                f"[{code}] "
                f"{item.get('name', '')} "
                f"(충족 시 +{int(item.get('score', 1))}점)\n"
                f"- {item.get('criteria', '')}"
            )

        bonus_item_codes = list(bonus_rule_by_code.keys())

        bonus_system_prompt = (
            "당신은 한우물 정수기 고객상담의 CSC 통화품질 가점 검토자입니다. "
            "이번에 지정된 가점항목 하나만 판단하세요. "
            "숫자 점수는 절대로 출력하지 마세요. "
            "조건이 실제 대화에서 명확하게 충족될 때만 BONUS_FOUND라고 "
            "판단하세요. 미충족 또는 판단불가는 BONUS_NOT_FOUND입니다. "
            "단순 감사나 형식적 인사를 고객 칭찬으로 판단하지 마세요. "
            "기본 평가의 공감과 가점의 우수 공감은 별개입니다. "
            "STT 오인식이나 화자분리 오류를 근거로 가점을 만들지 마세요. "
            "응답 어디엔가 BONUS_FOUND 또는 BONUS_NOT_FOUND 중 하나만 "
            "명시하고 나머지는 자유로운 한국어로 근거를 설명하세요."
        )

        def request_single_bonus(
            item_code: str,
        ) -> dict:
            """
            Qwen은 가점 숫자를 만들지 않는다.
            의미상 BONUS_FOUND 여부만 판단하고 Python이 0/1로 변환한다.
            형식이 불명확하면 가점을 주지 않는다.
            """
            rule_text = bonus_rule_by_code[item_code]
            last_error = None

            for attempt in range(1, 4):
                content = ""
                try:
                    user_prompt = (
                        "[가점 기준]\n"
                        f"{rule_text}\n\n"
                        "[가점항목]\n"
                        f"{item_code}\n\n"
                        "[상담 대화]\n"
                        f"{dialogue_text}\n\n"
                        "[판단]\n"
                        "숫자 점수는 쓰지 마세요. "
                        "명확히 충족하면 BONUS_FOUND, "
                        "그 외에는 BONUS_NOT_FOUND로 판단하세요."
                    )

                    payload = {
                        "model": self.model,
                        "stream": False,
                        "think": False,
                        "options": {"temperature": 0},
                        "messages": [
                            {"role": "system", "content": bonus_system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    }

                    response_data = self._request_ollama(payload)
                    content = (
                        response_data.get("message", {}).get("content", "").strip()
                    )
                    if not content:
                        raise RuntimeError(f"Qwen 가점 빈 응답: {item_code}")

                    upper = content.upper()

                    # NOT_FOUND를 먼저 확인해야 FOUND 부분문자열과 충돌하지 않는다.
                    has_not_found = "BONUS_NOT_FOUND" in upper
                    has_found = (
                        re.search(r"\bBONUS_FOUND\b", upper) is not None
                    )

                    if has_not_found:
                        score = 0
                        reason = "가점 조건의 명확한 충족 근거가 확인되지 않음"
                    elif has_found:
                        score = int(next(
                            (rule.get("score", 1) for rule in BONUS_RULES
                             if str(rule.get("code", "")).strip() == item_code),
                            1,
                        ))
                        reason = "가점 조건의 명확한 충족 근거가 확인됨"
                    else:
                        score = 0
                        reason = "Qwen 가점판단 형식이 불명확하여 가점을 부여하지 않음"

                    return {
                        "item_code": item_code,
                        "score": score,
                        "reason": reason,
                        "evidence": content or "없음",
                    }

                except Exception as error:
                    last_error = error
                    if attempt < 3:
                        time.sleep(2)

            # 가점은 실패 시 0점. 전체 QA는 중단하지 않는다.
            return {
                "item_code": item_code,
                "score": 0,
                "reason": "가점 의미분석 호출 실패로 가점을 부여하지 않음",
                "evidence": str(last_error) if last_error else "없음",
            }

        raw_bonuses = []

        for item_code in bonus_item_codes:
            print(
                "[QWEN] 가점 항목별 평가 중: "
                f"{item_code}"
            )
            raw_bonuses.append(
                request_single_bonus(item_code)
            )

        # ============================================================
        # 4. Python에서 최종 평가 JSON 생성
        # ============================================================
        raw_evaluation_map = {
            str(item.get("item_code", "")).strip(): item
            for item in raw_evaluations
            if isinstance(item, dict)
        }

        evaluations = []
        base_score = 0
        base_max_score = 0

        for config_item in EVALUATION_RULES:
            item_code = str(
                config_item.get("code", "")
            ).strip()
            item_name = str(
                config_item.get("name", "")
            ).strip()
            max_score = int(
                config_item.get("max_score", 0)
            )

            raw_item = raw_evaluation_map[item_code]
            score = int(
                raw_item.get("score", max_score)
            )

            base_max_score += max_score
            base_score += score

            evaluations.append({
                "item_code": item_code,
                "item_name": item_name,
                "max_score": max_score,
                "score": score,
                "reason": str(
                    raw_item.get("reason", "")
                ).strip(),
                "evidence": str(
                    raw_item.get("evidence", "")
                ).strip(),
            })

        raw_bonus_map = {
            str(item.get("item_code", "")).strip(): item
            for item in raw_bonuses
            if isinstance(item, dict)
        }

        bonuses = []
        bonus_score = 0

        for config_item in BONUS_RULES:
            item_code = str(
                config_item.get("code", "")
            ).strip()
            raw_item = raw_bonus_map[item_code]
            score = int(
                raw_item.get("score", 0)
            )

            bonus_score += score

            bonuses.append({
                "item_code": item_code,
                "item_name": str(
                    config_item.get("name", "")
                ).strip(),
                "score": score,
                "max_score": int(config_item.get("score", 1)),
                "reason": str(
                    raw_item.get("reason", "")
                ).strip(),
                "evidence": str(
                    raw_item.get("evidence", "")
                ).strip(),
            })

        evaluation = {
            "base_max_score": base_max_score,
            "base_score": base_score,
            "bonus": {
                "score": bonus_score,
                "max_score": sum(int(item.get("score", 1)) for item in BONUS_RULES),
                "items": bonuses,
            },
            "total_score": (
                base_score
                + bonus_score
            ),
            "total_max_score": (
                base_max_score
                + sum(int(item.get("score", 1)) for item in BONUS_RULES)
            ),
            "evaluations": evaluations,
        }

        return {
            "analysis": analysis,
            "evaluation": evaluation,
        }

    def analyze(self, transcript: str, dialogue: list) -> dict:
        dialogue_text = self.build_dialogue_text(dialogue)

        system_prompt = """
당신은 고객 상담 통화 분석 AI입니다.

화자 역할:
agent = 상담원
customer = 고객

상담 내용을 분석하여 반드시 아래 7개 항목만 출력하세요.

SUMMARY=상담 핵심 요약
CATEGORY=상담 분류
SENTIMENT=고객 감정
KEYWORDS=키워드1|키워드2|키워드3
ISSUES=이슈1|이슈2|이슈3
FOLLOW_UP_REQUIRED=true 또는 false
FOLLOW_UP_REASON=후속 조치가 필요한 이유

중요 규칙:

1. 위 형식을 반드시 그대로 사용하세요.
2. 각 항목은 한 줄로 작성하세요.
3. 항목 이름을 변경하지 마세요.
4. Markdown을 사용하지 마세요.
5. 제목이나 설명을 추가하지 마세요.
6. JSON을 사용하지 마세요.
7. 상담 성공/실패 여부를 판단하지 마세요.
8. 계약 성공/실패 여부는 별도의 DB 데이터가 최종 기준입니다.
9. 현재 단계에서는 상담 내용 자체만 분석하세요.
10. 한국어로 작성하세요.
11. KEYWORDS와 ISSUES의 여러 값은 | 문자로 구분하세요.
12. FOLLOW_UP_REQUIRED는 반드시 true 또는 false만 사용하세요.
""".strip()

        user_prompt = f"""
다음 고객 상담 내용을 분석하세요.

[전체 상담 녹취]

{transcript}

[화자별 상담 대화]

{dialogue_text}

지정된 7개 항목만 출력하세요.
""".strip()

        payload = {
            "model": self.model,
            "stream": False,
            "think": False,
            "options": {
                "temperature": 0,
            },
            "messages": [
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": user_prompt,
                },
            ],
        }

        last_error = None

        for attempt in range(1, 4):
            try:
                response_data = self._request_ollama(
                    payload
                )

                content = (
                    response_data
                    .get("message", {})
                    .get("content", "")
                    .strip()
                )

                if not content:
                    raise RuntimeError(
                        "Qwen 상담 분석 응답이 비어 있습니다."
                    )

                print(
                    "[QWEN] 상담 분석 응답:",
                    repr(content[:1000]),
                )

                result = self._parse_analysis_text(
                    content
                )

                # 1차 분석문에서 구조화 필드가 제대로 나오지 않은 경우
                # 짧은 2차 Qwen 호출로 필요한 값만 추출한다.
                if (
                    not result.get("category")
                    or not result.get("keywords")
                ):
                    print(
                        "[QWEN] 구조화 필드 추가 추출 중..."
                    )

                    extracted = self.extract_analysis_fields(
                        result.get("summary", content)
                    )

                    result.update(
                        extracted
                    )

                return result

            except Exception as error:
                last_error = error

                print(
                    "[QWEN] 상담 분석 실패 "
                    f"({attempt}/3): {error}"
                )

                if attempt < 3:
                    time.sleep(2)

        raise RuntimeError(
            "Qwen 상담 분석 요청 실패: "
            f"{last_error}"
        )

    @staticmethod
    def _parse_analysis_text(content: str) -> dict:
        fields = {}

        valid_keys = {
            "SUMMARY",
            "CATEGORY",
            "SENTIMENT",
            "KEYWORDS",
            "ISSUES",
            "FOLLOW_UP_REQUIRED",
            "FOLLOW_UP_REASON",
        }

        for line in content.splitlines():
            line = line.strip()

            if not line or "=" not in line:
                continue

            key, value = line.split("=", 1)

            key = key.strip().upper()
            value = value.strip()

            if key in valid_keys:
                fields[key] = value

        # 지정한 형식을 Qwen이 정상적으로 지킨 경우
        if "SUMMARY" in fields:
            keywords = [
                item.strip()
                for item in fields.get(
                    "KEYWORDS",
                    ""
                ).split("|")
                if item.strip()
            ]

            issues = [
                item.strip()
                for item in fields.get(
                    "ISSUES",
                    ""
                ).split("|")
                if item.strip()
            ]

            follow_up_value = (
                fields.get(
                    "FOLLOW_UP_REQUIRED",
                    "false"
                )
                .strip()
                .lower()
            )

            return {
                "summary": fields.get(
                    "SUMMARY",
                    ""
                ),
                "category": fields.get(
                    "CATEGORY",
                    ""
                ),
                "sentiment": fields.get(
                    "SENTIMENT",
                    ""
                ),
                "keywords": keywords,
                "issues": issues,
                "follow_up_required": (
                    follow_up_value == "true"
                ),
                "follow_up_reason": fields.get(
                    "FOLLOW_UP_REASON",
                    ""
                ),
            }

        # Qwen이 지정 형식을 무시하고 일반 문장/Markdown으로
        # 응답하더라도 분석 결과 자체는 버리지 않는다.
        return {
            "summary": content.strip(),
            "category": "",
            "sentiment": "",
            "keywords": [],
            "issues": [],
            "follow_up_required": False,
            "follow_up_reason": "",
        }




    def extract_analysis_fields(
        self,
        analysis_text: str,
    ) -> dict:
        """
        1차 상담 분석문에서 검색/통계용 필드를 추출한다.
        """

        system_prompt = """
당신은 고객 상담 분석 결과에서 핵심 정보를 추출하는 AI입니다.

입력된 상담 분석문을 읽고 반드시 아래 형식으로만 답하세요.

CATEGORY=상담 분류
SENTIMENT=고객 감정
KEYWORDS=키워드1|키워드2|키워드3
ISSUES=이슈1|이슈2|이슈3
FOLLOW_UP_REQUIRED=true 또는 false
FOLLOW_UP_REASON=후속 조치 이유

규칙:

1. 반드시 6줄만 출력하세요.
2. 항목 이름을 변경하지 마세요.
3. Markdown을 사용하지 마세요.
4. JSON을 사용하지 마세요.
5. 설명이나 인사말을 추가하지 마세요.
6. 여러 키워드와 이슈는 | 문자로 구분하세요.
7. FOLLOW_UP_REQUIRED는 true 또는 false만 사용하세요.
8. 상담 성공/실패 여부는 판단하지 마세요.
9. 한국어로 작성하세요.
""".strip()

        user_prompt = f"""
다음 상담 분석문에서 정보를 추출하세요.

{analysis_text}
""".strip()

        payload = {
            "model": self.model,
            "stream": False,
            "think": False,
            "options": {
                "temperature": 0,
            },
            "messages": [
                {
                    "role": "system",
                    "content": system_prompt,
                },
                {
                    "role": "user",
                    "content": user_prompt,
                },
            ],
        }

        response_data = self._request_ollama(
            payload
        )

        content = (
            response_data
            .get("message", {})
            .get("content", "")
            .strip()
        )

        if not content:
            raise RuntimeError(
                "Qwen 구조화 분석 응답이 비어 있습니다."
            )

        print(
            "[QWEN] 구조화 분석 응답:",
            repr(content),
        )

        fields = {}

        valid_keys = {
            "CATEGORY",
            "SENTIMENT",
            "KEYWORDS",
            "ISSUES",
            "FOLLOW_UP_REQUIRED",
            "FOLLOW_UP_REASON",
        }

        for line in content.splitlines():
            line = line.strip()

            if not line or "=" not in line:
                continue

            key, value = line.split("=", 1)

            key = key.strip().upper()
            value = value.strip()

            if key in valid_keys:
                fields[key] = value

        return {
            "category": fields.get(
                "CATEGORY",
                ""
            ),
            "sentiment": fields.get(
                "SENTIMENT",
                ""
            ),
            "keywords": [
                item.strip()
                for item in fields.get(
                    "KEYWORDS",
                    ""
                ).split("|")
                if item.strip()
            ],
            "issues": [
                item.strip()
                for item in fields.get(
                    "ISSUES",
                    ""
                ).split("|")
                if item.strip()
            ],
            "follow_up_required": (
                fields.get(
                    "FOLLOW_UP_REQUIRED",
                    "false"
                ).lower() == "true"
            ),
            "follow_up_reason": fields.get(
                "FOLLOW_UP_REASON",
                ""
            ),
        }



    # ============================================================
    # 상담 품질 평가
    # ============================================================
    def evaluate_consultation(self, transcript: str, dialogue: list) -> dict:
        """설정된 평가 규칙에 따라 상담 품질을 평가한다."""
        dialogue_text = self.build_dialogue_text(dialogue)

        prompt_rules = []
        lookup = {}
        for item in EVALUATION_RULES:
            code = str(item.get("code", "")).strip()
            max_score = int(item.get("max_score", 0))
            rules = {}
            prompt_item = {
                "item_code": code,
                "item_name": item.get("name", ""),
                "max_score": max_score,
                "rules": [],
            }
            for rule in item.get("rules", []):
                rule_code = str(rule.get("code", "")).strip()
                if not rule_code:
                    continue
                data = {
                    "description": str(rule.get("description", "")).strip(),
                    "deduction": int(rule.get("deduction", 1)),
                }
                rules[rule_code] = data
                prompt_item["rules"].append({
                    "rule_code": rule_code,
                    **data,
                })
            lookup[code] = {
                "name": item.get("name", ""),
                "max_score": max_score,
                "rules": rules,
            }
            prompt_rules.append(prompt_item)

        system_prompt = """
당신은 한우물 고객상담 품질평가 AI입니다.

기본 평가항목은 각 max_score에서 시작합니다.
제공된 감점 규칙 중 상담에서 명확하게 확인되는 문제만 violations에 넣으세요.
설정에 없는 감점 사유를 새로 만들지 마세요.
같은 rule_code는 같은 항목에서 한 번만 적용하세요.
애매하거나 추측이 필요하면 감점하지 마세요.
STT 오류, 화자분리 오류, 녹음 품질 문제 가능성이 있으면 감점하지 마세요.
감점에는 구체적인 reason과 가능한 경우 실제 발화 evidence를 제시하세요.

음성 항목은 현재 원본 음성을 직접 듣는 평가가 아니므로 추측하지 마세요.
고객 말을 반복적으로 끊는 등 현재 대화 자료로 명확한 경우만 판단하세요.
빠른 말투, 느린 말투, 강한 어조, 단조로운 응대가 자료만으로 확실하지 않으면 감점하지 마세요.

고객 대기, 공감 필요 상황, 필수안내 필요 상황 자체가 없었다면 감점하지 마세요.
특히 필수안내사항은 현재 자료로 무엇이 필수인지 확실하지 않으면 누락으로 판정하지 마세요.

가점 '칭찬/공감표현/불만케어'는 기본 0점입니다.
평범하게 친절하고 정상적인 좋은 상담에는 가점을 주지 마세요.
일반적인 수준을 뚜렷하게 넘어선 특별히 우수한 사례에만 +1~+3점을 부여하세요.
특별한 사례가 아니면 반드시 0점입니다.

상담 성공/실패는 판단하지 마세요.
한국어로 작성하고 JSON 스키마를 정확히 따르세요.
""".strip()

        user_prompt = f"""
[평가 규칙]
{json.dumps(prompt_rules, ensure_ascii=False, indent=2)}

[가점 규칙]
{json.dumps(BONUS_RULE, ensure_ascii=False, indent=2)}

[전체 상담 녹취]
{transcript}

[화자별 상담 대화]
{dialogue_text}
""".strip()

        output_schema = {
            "type": "object",
            "properties": {
                "evaluations": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "item_code": {"type": "string"},
                            "violations": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "rule_code": {"type": "string"},
                                        "reason": {"type": "string"},
                                        "evidence": {"type": "string"},
                                    },
                                    "required": ["rule_code", "reason", "evidence"],
                                },
                            },
                        },
                        "required": ["item_code", "violations"],
                    },
                },
                "bonus": {
                    "type": "object",
                    "properties": {
                        "score": {"type": "integer", "minimum": 0, "maximum": 3},
                        "reason": {"type": "string"},
                        "evidence": {"type": "string"},
                    },
                    "required": ["score", "reason", "evidence"],
                },
            },
            "required": ["evaluations", "bonus"],
        }

        raw = self._request_json(system_prompt, user_prompt, output_schema)
        returned = {}
        for item in raw.get("evaluations", []):
            if not isinstance(item, dict):
                continue
            code = str(item.get("item_code", "")).strip()
            if code in lookup and code not in returned:
                returned[code] = item

        evaluations = []
        base_max = 0
        base_score = 0

        for item in EVALUATION_RULES:
            code = str(item.get("code", "")).strip()
            conf = lookup[code]
            max_score = conf["max_score"]
            base_max += max_score
            used = set()
            deductions = []
            deduction_total = 0

            raw_item = returned.get(code, {})
            for violation in raw_item.get("violations", []):
                if not isinstance(violation, dict):
                    continue
                rule_code = str(violation.get("rule_code", "")).strip()
                if rule_code in used or rule_code not in conf["rules"]:
                    continue

                reason = str(violation.get("reason", "")).strip()
                evidence = str(violation.get("evidence", "")).strip()
                if EVALUATION_POLICY.get("require_reason", True) and not reason:
                    continue

                rule = conf["rules"][rule_code]
                deduction = max(0, int(rule.get("deduction", 1)))
                if not deduction:
                    continue

                used.add(rule_code)
                deduction_total += deduction
                deductions.append({
                    "rule_code": rule_code,
                    "description": rule["description"],
                    "deduction": deduction,
                    "reason": reason,
                    "evidence": evidence,
                })

            score = max(0, max_score - deduction_total)
            base_score += score
            evaluations.append({
                "item_code": code,
                "item_name": conf["name"],
                "max_score": max_score,
                "score": score,
                "deduction_total": max_score - score,
                "deductions": deductions,
            })

        bonus = raw.get("bonus", {})
        if not isinstance(bonus, dict):
            bonus = {}
        try:
            bonus_score = int(bonus.get("score", 0))
        except (TypeError, ValueError):
            bonus_score = 0

        bonus_max = int(BONUS_RULE.get("max_score", 3))
        bonus_score = max(0, min(bonus_score, bonus_max))
        bonus_reason = str(bonus.get("reason", "")).strip()
        bonus_evidence = str(bonus.get("evidence", "")).strip()

        # 우수 사례의 이유/근거가 없으면 가점하지 않는다.
        if bonus_score > 0 and (not bonus_reason or not bonus_evidence):
            bonus_score = 0
            bonus_reason = ""
            bonus_evidence = ""

        return {
            "base_max_score": base_max,
            "base_score": base_score,
            "bonus": {
                "item_code": BONUS_RULE.get("code", ""),
                "item_name": BONUS_RULE.get("name", ""),
                "score": bonus_score,
                "max_score": bonus_max,
                "reason": bonus_reason,
                "evidence": bonus_evidence,
            },
            "total_score": base_score + bonus_score,
            "evaluations": evaluations,
        }


    # ============================================================
    # 화자 역할을 dialogue에 적용
    # ============================================================
    @staticmethod
    def apply_speaker_mapping(
        dialogue: list,
        mapping: dict,
    ) -> list:
        mapped_dialogue = []

        for item in dialogue:
            speaker = str(
                item.get(
                    "speaker",
                    "UNKNOWN",
                )
            )

            mapped_dialogue.append({
                "speaker":
                    speaker,

                "role":
                    mapping.get(
                        speaker,
                        "unknown",
                    ),

                "start":
                    item.get(
                        "start",
                        0,
                    ),

                "end":
                    item.get(
                        "end",
                        0,
                    ),

                "text":
                    item.get(
                        "text",
                        "",
                    ),
            })

        return mapped_dialogue

    # ============================================================
    # dialogue -> Qwen 전달용 텍스트
    # ============================================================
    @staticmethod
    def build_dialogue_text(
        dialogue: list,
    ) -> str:
        lines = []

        for item in dialogue:
            speaker = str(
                item.get(
                    "speaker",
                    "UNKNOWN",
                )
            )

            role = str(
                item.get(
                    "role",
                    "",
                )
            ).strip()

            text = str(
                item.get(
                    "text",
                    "",
                )
            ).strip()

            if not text:
                continue

            if role == "agent":
                lines.append(
                    f"{speaker} (상담원): "
                    f"{text}"
                )

            elif role == "customer":
                lines.append(
                    f"{speaker} (고객): "
                    f"{text}"
                )

            else:
                lines.append(
                    f"{speaker}: {text}"
                )

        return "\n".join(lines)
