import json
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QRectF, QSize
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QCheckBox,
)

from app.api_client import ApiClient
from app.workers import AnalysisWorker


SERVER_URL = "http://192.168.22.228:8000"



class ChatBubble(QWidget):
    """텍스트 길이에 맞는 메신저형 말풍선."""

    def __init__(self, text, role, parent=None):
        super().__init__(parent)
        self.role = role

        self.bubble_color = QColor(
            "#e8f1ff" if role == "agent" else "#ffffff"
        )
        self.border_color = QColor(
            "#c7daf8" if role == "agent" else "#d9dde3"
        )

        self.label = QLabel(text, self)
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.label.setStyleSheet(
            "QLabel {"
            "background: transparent;"
            "font-size: 13px;"
            "color: #222222;"
            "}"
        )

        self.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Minimum,
        )

    def resizeEvent(self, event):
        tail_width = 7
        padding_x = 11
        padding_y = 7

        if self.role == "agent":
            left = padding_x
            right = tail_width + padding_x
        else:
            left = tail_width + padding_x
            right = padding_x

        label_width = max(
            20,
            self.width() - left - right,
        )

        self.label.setFixedWidth(label_width)

        label_height = self.label.heightForWidth(
            label_width
        )

        if label_height < 0:
            label_height = self.label.sizeHint().height()

        self.label.setGeometry(
            left,
            padding_y,
            label_width,
            label_height,
        )

        self.setMinimumHeight(
            label_height + (padding_y * 2)
        )

        super().resizeEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(
            QPainter.RenderHint.Antialiasing
        )

        tail_width = 7

        rect = QRectF(
            0 if self.role == "agent" else tail_width,
            1,
            self.width() - tail_width - 1,
            self.height() - 2,
        )

        path = QPainterPath()
        path.addRoundedRect(
            rect,
            10,
            10,
        )

        # 참고 이미지처럼 모서리에 짧게 붙는 뾰족한 꼬리
        tail = QPainterPath()

        if self.role == "agent":
            tail.moveTo(rect.right() - 3, 8)
            tail.lineTo(self.width() - 1, 13)
            tail.lineTo(rect.right() - 4, 17)
        else:
            tail.moveTo(rect.left() + 3, 8)
            tail.lineTo(1, 13)
            tail.lineTo(rect.left() + 4, 17)

        tail.closeSubpath()
        path.addPath(tail)

        painter.setPen(self.border_color)
        painter.setBrush(self.bubble_color)
        painter.drawPath(path)


class ChatMessage(QWidget):
    """상담원 오른쪽 / 고객 왼쪽, 시간은 말풍선 옆 아래에 표시."""

    def __init__(
        self,
        speaker_text,
        message,
        role,
        parent=None,
    ):
        super().__init__(parent)

        # "상담원 · 00:03" 형태에서 이름/시간 분리
        parts = speaker_text.rsplit(" · ", 1)
        speaker_name = parts[0]
        time_text = parts[1] if len(parts) == 2 else ""

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 2, 4, 8)
        outer.setSpacing(3)

        speaker_label = QLabel(speaker_name)
        speaker_label.setStyleSheet(
            "QLabel {"
            "color:#666666;"
            "font-size:11px;"
            "}"
        )

        bubble = ChatBubble(
            message,
            role,
        )

        # 텍스트가 짧으면 짧게, 길면 최대 360px까지
        font_metrics = bubble.label.fontMetrics()
        natural_width = (
            font_metrics.horizontalAdvance(message)
            + 38
        )

        bubble_width = max(
            58,
            min(360, natural_width),
        )

        bubble.setFixedWidth(bubble_width)

        time_label = QLabel(time_text)
        time_label.setStyleSheet(
            "QLabel {"
            "color:#999999;"
            "font-size:10px;"
            "}"
        )
        time_label.setAlignment(
            Qt.AlignmentFlag.AlignBottom
        )

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        if role == "agent":
            # 상담원은 현재 사용자인 것처럼 오른쪽에 표시
            speaker_label.setAlignment(
                Qt.AlignmentFlag.AlignRight
            )

            row.addStretch(1)
            row.addWidget(
                time_label,
                0,
                Qt.AlignmentFlag.AlignBottom,
            )
            row.addWidget(
                bubble,
                0,
                Qt.AlignmentFlag.AlignBottom,
            )

        else:
            # 고객은 상대방이므로 왼쪽에 표시
            speaker_label.setAlignment(
                Qt.AlignmentFlag.AlignLeft
            )

            row.addWidget(
                bubble,
                0,
                Qt.AlignmentFlag.AlignBottom,
            )
            row.addWidget(
                time_label,
                0,
                Qt.AlignmentFlag.AlignBottom,
            )
            row.addStretch(1)

        outer.addWidget(speaker_label)
        outer.addLayout(row)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        self.api_client = ApiClient(SERVER_URL)

        # 선택된 실제 로컬 파일 경로
        self.selected_files = []

        # customer_key -> table row
        self.customer_rows = {}

        self.analysis_worker = None

        self.setWindowTitle("STT AI 상담분석")
        self.resize(1400, 850)

        self.create_ui()

        # 서버 처리 상태를 2초마다 확인
        self.status_timer = QTimer(self)
        self.status_timer.setInterval(2000)
        self.status_timer.timeout.connect(
            self.refresh_status
        )

        # 프로그램 재실행 시 이 PC(client_key)의 서버 작업 목록을 복원한다.
        QTimer.singleShot(
            0,
            self.restore_server_files,
        )

    def create_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        main_layout = QVBoxLayout(
            central_widget
        )
        main_layout.setContentsMargins(
            20,
            20,
            20,
            20,
        )
        main_layout.setSpacing(12)

        # --------------------------------------------------
        # 제목
        # --------------------------------------------------
        title = QLabel("STT AI 상담분석")
        title.setStyleSheet(
            "font-size: 24px;"
            "font-weight: bold;"
        )

        description = QLabel(
            "상담 음성파일을 업로드하여 "
            "STT 및 AI 분석을 진행합니다."
        )

        main_layout.addWidget(title)
        main_layout.addWidget(description)

        # --------------------------------------------------
        # 상단 버튼
        # --------------------------------------------------
        button_layout = QHBoxLayout()

        self.select_button = QPushButton(
            "음성파일 선택"
        )
        self.select_button.setMinimumHeight(36)
        self.select_button.clicked.connect(
            self.select_files
        )

        self.delete_button = QPushButton(
            "선택 삭제"
        )
        self.delete_button.setMinimumHeight(36)
        self.delete_button.setEnabled(False)
        self.delete_button.clicked.connect(
            self.delete_selected_files
        )

        self.analysis_button = QPushButton(
            "분석 시작"
        )
        self.analysis_button.setMinimumHeight(36)
        self.analysis_button.setEnabled(False)
        self.analysis_button.clicked.connect(
            self.start_analysis
        )

        button_layout.addWidget(
            self.select_button
        )

        button_layout.addWidget(
            self.delete_button
        )

        button_layout.addWidget(
            self.analysis_button
        )

        button_layout.addStretch()

        self.file_count_label = QLabel(
            "선택된 파일: 0개"
        )

        button_layout.addWidget(
            self.file_count_label
        )

        main_layout.addLayout(
            button_layout
        )

        # --------------------------------------------------
        # 파일 목록
        # --------------------------------------------------
        self.table = QTableWidget()
        self.table.setColumnCount(7)

        self.table.setHorizontalHeaderLabels([
            "",
            "파일명",
            "업로드",
            "STT",
            "AI 분석",
            "상태",
            "작업",
        ])

        self.select_all_checkbox = QCheckBox()
        self.select_all_checkbox.setToolTip("전체 선택 / 전체 해제")
        self.select_all_checkbox.setFixedSize(24, 24)
        self.select_all_checkbox.stateChanged.connect(
            self.toggle_all_checkboxes
        )

        self.table.horizontalHeader().setMinimumHeight(32)

        # 행 단위 선택
        self.table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )

        # Ctrl + 클릭 복수 선택
        self.table.setSelectionMode(
            QTableWidget.SelectionMode.ExtendedSelection
        )

        self.table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )

        header = self.table.horizontalHeader()

        header.setSectionResizeMode(
            0,
            QHeaderView.ResizeMode.Fixed,
        )
        self.table.setColumnWidth(0, 42)

        header.setSectionResizeMode(
            1,
            QHeaderView.ResizeMode.Stretch,
        )

        for column in range(2, 7):
            header.setSectionResizeMode(
                column,
                QHeaderView.ResizeMode.ResizeToContents,
            )

        self.table.itemSelectionChanged.connect(
            self.on_row_selected
        )

        # 첫 번째 헤더의 "선택" 자리에 전체 선택 체크박스를 배치
        self.select_all_checkbox.setParent(
            self.table.horizontalHeader()
        )
        self.select_all_checkbox.show()
        QTimer.singleShot(
            0,
            self.position_select_all_checkbox
        )
        self.table.horizontalHeader().sectionResized.connect(
            lambda *args: self.position_select_all_checkbox()
        )

        # 파일 목록은 기본적으로 약 5줄 높이로 시작한다.
        # 아래 경계선을 드래그하면 파일 목록과 분석 결과 높이가 서로 조절된다.
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setMinimumHeight(90)
        self.table.setMaximumHeight(16777215)

        # --------------------------------------------------
        # 결과 영역
        # --------------------------------------------------
        result_widget = QWidget()

        result_layout = QVBoxLayout(
            result_widget
        )

        result_layout.setContentsMargins(
            0,
            0,
            0,
            0,
        )

        result_title = QLabel(
            "분석 결과"
        )

        result_title.setStyleSheet(
            "font-size: 17px;"
            "font-weight: bold;"
        )

        self.result_customer_label = QLabel(
            "완료된 파일을 선택하면 "
            "분석 결과가 표시됩니다."
        )

        # 분석 결과 제목 영역은 고정 높이
        result_title.setFixedHeight(24)
        self.result_customer_label.setFixedHeight(22)

        self.transcript_text = QTextEdit()
        self.transcript_text.setReadOnly(True)
        self.transcript_text.setPlaceholderText(
            "STT 원문"
        )

        self.analysis_text = QTextEdit()
        self.analysis_text.setReadOnly(True)
        self.analysis_text.setPlaceholderText(
            "AI 분석"
        )

        # 기존 결과 영역 오른쪽에 추가되는 상담 대화 패널
        self.chat_scroll = QScrollArea()
        self.chat_scroll.setWidgetResizable(True)
        self.chat_scroll.setStyleSheet(
            "QScrollArea { background:#f7f8fa; border:1px solid #d9dde3; border-radius:6px; }"
        )

        self.chat_container = QWidget()
        self.chat_container.setStyleSheet("background:#f7f8fa;")
        self.chat_layout = QVBoxLayout(self.chat_container)
        self.chat_layout.setContentsMargins(12, 12, 12, 12)
        self.chat_layout.setSpacing(2)

        self.chat_title = QLabel("상담 대화")
        self.chat_title.setStyleSheet(
            "font-size:17px; font-weight:700; color:#222222; padding-bottom:8px;"
        )
        self.chat_layout.addWidget(self.chat_title)
        self.chat_layout.addStretch(1)
        self.chat_scroll.setWidget(self.chat_container)

        # STT 원문 / AI 분석은 기존처럼 좌우 배치
        result_splitter = QSplitter(
            Qt.Orientation.Horizontal
        )

        result_splitter.addWidget(
            self.transcript_text
        )

        result_splitter.addWidget(
            self.analysis_text
        )

        result_splitter.setSizes([
            400,
            400,
        ])

        result_layout.addWidget(
            result_title
        )

        result_layout.addWidget(
            self.result_customer_label
        )

        result_layout.addWidget(
            result_splitter
        )

        # 파일 목록 / 분석 결과 영역은 세로 splitter로 구성한다.
        # 파일 목록 아래 경계선을 드래그하면:
        # - 파일 영역이 작아질수록 STT 원문 + AI 분석 영역이 커지고
        # - 파일 영역이 커질수록 분석 결과 영역이 작아진다.
        main_splitter = QSplitter(
            Qt.Orientation.Vertical
        )
        main_splitter.setChildrenCollapsible(False)
        main_splitter.setHandleWidth(6)

        main_splitter.addWidget(
            self.table
        )
        main_splitter.addWidget(
            result_widget
        )

        # 최초 화면에서는 파일 목록이 약 5줄 보이도록 시작한다.
        main_splitter.setSizes([
            185,
            500,
        ])

        # --------------------------------------------------
        # 좌측: 파일 목록 + 기존 분석 결과
        # 우측: 세로로 길게 사용하는 상담 대화
        # --------------------------------------------------
        content_splitter = QSplitter(
            Qt.Orientation.Horizontal
        )

        content_splitter.addWidget(
            main_splitter
        )

        content_splitter.addWidget(
            self.chat_scroll
        )

        # 파일 선택/결과 영역의 가로폭을 줄이고
        # 오른쪽 채팅 영역을 넉넉하게 확보
        content_splitter.setSizes([
            720,
            480,
        ])

        content_splitter.setStretchFactor(
            0,
            3,
        )
        content_splitter.setStretchFactor(
            1,
            2,
        )

        main_layout.addWidget(
            content_splitter,
            1,
        )

        # --------------------------------------------------
        # 전체 진행률
        # --------------------------------------------------
        progress_layout = QHBoxLayout()

        progress_layout.addWidget(
            QLabel("전체 진행률")
        )

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(
            0,
            100,
        )
        self.progress_bar.setValue(0)

        progress_layout.addWidget(
            self.progress_bar,
            1,
        )

        main_layout.addLayout(
            progress_layout
        )

        # 하단 상태 메시지
        self.status_label = QLabel(
            "대기 중"
        )

        main_layout.addWidget(
            self.status_label
        )

    # ======================================================
    # 프로그램 시작 시 서버 작업 목록 복원
    # ======================================================
    def restore_server_files(self):
        try:
            result = self.api_client.get_all_status()
        except Exception as error:
            self.status_label.setText(
                f"서버 상태 조회 실패: {error}"
            )
            return

        items = result.get("items", [])

        if not isinstance(items, list) or not items:
            return

        # 서버에 남아 있는 이 PC의 작업만 화면에 복원한다.
        self.selected_files = []
        self.customer_rows = {}

        self.table.clearContents()
        self.table.setRowCount(len(items))

        has_processing = False

        for row, status in enumerate(items):
            customer_key = str(
                status.get("customer_key", "")
            ).strip()

            filename = str(
                status.get("filename", "")
            ).strip()

            if not filename:
                filename = (
                    f"{customer_key}.mp3"
                    if customer_key
                    else "알 수 없는 파일"
                )

            if not customer_key:
                customer_key = Path(filename).stem

            # 복원된 항목은 로컬 파일 경로가 없으므로 파일명을 보관한다.
            # 서버 작업의 customer_key 매핑은 별도로 유지한다.
            self.selected_files.append(filename)
            self.customer_rows[customer_key] = row

            checkbox = QCheckBox()
            checkbox.setProperty(
                "customer_key",
                customer_key,
            )
            checkbox.setChecked(True)
            checkbox.stateChanged.connect(
                self.on_row_checkbox_changed
            )

            checkbox_container = QWidget()
            checkbox_layout = QHBoxLayout(
                checkbox_container
            )
            checkbox_layout.setContentsMargins(
                0, 0, 0, 0
            )
            checkbox_layout.setAlignment(
                Qt.AlignmentFlag.AlignCenter
            )
            checkbox_layout.addWidget(checkbox)

            self.table.setCellWidget(
                row,
                0,
                checkbox_container,
            )

            values = [
                filename,
                "완료",
                "대기",
                "대기",
                "처리 대기",
            ]

            for offset, value in enumerate(values):
                column = offset + 1
                item = QTableWidgetItem(value)

                if column > 1:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignCenter
                    )

                self.table.setItem(
                    row,
                    column,
                    item,
                )

            self.set_retry_button(
                row,
                customer_key,
                False,
            )

            status_code = str(
                status.get("status", "")
            ).strip()

            self.apply_status(
                row,
                status_code,
            )

            if status_code not in (
                "COMPLETED",
                "FAILED",
            ):
                has_processing = True

        file_count = len(items)

        self.file_count_label.setText(
            f"선택된 파일: {file_count}개"
        )

        self.select_all_checkbox.blockSignals(True)
        self.select_all_checkbox.setChecked(
            file_count > 0
        )
        self.select_all_checkbox.blockSignals(False)

        self.update_delete_button_state()
        self.update_progress()

        # WAITING/처리 중인 작업이 있으면 계속 서버 상태를 조회한다.
        if has_processing:
            self.status_timer.start()
            self.analysis_button.setEnabled(False)
            self.status_label.setText(
                "서버에서 진행 중인 작업을 복원했습니다."
            )
        else:
            self.analysis_button.setEnabled(False)
            self.status_label.setText(
                f"이 PC의 기존 작업 {file_count}개를 복원했습니다."
            )

    # ======================================================
    # 음성파일 선택
    # ======================================================
    def select_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "상담 음성파일 선택",
            "",
            (
                "Audio Files "
                "(*.mp3 *.wav *.m4a *.flac *.ogg *.aac)"
            ),
        )

        if not files:
            return

        # 현재 선택 목록을 새 선택 목록으로 교체
        self.selected_files = files

        self.customer_rows = {}

        self.table.clearContents()
        self.table.setRowCount(
            len(files)
        )

        for row, file_path in enumerate(files):
            path = Path(file_path)

            customer_key = path.stem

            self.customer_rows[
                customer_key
            ] = row

            checkbox = QCheckBox()
            checkbox.setProperty("customer_key", customer_key)
            checkbox.setChecked(True)
            checkbox.stateChanged.connect(
                self.on_row_checkbox_changed
            )

            checkbox_container = QWidget()
            checkbox_layout = QHBoxLayout(
                checkbox_container
            )
            checkbox_layout.setContentsMargins(
                0, 0, 0, 0
            )
            checkbox_layout.setAlignment(
                Qt.AlignmentFlag.AlignCenter
            )
            checkbox_layout.addWidget(checkbox)

            self.table.setCellWidget(
                row, 0, checkbox_container
            )

            values = [
                path.name,
                "대기",
                "대기",
                "대기",
                "업로드 대기",
            ]

            for offset, value in enumerate(values):
                column = offset + 1
                item = QTableWidgetItem(value)

                if column > 1:
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignCenter
                    )

                self.table.setItem(
                    row,
                    column,
                    item,
                )

            self.set_retry_button(
                row,
                customer_key,
                False,
            )

        self.file_count_label.setText(
            f"선택된 파일: {len(files)}개"
        )

        self.progress_bar.setValue(0)

        self.analysis_button.setEnabled(
            True
        )

        self.select_all_checkbox.blockSignals(True)
        self.select_all_checkbox.setChecked(True)
        self.select_all_checkbox.blockSignals(False)

        self.update_delete_button_state()

        self.clear_result()

        self.status_label.setText(
            "분석할 파일을 확인한 후 "
            "'분석 시작'을 눌러주세요."
        )

    # ======================================================
    # 선택 파일 삭제
    # ======================================================
    def position_select_all_checkbox(self):
        header = self.table.horizontalHeader()
        section_x = header.sectionViewportPosition(0)
        section_width = header.sectionSize(0)

        widget_width = self.select_all_checkbox.width()
        widget_height = self.select_all_checkbox.height()

        x = section_x + (
            section_width - widget_width
        ) // 2
        y = (
            header.height() - widget_height
        ) // 2

        self.select_all_checkbox.move(x, y)

    def toggle_all_checkboxes(self, state):
        checked = (
            state == Qt.CheckState.Checked.value
        )

        for row in range(self.table.rowCount()):
            container = self.table.cellWidget(row, 0)

            if container is None:
                continue

            checkbox = container.findChild(QCheckBox)

            if checkbox is None:
                continue

            checkbox.blockSignals(True)
            checkbox.setChecked(checked)
            checkbox.blockSignals(False)

        self.update_delete_button_state()

    def on_row_checkbox_changed(self):
        checkboxes = []

        for row in range(self.table.rowCount()):
            container = self.table.cellWidget(row, 0)

            if container is None:
                continue

            checkbox = container.findChild(QCheckBox)

            if checkbox is not None:
                checkboxes.append(checkbox)

        all_checked = bool(checkboxes) and all(
            checkbox.isChecked()
            for checkbox in checkboxes
        )

        self.select_all_checkbox.blockSignals(True)
        self.select_all_checkbox.setChecked(all_checked)
        self.select_all_checkbox.blockSignals(False)

        self.update_delete_button_state()

    def delete_selected_files(self):
        rows = self.get_checked_rows()

        if not rows:
            return

        answer = QMessageBox.question(
            self,
            "선택 삭제",
            f"선택한 {len(rows)}개 파일을 삭제하시겠습니까?",
            QMessageBox.StandardButton.Yes
            | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )

        if answer != QMessageBox.StandardButton.Yes:
            return

        failed_messages = []

        for row in sorted(rows, reverse=True):
            filename_item = self.table.item(row, 1)

            if filename_item is None:
                continue

            filename = filename_item.text()
            customer_key = Path(filename).stem
            status_item = self.table.item(row, 5)
            status_text = (
                status_item.text()
                if status_item is not None
                else ""
            )

            # 아직 서버에 올리지 않은 로컬 선택 파일은
            # 서버 API 호출 없이 목록에서만 제거한다.
            if status_text == "업로드 대기":
                self.table.removeRow(row)
                if 0 <= row < len(self.selected_files):
                    del self.selected_files[row]
                continue

            try:
                self.api_client.delete_files(
                    [customer_key]
                )
            except Exception as error:
                failed_messages.append(
                    f"{filename}: {error}"
                )
                continue

            self.table.removeRow(row)
            if 0 <= row < len(self.selected_files):
                del self.selected_files[row]

        self.rebuild_customer_rows()
        self.on_row_checkbox_changed()

        file_count = len(self.selected_files)
        self.file_count_label.setText(
            f"선택된 파일: {file_count}개"
        )
        self.update_delete_button_state()
        self.clear_result()

        if file_count == 0:
            self.analysis_button.setEnabled(False)
            self.progress_bar.setValue(0)
            self.status_label.setText("대기 중")
        else:
            self.status_label.setText(
                f"파일 {file_count}개가 목록에 있습니다."
            )

        if failed_messages:
            QMessageBox.warning(
                self,
                "삭제 실패",
                "\n".join(failed_messages),
            )

    def get_checked_rows(self):
        rows = []

        for row in range(self.table.rowCount()):
            container = self.table.cellWidget(row, 0)

            if container is None:
                continue

            checkbox = container.findChild(QCheckBox)

            if (
                checkbox is not None
                and checkbox.isChecked()
            ):
                rows.append(row)

        return rows

    def update_delete_button_state(self):
        self.delete_button.setEnabled(
            bool(self.get_checked_rows())
        )

    # ======================================================
    # customer_key -> row 재생성
    # ======================================================
    def rebuild_customer_rows(self):
        self.customer_rows = {}

        for row, file_path in enumerate(
            self.selected_files
        ):
            customer_key = Path(
                file_path
            ).stem

            self.customer_rows[
                customer_key
            ] = row

    # ======================================================
    # 분석 시작
    # ======================================================
    def start_analysis(self):
        if not self.selected_files:
            return

        # 처리 중에는 목록 변경 금지
        self.analysis_button.setEnabled(
            False
        )

        self.select_button.setEnabled(
            False
        )

        self.delete_button.setEnabled(
            False
        )

        self.table.clearSelection()

        self.progress_bar.setValue(0)

        for row in range(
            self.table.rowCount()
        ):
            self.set_table_text(
                row,
                2,
                "업로드 중",
            )

            self.set_table_text(
                row,
                3,
                "대기",
            )

            self.set_table_text(
                row,
                4,
                "대기",
            )

            self.set_table_text(
                row,
                5,
                "업로드 중",
            )

        # 업로드와 분석 요청은
        # 별도 QThread에서 처리
        self.analysis_worker = AnalysisWorker(
            self.api_client,
            self.selected_files.copy(),
        )

        self.analysis_worker.status_message.connect(
            self.status_label.setText
        )

        self.analysis_worker.success.connect(
            self.on_analysis_started
        )

        self.analysis_worker.error.connect(
            self.on_analysis_error
        )

        self.analysis_worker.finished.connect(
            self.on_worker_finished
        )

        self.analysis_worker.start()

    # ======================================================
    # 업로드 + 분석 요청 성공
    # ======================================================
    def on_analysis_started(
        self,
        result,
    ):
        for row in range(
            self.table.rowCount()
        ):
            self.set_table_text(
                row,
                2,
                "완료",
            )

            self.set_table_text(
                row,
                5,
                "처리 대기",
            )

        self.status_label.setText(
            "서버에서 상담 분석을 "
            "진행하고 있습니다."
        )

        # 서버 상태 조회 시작
        self.status_timer.start()

    # ======================================================
    # 업로드/분석 요청 오류
    # ======================================================
    def on_analysis_error(
        self,
        message,
    ):
        self.status_timer.stop()

        self.analysis_button.setEnabled(
            True
        )

        self.select_button.setEnabled(
            True
        )

        self.status_label.setText(
            "처리 중 오류가 발생했습니다."
        )

        QMessageBox.critical(
            self,
            "오류",
            message,
        )

    # ======================================================
    # QThread 종료
    # ======================================================
    def on_worker_finished(self):
        self.analysis_worker = None

    # ======================================================
    # 서버 상태 자동 조회
    # ======================================================
    def refresh_status(self):
        try:
            result = (
                self.api_client
                .get_all_status()
            )

        except Exception as error:
            self.status_label.setText(
                f"상태 조회 실패: {error}"
            )
            return

        items = result.get(
            "items",
            [],
        )

        for status in items:
            customer_key = str(
                status.get(
                    "customer_key",
                    "",
                )
            )

            # 현재 화면에서 처리 중인
            # 고객키만 반영
            if (
                customer_key
                not in self.customer_rows
            ):
                continue

            row = self.customer_rows[
                customer_key
            ]

            status_code = status.get(
                "status",
                "",
            )

            self.apply_status(
                row,
                status_code,
            )

        self.update_progress()

    # ======================================================
    # 서버 상태 -> 화면 상태 변환
    # ======================================================
    def apply_status(
        self,
        row,
        status_code,
    ):
        if status_code == "WAITING":
            self.set_table_text(row, 2, "완료")
            self.set_table_text(row, 3, "대기")
            self.set_table_text(row, 4, "대기")
            self.set_table_text(row, 5, "처리 대기")
            self.set_retry_button(
                row,
                Path(self.table.item(row, 1).text()).stem,
                False,
            )

        elif status_code == "STT_PROCESSING":
            self.set_table_text(
                row,
                2,
                "완료",
            )

            self.set_table_text(
                row,
                3,
                "처리 중",
            )

            self.set_table_text(
                row,
                4,
                "대기",
            )

            self.set_table_text(
                row,
                5,
                "STT 처리 중",
            )

        elif status_code == "STT_DONE":
            self.set_table_text(
                row,
                2,
                "완료",
            )

            self.set_table_text(
                row,
                3,
                "완료",
            )

            self.set_table_text(
                row,
                4,
                "대기",
            )

            self.set_table_text(
                row,
                5,
                "AI 분석 대기",
            )

        elif status_code in (
            "DIARIZATION_PROCESSING",
            "DIARIZATION_DONE",
        ):
            self.set_table_text(row, 2, "완료")
            self.set_table_text(row, 3, "완료")
            self.set_table_text(row, 4, "대기")

            if status_code == "DIARIZATION_PROCESSING":
                self.set_table_text(
                    row,
                    5,
                    "화자 분리 중",
                )
            else:
                self.set_table_text(
                    row,
                    5,
                    "AI 분석 대기",
                )

        elif status_code == "LLM_PROCESSING":
            self.set_table_text(
                row,
                2,
                "완료",
            )

            self.set_table_text(
                row,
                3,
                "완료",
            )

            self.set_table_text(
                row,
                4,
                "처리 중",
            )

            self.set_table_text(
                row,
                5,
                "AI 분석 중",
            )

        elif status_code == "COMPLETED":
            self.set_table_text(row, 2, "완료")
            self.set_table_text(row, 3, "완료")
            self.set_table_text(row, 4, "완료")
            self.set_table_text(
                row,
                5,
                "완료",
                "#16a34a",
            )

            filename_item = self.table.item(row, 1)
            if filename_item is not None:
                self.set_retry_button(
                    row,
                    Path(filename_item.text()).stem,
                    True,
                )

        elif status_code == "FAILED":
            self.set_table_text(row, 5, "실패")

            filename_item = self.table.item(row, 1)
            if filename_item is not None:
                self.set_retry_button(
                    row,
                    Path(filename_item.text()).stem,
                    True,
                )

    def set_retry_button(
        self,
        row,
        customer_key,
        enabled,
    ):
        if not enabled:
            self.table.removeCellWidget(row, 6)
            return

        button = QPushButton("▶")
        button.setFixedSize(34, 26)
        button.setToolTip("재실행")
        button.setStyleSheet(
            "QPushButton { font-size:14px; padding:0px; }"
        )
        button.clicked.connect(
            lambda checked=False, key=customer_key:
            self.retry_analysis(key)
        )

        self.table.setCellWidget(
            row,
            6,
            button,
        )

    def retry_analysis(self, customer_key):
        try:
            result = self.api_client.retry_analysis(
                customer_key
            )
        except Exception as error:
            QMessageBox.critical(
                self,
                "재실행 오류",
                str(error),
            )
            return

        row = self.customer_rows.get(customer_key)

        if row is not None:
            self.set_table_text(row, 2, "완료")
            self.set_table_text(row, 3, "대기")
            self.set_table_text(row, 4, "대기")
            self.set_table_text(row, 5, "처리 대기")
            self.set_retry_button(
                row,
                customer_key,
                False,
            )

        self.clear_result()
        self.status_label.setText(
            f"{customer_key} 재분석을 시작했습니다."
        )
        self.status_timer.start()

    # ======================================================
    # 전체 진행률 계산
    # ======================================================
    def update_progress(self):
        total = self.table.rowCount()

        if total == 0:
            self.progress_bar.setValue(
                0
            )
            return

        completed = 0

        for row in range(total):
            item = self.table.item(
                row,
                5,
            )

            if (
                item
                and item.text()
                in ("완료", "실패")
            ):
                completed += 1

        progress = int(
            completed
            / total
            * 100
        )

        self.progress_bar.setValue(
            progress
        )

        # 모든 파일 처리 완료
        if completed == total:
            self.status_timer.stop()

            self.status_label.setText(
                "전체 분석이 완료되었습니다."
            )

            self.analysis_button.setEnabled(
                True
            )

            self.select_button.setEnabled(
                True
            )

    # ======================================================
    # 테이블 행 선택
    # ======================================================
    def on_row_selected(self):
        selected = (
            self.table.selectedItems()
        )

        # 실제 분석이 진행 중인지 확인
        processing = (
            self.status_timer.isActive()
            or (
                self.analysis_worker
                is not None
            )
        )

        self.update_delete_button_state()

        if not selected:
            return

        # 복수 선택이면 결과조회하지 않음
        selected_rows = {
            item.row()
            for item in selected
        }

        if len(selected_rows) != 1:
            self.clear_result()
            return

        row = next(
            iter(selected_rows)
        )

        status_item = self.table.item(
            row,
            5,
        )

        # 완료된 파일만 결과조회
        if (
            status_item is None
            or status_item.text()
            != "완료"
        ):
            self.clear_result()
            return

        filename_item = self.table.item(
            row,
            1,
        )

        if filename_item is None:
            return

        filename = filename_item.text()

        customer_key = Path(
            filename
        ).stem

        try:
            result = (
                self.api_client
                .get_result(
                    customer_key
                )
            )

        except Exception as error:
            self.result_customer_label.setText(
                f"결과 조회 실패: {error}"
            )
            return

        self.result_customer_label.setText(
            f"고객키: {customer_key}"
        )

        self.transcript_text.setPlainText(
            result.get(
                "transcript",
                "",
            )
        )

        analysis = result.get(
            "analysis",
            {},
        )

        # analysis가 dict/list면
        # 보기 좋은 JSON 형태로 표시
        if isinstance(
            analysis,
            (dict, list),
        ):
            analysis_text = json.dumps(
                analysis,
                ensure_ascii=False,
                indent=2,
            )
        else:
            analysis_text = str(
                analysis
            )

        self.analysis_text.setPlainText(
            analysis_text
        )

        # 서버 결과의 dialogue를 오른쪽 채팅 패널에 표시
        self.render_chat(
            result.get("dialogue", [])
        )

    # ======================================================
    # 상담 대화 채팅 표시
    # ======================================================
    def render_chat(self, dialogue):
        self.clear_chat_messages()

        if not isinstance(dialogue, list) or not dialogue:
            empty_label = QLabel("표시할 상담 대화가 없습니다.")
            empty_label.setStyleSheet("color:#777777; padding:12px 4px;")
            self.chat_layout.insertWidget(self.chat_layout.count() - 1, empty_label)
            return

        for item in dialogue:
            if not isinstance(item, dict):
                continue

            role = str(item.get("role", "unknown")).strip()
            message = str(item.get("text", "")).strip()
            if not message:
                continue

            try:
                start_seconds = float(item.get("start", 0))
            except (TypeError, ValueError):
                start_seconds = 0

            minutes = int(start_seconds // 60)
            seconds = int(start_seconds % 60)
            time_text = f"{minutes:02d}:{seconds:02d}"

            if role == "agent":
                speaker_text = f"상담원 · {time_text}"
                bubble_role = "agent"
            elif role == "customer":
                speaker_text = f"고객 · {time_text}"
                bubble_role = "customer"
            else:
                speaker_text = f"{item.get('speaker', '화자')} · {time_text}"
                bubble_role = "agent"

            message_widget = ChatMessage(
                speaker_text,
                message,
                bubble_role,
            )
            self.chat_layout.insertWidget(
                self.chat_layout.count() - 1,
                message_widget,
            )

        QTimer.singleShot(
            0,
            lambda: self.chat_scroll.verticalScrollBar().setValue(
                self.chat_scroll.verticalScrollBar().minimum()
            ),
        )

    def clear_chat_messages(self):
        # 제목과 마지막 stretch는 유지하고 대화만 제거
        while self.chat_layout.count() > 2:
            item = self.chat_layout.takeAt(1)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    # ======================================================
    # 결과 영역 초기화
    # ======================================================
    def clear_result(self):
        self.result_customer_label.setText(
            "완료된 파일을 선택하면 "
            "분석 결과가 표시됩니다."
        )

        self.transcript_text.clear()
        self.analysis_text.clear()
        self.clear_chat_messages()

    # ======================================================
    # 테이블 값 변경 공통 함수
    # ======================================================
    def set_table_text(
        self,
        row,
        column,
        text,
        color=None,
    ):
        item = self.table.item(
            row,
            column,
        )

        if item is None:
            item = QTableWidgetItem()

            self.table.setItem(
                row,
                column,
                item,
            )

        item.setText(text)

        if color:
            item.setForeground(QColor(color))
        else:
            item.setForeground(QColor("#222222"))

        if column > 0:
            item.setTextAlignment(
                Qt.AlignmentFlag.AlignCenter
            )

