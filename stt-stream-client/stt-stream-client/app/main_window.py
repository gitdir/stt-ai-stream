from PySide6.QtCore import Qt, QDate, QEvent, Signal, QRect, QTimer
from html import escape
import re
from PySide6.QtWidgets import QTableWidgetItem, QApplication, QTextEdit, QSplitter, QMenu, QLineEdit
from app.workers import AgentLoadWorker, RecordingLoadWorker, RecordingCallsWorker, AnalysisWorker, AnalysisResultWorker
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDateEdit,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QProgressBar,
    QCheckBox,
    QStyle,
    QStyleOptionButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)



class SelectableCellLabel(QLabel):
    """행 선택은 유지하면서 텍스트를 바로 드래그해 복사할 수 있는 셀."""

    def __init__(self, text, table, row, keyword=""):
        super().__init__(table.viewport())
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setText(self.highlight_text(text, keyword))
        self.table = table
        self.row_number = row
        self.setObjectName("selectableCellText")
        self.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse |
            Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.setContentsMargins(0, 0, 0, 0)
        self.setCursor(Qt.CursorShape.IBeamCursor)

    @staticmethod
    def highlight_text(text, keyword):
        """원본은 유지하고 검색어와 일치하는 부분만 빨간색으로 렌더링."""
        if not keyword:
            return escape(text)
        parts = re.split(f"({re.escape(keyword)})", text, flags=re.IGNORECASE)
        return "".join(
            f'<span style="color:#d62828;font-weight:600;">{escape(part)}</span>'
            if index % 2 else escape(part)
            for index, part in enumerate(parts)
        )

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.table.selectRow(self.row_number)
        super().mousePressEvent(event)


def create_chevron_icon():
    """날짜 선택창과 콤보박스에 사용할 얇은 V형 화살표."""
    pixmap = QPixmap(20, 20)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    pen = QPen(QColor("#667085"))
    pen.setWidthF(1.7)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

    painter.setPen(pen)
    painter.drawLine(5, 7, 10, 12)
    painter.drawLine(10, 12, 15, 7)
    painter.end()

    return QIcon(pixmap)


class ModernDateEdit(QDateEdit):
    """기존 QDateEdit 기능을 유지하면서 화살표만 교체."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCalendarPopup(True)

        self.arrow_icon = create_chevron_icon()

    def paintEvent(self, event):
        super().paintEvent(event)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect()
        icon_size = 16
        x = rect.right() - 27
        y = (rect.height() - icon_size) // 2

        self.arrow_icon.paint(
            painter, x, y, icon_size, icon_size
        )
        painter.end()


class ModernComboBox(QComboBox):
    """기존 QComboBox 기능을 유지하면서 화살표만 교체."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.arrow_icon = create_chevron_icon()

    def paintEvent(self, event):
        super().paintEvent(event)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        icon_size = 16
        x = self.rect().right() - 27
        y = (self.height() - icon_size) // 2

        self.arrow_icon.paint(
            painter, x, y, icon_size, icon_size
        )
        painter.end()


class SearchButton(QPushButton):
    def __init__(self, parent=None):
        super().__init__("조회", parent)

        self.setObjectName("searchButton")
        self.setFixedSize(92, 40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        icon = self.style().standardIcon(
            QStyle.StandardPixmap.SP_FileDialogContentsView
        )
        self.setIcon(icon)


class CallsHeader(QHeaderView):
    """첫 번째 헤더에 전체 선택 체크박스를 그린다."""
    select_all_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.check_state = Qt.CheckState.Unchecked
        self.setSectionsClickable(True)

    def checkbox_rect(self):
        x = self.sectionViewportPosition(0)
        return QRect(x + (self.sectionSize(0) - 16) // 2, (self.height() - 16) // 2, 16, 16)

    def paintSection(self, painter, rect, logicalIndex):
        super().paintSection(painter, rect, logicalIndex)
        if logicalIndex == 0:
            option = QStyleOptionButton()
            option.rect = self.checkbox_rect()
            option.state = QStyle.StateFlag.State_Enabled
            if self.check_state == Qt.CheckState.Checked:
                option.state |= QStyle.StateFlag.State_On
            elif self.check_state == Qt.CheckState.PartiallyChecked:
                option.state |= QStyle.StateFlag.State_NoChange
            else:
                option.state |= QStyle.StateFlag.State_Off
            self.style().drawControl(QStyle.ControlElement.CE_CheckBox, option, painter, self)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.logicalIndexAt(event.position().toPoint()) == 0:
            checked = self.check_state != Qt.CheckState.Checked
            self.check_state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
            self.viewport().update()
            self.select_all_changed.emit(checked)
            event.accept()
            return
        super().mousePressEvent(event)

    def update_check_state(self, checkboxes):
        if not checkboxes or not any(cb.isChecked() for cb in checkboxes):
            self.check_state = Qt.CheckState.Unchecked
        elif all(cb.isChecked() for cb in checkboxes):
            self.check_state = Qt.CheckState.Checked
        else:
            self.check_state = Qt.CheckState.PartiallyChecked
        self.viewport().update()


class VisibleCallCheckBox(QCheckBox):
    """전체 선택 후에도 각 행의 체크 테두리와 체크 표시를 유지한다."""

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        x = (self.width() - 16) // 2
        y = (self.height() - 16) // 2
        checked = self.isChecked()
        painter.setPen(QPen(QColor("#1263bd" if checked else "#8995a5"), 1.2))
        painter.setBrush(QColor("#1263bd" if checked else "#ffffff"))
        painter.drawRoundedRect(x, y, 16, 16, 4, 4)
        if checked:
            painter.setPen(QPen(QColor("#ffffff"), 2, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.drawLine(x + 4, y + 8, x + 7, y + 11)
            painter.drawLine(x + 7, y + 11, x + 12, y + 5)
        painter.end()


class CenterLoadingSpinner(QWidget):
    """조회 중 메인 화면 중앙에 표시하는 회전형 로딩 표시."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFixedSize(96, 96)
        self.angle = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.advance)
        self.hide()

    def advance(self):
        self.angle = (self.angle + 30) % 360
        self.update()

    def start(self):
        parent = self.parentWidget()
        if parent is not None:
            self.move((parent.width() - self.width()) // 2, (parent.height() - self.height()) // 2)
        self.raise_()
        self.show()
        self.timer.start(70)

    def stop(self):
        self.timer.stop()
        self.hide()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 235))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 14, 14)
        painter.translate(self.width() / 2, self.height() / 2)
        for index in range(12):
            painter.save()
            painter.rotate(self.angle + index * 30)
            color = QColor("#3575c6")
            color.setAlpha(35 + index * 18)
            painter.setBrush(color)
            painter.drawRoundedRect(-3, -31, 6, 13, 3, 3)
            painter.restore()
        painter.end()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("STT-Stream | 상담분석")
        self.resize(1440, 860)
        self.setMinimumSize(850, 500)

        self.create_ui()
        self.apply_styles()

        # UI 생성 후 상담사 목록 자동 조회
        self.agent_worker = None
        self.recording_worker = None
        self.calls_worker = None
        self.analysis_worker = None
        self.analysis_result_worker = None
        self.analysis_results = {}
        self.active_analysis_record_file = None  # 오른쪽 패널에서 현재 표시하는 녹취 ID
        self.pending_analysis_record_files = set()
        self.analysis_request_failures = []
        self.expanded_indices = set()  # 펼쳐진 메인 녹취의 원본 인덱스
        self.pending_call_keys = []  # 통화 기록 조회는 순차 실행
        self.recording_items = []
        self.detail_cache = {}
        self.selected_calls = {}  # 체크한 통화의 원본 API 데이터
        self.search_start_date = ""
        self.search_end_date = ""
        self.load_agents()

    def create_ui(self):
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)

        main = QVBoxLayout(central)
        main.setContentsMargins(28, 26, 28, 24)
        main.setSpacing(22)

        # 페이지 헤더
        header = QVBoxLayout()
        header.setSpacing(6)

        title = QLabel("상담 녹취 분석")
        title.setObjectName("pageTitle")

        subtitle = QLabel(
            "상담 녹취 내역을 검색하고 AI 분석 결과를 확인합니다."
        )
        subtitle.setObjectName("pageSubtitle")

        header.addWidget(title)
        header.addWidget(subtitle)
        main.addLayout(header)

        # 검색 카드
        search_card = QFrame()
        search_card.setObjectName("searchCard")

        search_outer = QVBoxLayout(search_card)
        search_outer.setContentsMargins(20, 18, 20, 18)
        search_outer.setSpacing(0)

        search_scroll = QScrollArea()
        search_scroll.setObjectName("searchScroll")
        search_scroll.setWidgetResizable(True)
        search_scroll.setFrameShape(QFrame.Shape.NoFrame)
        search_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        search_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        search_scroll.setFixedHeight(66)

        search_content = QWidget()
        search_content.setObjectName("searchContent")

        search_row = QHBoxLayout(search_content)
        search_row.setContentsMargins(0, 0, 0, 0)
        search_row.setSpacing(12)

        # 날짜 기준 (기본값: 등록일)
        self.date_type_combo = ModernComboBox()
        self.date_type_combo.setFixedSize(130, 40)
        self.date_type_combo.addItem("등록일", "reg_date")
        self.date_type_combo.addItem("처리일", "proc_date")
        self.date_type_combo.setCurrentIndex(0)

        search_row.addWidget(
            self.create_field("날짜 기준", self.date_type_combo)
        )

        # 시작일
        self.start_date = ModernDateEdit()
        self.start_date.setDisplayFormat("yyyy.MM.dd")
        self.start_date.setDate(
            QDate.currentDate().addDays(-7)
        )
        self.start_date.setFixedSize(150, 40)

        search_row.addWidget(
            self.create_field("시작일", self.start_date)
        )

        # 종료일
        self.end_date = ModernDateEdit()
        self.end_date.setDisplayFormat("yyyy.MM.dd")
        self.end_date.setDate(QDate.currentDate())
        self.end_date.setFixedSize(150, 40)

        search_row.addWidget(
            self.create_field("종료일", self.end_date)
        )

        # 상담사
        self.agent_combo = ModernComboBox()
        self.agent_combo.setFixedSize(190, 40)
        self.agent_combo.addItem("전체 상담사", "")

        search_row.addWidget(
            self.create_field("상담사", self.agent_combo)
        )

        # 검색어는 다음 API/worker 수정 단계에서 서버 조회 조건으로 전달한다.
        self.keyword_input = QLineEdit()
        self.keyword_input.setObjectName("keywordInput")
        self.keyword_input.setPlaceholderText("고객명, 전화번호, 처리내용 등")
        self.keyword_input.setFixedSize(240, 40)
        self.keyword_input.setClearButtonEnabled(True)
        self.keyword_input.returnPressed.connect(self.search_recordings)
        search_row.addWidget(self.create_field("검색어", self.keyword_input))

        # 조회 버튼
        self.search_button = SearchButton()
        self.search_button.clicked.connect(
            self.search_recordings
        )

        search_row.addWidget(
            self.create_field("", self.search_button)
        )

        # 선택한 통화의 record_file 목록을 DGX로 직접 전송한다.
        self.analyze_button = QPushButton("AI 분석")
        self.analyze_button.setObjectName("analyzeButton")
        self.analyze_button.setFixedSize(104, 40)
        self.analyze_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.analyze_button.clicked.connect(self.request_selected_analysis)
        search_row.addWidget(self.create_field("", self.analyze_button))

        search_row.addStretch()
        search_content.setMinimumWidth(1290)

        search_scroll.setWidget(search_content)
        search_outer.addWidget(search_scroll)

        main.addWidget(search_card)

        # 목록 카드
        list_card = QFrame()
        list_card.setObjectName("listCard")

        list_layout = QVBoxLayout(list_card)
        list_layout.setContentsMargins(20, 20, 20, 16)
        list_layout.setSpacing(16)

        list_header = QHBoxLayout()
        list_header.setSpacing(10)

        list_title = QLabel("녹취 목록")
        list_title.setObjectName("sectionTitle")

        self.count_label = QLabel("0건")
        self.count_label.setObjectName("countBadge")

        list_header.addWidget(list_title)
        list_header.addWidget(self.count_label)
        list_header.addStretch()

        list_layout.addLayout(list_header)

        self.table = QTableWidget()
        self.table.setObjectName("recordingTable")
        # UCID는 API에 포함되지만 목록에는 표시하지 않는다.
        self.recording_columns = [
            ("펼치기", "expand_button", 65),
            ("구분", "dnis", 90),
            ("고객코드", "cu_code", 120),
            ("고객명", "customer_name", 110),
            ("고객전화번호", "ani", 140),
            ("콜백요청시간", "rcv_datetime", 175),
            ("콜백처리시간", "dtime", 175),
            ("콜백상태", "callback_status", 120),
            ("처리내용", "callback_desc", 250),
            ("이관비고", "callback_desc_t", 250),
            ("분배받은 상담원", "agent_assigned", 200),
            ("처리한 상담원", "agent_processed", 200),
            ("이관 상담원", "agent_transferred", 200),
        ]
        self.table.setColumnCount(len(self.recording_columns))
        self.table.setHorizontalHeaderLabels(
            [title for title, _, _ in self.recording_columns]
        )
        self.table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.table.setHorizontalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel
        )

        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.show_table_context_menu)

        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )

        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.horizontalHeader().setFixedHeight(46)

        table_header = self.table.horizontalHeader()

        # 모든 열에 지정 폭을 적용해 가로 스크롤을 제공한다.
        for column, (_, _, width) in enumerate(self.recording_columns):
            table_header.setSectionResizeMode(
                column, QHeaderView.ResizeMode.Fixed
            )
            self.table.setColumnWidth(column, width)

        list_layout.addWidget(self.table, 1)

        self.empty_label = QLabel(
            "조회된 녹취 내역이 없습니다.\n"
            "검색 조건을 설정한 후 조회해 주세요."
        )
        self.empty_label.setObjectName("emptyLabel")
        self.empty_label.setAlignment(
            Qt.AlignmentFlag.AlignCenter
        )
        list_layout.addWidget(self.empty_label)

        # 왼쪽은 녹취 목록, 오른쪽은 분석 패널 3개를 세로로 배치한다.
        self.vertical_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.vertical_splitter.setObjectName("mainHorizontalSplitter")
        self.vertical_splitter.setChildrenCollapsible(False)
        self.vertical_splitter.setHandleWidth(8)
        list_card.setMinimumWidth(300)
        self.vertical_splitter.addWidget(list_card)

        analysis_panel = QWidget()
        analysis_panel.setObjectName("analysisPanel")
        analysis_panel.setMinimumWidth(330)
        analysis_layout = QVBoxLayout(analysis_panel)
        analysis_layout.setContentsMargins(0, 0, 0, 0)
        analysis_layout.setSpacing(10)

        analysis_title = QLabel("분석 결과")
        analysis_title.setObjectName("sectionTitle")
        analysis_layout.addWidget(analysis_title)

        self.analysis_splitter = QSplitter(Qt.Orientation.Vertical)
        self.analysis_splitter.setChildrenCollapsible(False)
        self.analysis_splitter.setHandleWidth(8)

        # 위에서 아래로 상담 대화 → AI 분석 내용 → STT 원문.
        conversation_panel, self.conversation_text = self.create_analysis_text_panel("상담 대화")
        self.analysis_splitter.addWidget(conversation_panel)

        ai_panel, self.ai_text = self.create_analysis_text_panel("AI 분석 내용")
        self.analysis_splitter.addWidget(ai_panel)

        stt_panel, self.stt_text = self.create_analysis_text_panel("STT 원문")
        self.analysis_splitter.addWidget(stt_panel)

        self.analysis_splitter.setSizes([220, 220, 220])
        analysis_layout.addWidget(self.analysis_splitter, 1)
        self.vertical_splitter.addWidget(analysis_panel)
        self.vertical_splitter.setStretchFactor(0, 4)
        self.vertical_splitter.setStretchFactor(1, 1)
        self.vertical_splitter.setSizes([1200, 380])
        main.addWidget(self.vertical_splitter, 1)

        self.status_label = QLabel("준비 완료")
        self.status_label.setObjectName("statusLabel")
        main.addWidget(self.status_label)

        self.search_spinner = CenterLoadingSpinner(central)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "search_spinner") and self.search_spinner.isVisible():
            parent = self.search_spinner.parentWidget()
            self.search_spinner.move((parent.width() - 96) // 2, (parent.height() - 96) // 2)

    def create_analysis_text_panel(self, title):
        panel = QFrame()
        panel.setObjectName("analysisCard")
        panel.setMinimumWidth(100)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 14, 0, 14)
        layout.setSpacing(10)
        heading = QLabel(title)
        heading.setObjectName("analysisHeading")
        layout.addWidget(heading)
        editor = QTextEdit(panel)
        editor.setObjectName("analysisText")
        editor.setReadOnly(True)
        layout.addWidget(editor, 1)
        return panel, editor

    def show_table_context_menu(self, position):
        item = self.table.itemAt(position)
        if item is None:
            return
        menu = QMenu(self.table)
        action = menu.addAction("셀 내용 복사")
        chosen = menu.exec(self.table.viewport().mapToGlobal(position))
        if chosen == action:
            QApplication.clipboard().setText(str(item.data(Qt.ItemDataRole.UserRole) or item.text()))

    def set_conversation(self, messages):
        """추후 분석 API 연동 시 [{role: 'agent'|'customer', text: '...'}] 사용."""
        from html import escape
        parts = []
        for message in messages:
            role = message.get("role", "customer")
            is_agent = role == "agent"
            label = "상담사" if is_agent else "고객"
            color = "#e8f3ff" if is_agent else "#f1f3f6"
            align = "right" if is_agent else "left"
            content = escape(str(message.get("text") or "")).replace("\n", "<br>")
            parts.append(
                f'<div style="text-align:{align};margin:8px 0;">'
                f'<span style="color:#697586;font-size:11px;">{label}</span><br>'
                f'<span style="background:{color};padding:9px 12px;">{content}</span></div>'
            )
        self.conversation_text.setHtml("".join(parts))

    def create_field(self, label_text, widget):
        container = QWidget()
        container.setObjectName("fieldContainer")

        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)

        label = QLabel(label_text or " ")
        label.setObjectName("fieldLabel")

        layout.addWidget(label)
        layout.addWidget(widget)

        return container

    def load_agents(self):
        """ASP API에서 상담사 목록을 화면 중단 없이 불러온다."""
        if self.agent_worker is not None and self.agent_worker.isRunning():
            return

        self.agent_combo.clear()
        self.agent_combo.addItem("상담사 불러오는 중...", "")
        self.agent_combo.setEnabled(False)
        self.status_label.setText("상담사 목록을 불러오는 중...")

        self.agent_worker = AgentLoadWorker(self)
        self.agent_worker.loaded.connect(self.on_agents_loaded)
        self.agent_worker.failed.connect(self.on_agents_failed)
        self.agent_worker.start()

    def on_agents_loaded(self, items):
        self.agent_combo.clear()
        self.agent_combo.addItem("전체 상담사", "")

        for agent in items:
            name = str(agent.get("name") or "").strip()
            coidno = str(agent.get("coidno") or "").strip()
            if name and coidno:
                self.agent_combo.addItem(name, coidno)

        self.agent_combo.setEnabled(True)
        self.status_label.setText(
            f"상담사 {self.agent_combo.count() - 1}명 불러오기 완료"
        )

    def on_agents_failed(self, message):
        self.agent_combo.clear()
        self.agent_combo.addItem("상담사 조회 실패", "")
        self.agent_combo.setEnabled(False)
        self.status_label.setText(f"상담사 목록 조회 실패: {message}")

    def search_recordings(self):
        date_type = self.date_type_combo.currentData()
        start = self.start_date.date().toPython()
        end = self.end_date.date().toPython()
        loginid = self.agent_combo.currentData() or ""
        if start > end:
            QMessageBox.warning(self, "검색 조건 오류", "시작일은 종료일보다 늦을 수 없습니다.")
            return

        if self.recording_worker is not None and self.recording_worker.isRunning():
            return

        if self.calls_worker is not None and self.calls_worker.isRunning():
            self.calls_worker.loaded.disconnect()
            self.calls_worker.failed.disconnect()
        self.pending_call_keys.clear()
        self.pending_keyword = self.keyword_input.text().strip()
        self.search_start_date = start.strftime("%Y-%m-%d")
        self.search_end_date = end.strftime("%Y-%m-%d")
        self.search_button.setEnabled(False)
        self.search_spinner.start()
        self.status_label.setText("녹취 목록 조회 중...")
        self.recording_worker = RecordingLoadWorker(
            date_type, start.strftime("%Y%m%d"), end.strftime("%Y%m%d"), loginid,
            self, keyword=self.pending_keyword
        )
        self.recording_worker.loaded.connect(self.on_recordings_loaded)
        self.recording_worker.failed.connect(self.on_recordings_failed)
        self.recording_worker.finished.connect(self.finish_recording_search)
        self.recording_worker.start()

    def finish_recording_search(self):
        self.search_button.setEnabled(True)
        self.search_spinner.stop()

    @staticmethod
    def format_agent(name, code):
        """상담원 이름과 직원코드를 이름(직원코드) 형식으로 표시한다."""
        name = str(name or "").strip()
        code = str(code or "").strip()
        if name and code:
            return f"{name}({code})"
        return name or code

    def on_recordings_loaded(self, items):
        keyword = getattr(self, "pending_keyword", "")
        self.stt_text.clear()
        self.ai_text.clear()
        self.conversation_text.clear()
        self.expanded_indices.clear()
        self.pending_call_keys.clear()
        self.detail_cache = {}
        self.selected_calls.clear()
        self.recording_items = items
        self.table.setRowCount(0)
        self.table.setRowCount(len(items))
        for row, item in enumerate(items):
            for col, (_, field, _) in enumerate(self.recording_columns):
                if field == "expand_button":
                    button = QPushButton("▸")
                    button.setObjectName("expandButton")
                    button.setFixedSize(30, 28)
                    button.setCursor(Qt.CursorShape.PointingHandCursor)
                    button.clicked.connect(lambda checked=False, idx=row: self.toggle_recording_by_index(idx))
                    self.table.setItem(row, col, QTableWidgetItem(""))
                    holder = QWidget(self.table)
                    holder_layout = QHBoxLayout(holder)
                    holder_layout.setContentsMargins(0, 0, 0, 0)
                    holder_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    holder_layout.addWidget(button)
                    self.table.setCellWidget(row, col, holder)
                    continue
                if field == "agent_assigned":
                    value = self.format_agent(item.get("loginid_r_name"), item.get("loginid_r"))
                elif field == "agent_processed":
                    value = self.format_agent(item.get("loginid_name"), item.get("loginid"))
                elif field == "agent_transferred":
                    value = self.format_agent(item.get("loginid_t_name"), item.get("loginid_t"))
                else:
                    value = item.get(field)
                if field == "callback_status":
                    value = "처리" if str(value or "").strip().upper() == "Y" else "미처리"
                cell_text = "" if value is None else str(value)
                # 셀 텍스트는 QLabel에서만 그린다. 중복 렌더링 방지.
                table_item = QTableWidgetItem("")
                table_item.setData(Qt.ItemDataRole.UserRole, cell_text)
                self.table.setItem(row, col, table_item)
                if col == 1:
                    table_item.setData(Qt.ItemDataRole.UserRole + 2, row)
                cell_label = SelectableCellLabel(cell_text, self.table, row, keyword if field in (
                    "cu_code", "customer_name", "ani", "callback_desc",
                    "callback_desc_t", "agent_assigned", "agent_processed", "agent_transferred"
                ) else "")
                self.table.setCellWidget(row, col, cell_label)
        self.count_label.setText(f"{len(items)}건")
        self.empty_label.setVisible(not items)
        self.table.setVisible(bool(items))
        self.status_label.setText(f"녹취 목록 {len(items)}건 조회 완료")

    def find_recording_row(self, index):
        """펼침 행이 삽입되어도 고정된 원본 인덱스로 메인 행을 찾는다."""
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, 1)
            if cell is not None and cell.data(Qt.ItemDataRole.UserRole + 2) == index:
                return row
        return None

    def toggle_recording_by_index(self, index):
        """각 메인 녹취를 독립적으로 펼치거나 접는다."""
        row = self.find_recording_row(index)
        if row is not None:
            self.toggle_recording_details(row)

    def set_expand_arrow(self, row, expanded):
        holder = self.table.cellWidget(row, 0)
        button = holder.findChild(QPushButton) if holder is not None else None
        if button is not None:
            button.setText("▾" if expanded else "▸")

    def toggle_recording_details(self, row):
        """다른 행은 유지하고 현재 행의 통화 기록만 열고 닫는다."""
        if row < 0 or row >= self.table.rowCount():
            return
        cell = self.table.item(row, 1)
        if cell is None:
            return  # 펼쳐진 통화 기록 행은 메인 행이 아니다.
        index = cell.data(Qt.ItemDataRole.UserRole + 2)
        if not isinstance(index, int) or index >= len(self.recording_items):
            return

        if index in self.expanded_indices:
            self.table.removeRow(row + 1)
            self.expanded_indices.remove(index)
            self.set_expand_arrow(row, False)
            return

        record = self.recording_items[index]
        cid = str(record.get("ani") or "").strip()
        if not cid:
            self.status_label.setText("고객전화번호가 없어 통화 기록을 조회할 수 없습니다.")
            return

        self.table.insertRow(row + 1)
        self.table.setSpan(row + 1, 0, 1, self.table.columnCount())
        self.table.setRowHeight(row + 1, 210)
        self.expanded_indices.add(index)
        self.set_expand_arrow(row, True)
        self.table.selectRow(row)
        self.show_calls_detail(row, None, "통화 기록을 조회하는 중...")
        key = (cid, self.search_start_date, self.search_end_date)
        if key in self.detail_cache:
            self.show_calls_detail(row, self.detail_cache[key])
            return
        if key not in self.pending_call_keys and key != getattr(self, "active_call_key", None):
            self.pending_call_keys.append(key)
        self.start_next_calls_request()

    def start_next_calls_request(self):
        """여러 행을 동시에 열어도 통화 기록 조회를 하나씩 진행한다."""
        if self.calls_worker is not None and self.calls_worker.isRunning():
            return
        if not self.pending_call_keys:
            return
        key = self.pending_call_keys.pop(0)
        self.active_call_key = key
        self.calls_worker = RecordingCallsWorker(*key, self)
        self.calls_worker.loaded.connect(lambda items, k=key: self.on_calls_loaded(k, items))
        self.calls_worker.failed.connect(lambda message, k=key: self.on_calls_failed(k, message))
        self.calls_worker.finished.connect(self.on_calls_request_finished)
        self.calls_worker.start()

    def on_calls_request_finished(self):
        self.active_call_key = None
        self.start_next_calls_request()

    def rows_for_call_key(self, key):
        """같은 CID를 공유하는 메인 행을 포함하여 현재 열린 행을 찾는다."""
        rows = []
        for index in self.expanded_indices:
            row = self.find_recording_row(index)
            if row is None:
                continue
            record = self.recording_items[index]
            current_key = (str(record.get("ani") or "").strip(),
                           self.search_start_date, self.search_end_date)
            if current_key == key:
                rows.append(row)
        return rows

    def on_calls_loaded(self, key, items):
        # 구버전 ASP에서 start_date/rid 필드가 밀리는 오류를 감지한다.
        if items:
            first = items[0]
            start_text = str(first.get("start_date") or "").strip()
            rid_text = str(first.get("rid") or "").strip()
            if not re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}", start_text) or re.match(r"^\d{4}-\d{2}-\d{2}", rid_text):
                self.on_calls_failed(key, "API 응답 필드가 맞지 않습니다. 서버의 통화 기록 ASP 파일을 최신 버전으로 덮어쓰고 IIS 응답을 확인하세요. (start_date/rid 매핑 오류)")
                return
        self.detail_cache[key] = items
        for row in self.rows_for_call_key(key):
            self.show_calls_detail(row, items)

    def on_calls_failed(self, key, message):
        for row in self.rows_for_call_key(key):
            self.show_calls_detail(row, None, "통화 기록 조회 실패: " + message)
        self.status_label.setText("통화 기록 조회 실패: " + message)

    def show_calls_detail(self, parent_row, items, message=""):
        """선택 행 바로 아래에 중첩 테이블을 표시한다."""
        detail_row = parent_row + 1
        container = QWidget()
        container.setStyleSheet("background:#f1f6fc; border:none;")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(8)
        title = QLabel("↳ 통화 기록" + (f" ({len(items)}건)" if items is not None else ""))
        title.setStyleSheet("font-weight:600; color:#334155; font-size:12px;")
        layout.addWidget(title)
        if items is None or not items:
            label = QLabel(message or "조회된 통화 기록이 없습니다.")
            label.setStyleSheet("color:#64748b; font-size:12px;")
            layout.addWidget(label)
            layout.addStretch()
            self.table.setRowHeight(detail_row, 95)
        else:
            # API 응답 전체는 유지하고, 화면에는 요청한 항목만 노출한다.
            # 대표번호는 API의 rid 필드를 그대로 표시한다.
            columns = [
                ("", "check", 42),
                ("재생", "play", 45),
                ("일자", "call_date", 100),
                ("시간", "call_time", 85),
                ("대표번호", "rid", 125),
                ("고객CID", "cid", 125),
                ("구분", "ivr", 110),
                ("상담원ID", "agent_id", 110),
                ("상담원명", "agent_name", 90),
                ("내선번호", "peer", 75),
                ("통화시간", "call_duration", 75),
                ("콜ID", "uuid", 210),
                ("레코드파일", "record_file", 250),
            ]
            inner = QTableWidget(len(items), len(columns), container)
            header = CallsHeader(inner)
            inner.setHorizontalHeader(header)
            inner.setHorizontalHeaderLabels([c[0] for c in columns])
            check_items = []
            def toggle_all(checked):
                inner.blockSignals(True)
                for check_item in check_items:
                    check_item.setChecked(checked)
                inner.blockSignals(False)
                header.update_check_state(check_items)

            header.select_all_changed.connect(toggle_all)

            inner.verticalHeader().setVisible(False)
            inner.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            inner.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            inner.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            # 체크박스는 분석 대상 선택, 통화 행 클릭은 오른쪽 결과 보기로 역할을 분리한다.
            inner.cellClicked.connect(lambda row, _column, calls=items: self.show_call_analysis(calls[row]))
            inner.setMouseTracking(False)
            inner.setAlternatingRowColors(True)
            inner.setShowGrid(True)
            inner.setGridStyle(Qt.PenStyle.SolidLine)
            inner.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            inner.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            inner.horizontalHeader().setSectionsMovable(False)
            inner.verticalHeader().setDefaultSectionSize(27)
            inner.horizontalHeader().setFixedHeight(30)
            inner.setStyleSheet("""
                QTableWidget { background:white; alternate-background-color:#f8fafc;
                    color:#334155; border:1px solid #cbd5e1; gridline-color:#cbd5e1; font-size:11px; }
                QTableWidget::item:hover { background:transparent; }
                QTableWidget::item:selected { background:#e5f1fc; color:#334155; }
                QHeaderView::section { background:#e7eef8; color:#475569;
                    border:0; border-right:1px solid #cbd5e1;
                    border-bottom:1px solid #cbd5e1; padding:5px; }
                QCheckBox { background:transparent; }
                QCheckBox::indicator { width:16px; height:16px; }
            """)
            for col, (_, field, width) in enumerate(columns):
                inner.setColumnWidth(col, width)
                inner.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
                inner.horizontalHeader().setMinimumSectionSize(40)
                for r, item in enumerate(items):
                    if field == "check":
                        checkbox = VisibleCallCheckBox()
                        checkbox.setFixedSize(20, 20)
                        checkbox.setCursor(Qt.CursorShape.PointingHandCursor)
                        checkbox.setChecked(self.call_selection_key(item) in self.selected_calls)
                        checkbox.toggled.connect(lambda checked, call=item: self.on_call_checked(call, checked))
                        checkbox.stateChanged.connect(lambda _state: header.update_check_state(check_items))
                        holder = QWidget(inner)
                        holder.setStyleSheet("background:transparent; border:none;")
                        holder_layout = QHBoxLayout(holder)
                        holder_layout.setContentsMargins(0, 0, 0, 0)
                        holder_layout.setSpacing(0)
                        holder_layout.addStretch(1)
                        holder_layout.addWidget(checkbox, 0, Qt.AlignmentFlag.AlignCenter)
                        holder_layout.addStretch(1)
                        inner.setCellWidget(r, col, holder)
                        check_items.append(checkbox)
                        continue
                    if field == "play":
                        # 음원 재생 API/URL은 아직 정해지지 않아 표시만 한다.
                        play_label = QLabel("▶", inner)
                        play_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                        play_label.setToolTip("음성 재생 기능 연결 예정")
                        inner.setCellWidget(r, col, play_label)
                        continue
                    if field in ("call_date", "call_time"):
                        # 통화 시작 시각은 start_date에서만 가져온다.
                        datetime_text = str(item.get("start_date") or "").replace("T", " ").strip()
                        datetime_text = re.sub(r"\.\d+$", "", datetime_text)
                        parts = datetime_text.split(" ", 1)
                        value = parts[0] if field == "call_date" else (parts[1] if len(parts) > 1 else "")
                    elif field == "ivr":
                        ivr_names = {
                            "F": "수신-기본", "S": "수신-연결시도",
                            "T": "수신-업무외", "D": "수신-직통",
                            "U": "발신-기본", "R": "발신-착신",
                        }
                        value = ivr_names.get(str(item.get("ivr") or "").strip().upper(), "기타")
                    else:
                        value = item.get(field)
                    table_item = QTableWidgetItem("" if value is None else str(value))
                    table_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter if field == "call_duration" else Qt.AlignmentFlag.AlignCenter)
                    # 숨긴 파일 정보 등 원본 데이터는 필요할 때 꺼낼 수 있게 보관한다.
                    table_item.setData(Qt.ItemDataRole.UserRole, item)
                    inner.setItem(r, col, table_item)
            header.update_check_state(check_items)
            # 헤더 경계를 드래그해 열 너비를 조절할 수 있다.
            # 중첩 테이블 자체에는 스크롤바를 만들지 않는다.
            inner.setMinimumWidth(sum(c[2] for c in columns) + 2 * inner.frameWidth())
            # 헤더 드래그 후 변경된 전체 열 너비에 맞춰 테이블도 확장한다.
            def update_inner_width(*_args):
                inner.setMinimumWidth(sum(inner.columnWidth(c) for c in range(inner.columnCount())) + 2 * inner.frameWidth())
            inner.horizontalHeader().sectionResized.connect(update_inner_width)
            # 헤더 + 모든 통화 행 + 테두리 높이를 정확히 확보한다.
            inner_height = inner.horizontalHeader().height() + sum(inner.rowHeight(r) for r in range(len(items))) + 2 * inner.frameWidth()
            inner.setFixedHeight(inner_height)
            layout.addWidget(inner)
            self.table.setRowHeight(detail_row, inner_height + layout.contentsMargins().top() + layout.contentsMargins().bottom() + title.sizeHint().height() + layout.spacing() + 4)
        self.table.setCellWidget(detail_row, 0, container)

    @staticmethod
    def call_selection_key(item):
        """다른 녹취 행을 펼쳐도 선택을 유지할 수 있는 통화 식별값."""
        return (str(item.get("uuid") or ""), str(item.get("start_date") or ""),
                str(item.get("cid") or ""), str(item.get("record_file") or ""))

    def on_call_checked(self, item, checked):
        key = self.call_selection_key(item)
        if checked:
            self.selected_calls[key] = dict(item)
        else:
            self.selected_calls.pop(key, None)

    def request_selected_analysis(self):
        """선택된 통화의 record_file만 DGX 서버로 전송한다."""
        if self.analysis_worker is not None and self.analysis_worker.isRunning():
            return
        if self.analysis_result_worker is not None and self.analysis_result_worker.isRunning():
            QMessageBox.information(self, "AI 분석", "현재 요청한 분석 결과를 확인 중입니다.")
            return

        if not self.selected_calls:
            QMessageBox.information(self, "AI 분석", "분석할 통화 기록을 체크해 주세요.")
            return

        # 전송 전에 누락값을 검증하고 중복 녹취 ID를 제거한다.
        record_files = []
        for call in self.selected_calls.values():
            record_file = str(call.get("record_file") or "").strip()
            if not record_file:
                QMessageBox.warning(self, "AI 분석", "선택한 통화 중 record_file이 없는 항목이 있습니다.")
                return
            if record_file not in record_files:
                record_files.append(record_file)

        self.analyze_button.setEnabled(False)
        self.status_label.setText(f"DGX 서버에 {len(record_files)}건 분석 요청 중...")

        self.analysis_worker = AnalysisWorker(record_files, self)
        self.analysis_worker.status_message.connect(self.status_label.setText)
        self.analysis_worker.success.connect(self.on_analysis_request_success)
        self.analysis_worker.error.connect(self.on_analysis_request_failed)
        self.analysis_worker.finished.connect(self.on_analysis_request_finished)
        self.analysis_worker.start()

    def on_analysis_request_success(self, result):
        """신규·완료·진행 중인 녹취 모두 기존 결과 조회 대상으로 처리한다."""
        files = result.get("files") or []
        accepted = list(dict.fromkeys(
            str(item["record_file"]) for item in files
            if isinstance(item, dict) and item.get("success") and item.get("record_file")
        ))
        failures = [f"{item.get('record_file', '?')}: {item.get('message', '준비 실패')}"
                    for item in files if isinstance(item, dict) and not item.get("success")]
        self.analysis_request_failures = failures

        if not accepted:
            message = str(result.get("message") or "조회 가능한 녹취가 없습니다.")
            self.status_label.setText(message)
            QMessageBox.warning(self, "AI 분석", message + ("\n" + "\n".join(failures) if failures else ""))
            return

        # 기존에 조회했던 다른 녹취의 결과는 보존해 행을 클릭하면 다시 볼 수 있게 한다.
        self.pending_analysis_record_files = set(accepted)
        if self.active_analysis_record_file not in accepted:
            self.active_analysis_record_file = accepted[0]
        self.render_selected_analysis()

        self.analysis_result_worker = AnalysisResultWorker(accepted, self)
        self.analysis_result_worker.result_ready.connect(self.on_analysis_result_ready)
        self.analysis_result_worker.progress.connect(self.status_label.setText)
        self.analysis_result_worker.failed.connect(self.on_analysis_result_error)
        self.analysis_result_worker.finished.connect(self.on_analysis_result_finished)
        self.analysis_result_worker.start()
        self.status_label.setText(f"AI 분석 결과 확인 중... 0/{len(accepted)}건 완료")

    def show_call_analysis(self, call):
        """통화 기록 행 클릭 시 해당 녹취의 결과만 오른쪽에 표시한다."""
        record_file = str(call.get("record_file") or "").strip()
        if not record_file:
            self.status_label.setText("선택한 통화에 녹취 ID가 없습니다.")
            return
        self.active_analysis_record_file = record_file
        self.render_selected_analysis()

    def render_selected_analysis(self):
        """조회된 결과를 녹취별로 분리해 기존 3개 패널에 표시한다."""
        import json

        record_file = self.active_analysis_record_file
        self.conversation_text.clear()
        self.ai_text.clear()
        self.stt_text.clear()
        if not record_file:
            return

        data = self.analysis_results.get(record_file)
        if data is None:
            if record_file in self.pending_analysis_record_files:
                message = "해당 녹취의 AI 분석 결과를 확인 중입니다."
            else:
                message = "이 녹취의 조회된 AI 분석 결과가 없습니다. 체크 후 [AI 분석]을 눌러주세요."
            self.ai_text.setPlainText(message)
            self.status_label.setText(f"녹취 선택: {record_file} — {message}")
            return

        self.ai_text.setPlainText(
            f"[녹취 ID] {record_file}\n\n" + json.dumps(data, ensure_ascii=False, indent=2)
        )
        transcript = data.get("transcript") or data.get("stt_text")
        if isinstance(transcript, str):
            self.stt_text.setPlainText(transcript)

        conversation = data.get("conversation") or data.get("segments")
        if isinstance(conversation, list) and all(
            isinstance(item, dict) and isinstance(item.get("text"), str)
            for item in conversation
        ):
            self.set_conversation(conversation)
        self.status_label.setText(f"AI 분석 결과 표시: {record_file}")

    def on_analysis_result_ready(self, record_file, result):
        """결과를 녹취 ID별로 저장하고 현재 선택한 녹취만 화면에 갱신한다."""
        self.analysis_results[record_file] = result
        self.pending_analysis_record_files.discard(record_file)
        if self.active_analysis_record_file == record_file:
            self.render_selected_analysis()

    def on_analysis_result_error(self, message):
        self.status_label.setText(message)
        # 실패 메시지는 오른쪽 패널에 표시하되 다른 녹취 결과를 덮어쓰지 않는다.
        if self.active_analysis_record_file and self.active_analysis_record_file in message:
            self.ai_text.append("\n[결과 조회 오류] " + message)

    def on_analysis_result_finished(self):
        """조회 워커 종료 후 미완료 상태를 화면에 반영한다."""
        self.pending_analysis_record_files.clear()
        if self.active_analysis_record_file not in self.analysis_results:
            self.render_selected_analysis()

    def on_analysis_request_failed(self, message):
        self.status_label.setText("DGX 분석 요청 실패")
        QMessageBox.warning(self, "AI 분석 오류", message)

    def on_analysis_request_finished(self):
        self.analyze_button.setEnabled(True)

    def on_recordings_failed(self, message):
        self.status_label.setText(f"녹취 목록 조회 실패: {message}")
        QMessageBox.warning(self, "조회 실패", message)

    def apply_styles(self):
        self.setStyleSheet("""
            QWidget#central {
                background: #f7f8fa;
                color: #20242c;
                font-family: "Malgun Gothic";
            }

            QLabel#pageTitle {
                font-size: 25px;
                font-weight: 700;
                color: #151922;
            }

            QLabel#pageSubtitle {
                font-size: 12px;
                color: #89919d;
            }

            QFrame#searchCard,
            QFrame#listCard {
                background: #ffffff;
                border: 1px solid #e8ebf0;
                border-radius: 12px;
            }

            QScrollArea#searchScroll,
            QWidget#searchContent,
            QWidget#fieldContainer {
                background: transparent;
                border: none;
            }

            QLabel#fieldLabel {
                color: #737c89;
                font-size: 11px;
                font-weight: 500;
                background: transparent;
            }

            QDateEdit,
            QComboBox,
            QLineEdit#keywordInput {
                background: #ffffff;
                color: #242a35;
                border: 1px solid #dfe3e9;
                border-radius: 8px;
                padding: 0 12px;
                padding-right: 32px;
                font-size: 12px;
            }

            QDateEdit:hover,
            QComboBox:hover,
            QLineEdit#keywordInput:hover {
                border: 1px solid #aeb8c7;
            }

            QDateEdit:focus,
            QComboBox:focus,
            QLineEdit#keywordInput:focus {
                border: 1px solid #4f76d9;
            }

            /* 기본 화살표를 숨기고 직접 그린 아이콘 사용 */
            QDateEdit::drop-down,
            QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 30px;
                border: none;
            }

            QDateEdit::down-arrow,
            QComboBox::down-arrow {
                image: none;
                width: 0px;
                height: 0px;
            }

            QComboBox QAbstractItemView {
                background: #ffffff;
                color: #20242c;
                border: 1px solid #e4e7ec;
                selection-background-color: #edf2ff;
                selection-color: #20242c;
                padding: 5px;
                outline: none;
            }

            QPushButton#expandButton {
                background: transparent;
                color: #475569;
                border: none;
                font-size: 19px;
                font-weight: 600;
            }

            QPushButton#expandButton:hover,
            QPushButton#expandButton:pressed {
                background: transparent;
                color: #475569;
            }

            QProgressBar#searchLoading {
                border: none;
                background: #e4eaf4;
                border-radius: 4px;
            }
            QProgressBar#searchLoading::chunk {
                background: #4f76d9;
                border-radius: 4px;
            }

            QPushButton#searchButton {
                background: #171b24;
                color: #ffffff;
                border: none;
                border-radius: 8px;
                font-size: 12px;
                font-weight: 600;
            }

            QPushButton#searchButton:hover {
                background: #303846;
            }

            QPushButton#searchButton:pressed {
                background: #0e1118;
            }

            QPushButton#analyzeButton {
                background: #315fc5;
                color: #ffffff;
                border: none;
                border-radius: 8px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton#analyzeButton:hover { background: #264eaa; }
            QPushButton#analyzeButton:pressed { background: #1e408e; }

            QLabel#sectionTitle {
                font-size: 16px;
                font-weight: 700;
                color: #20242c;
                background: transparent;
            }

            QLabel#countBadge {
                background: #eef2f8;
                color: #64748b;
                border-radius: 10px;
                padding: 4px 9px;
                font-size: 11px;
            }

            QTableWidget#recordingTable {
                background: #ffffff;
                alternate-background-color: #fafbfc;
                border: 1px solid #edf0f3;
                border-radius: 8px;
                color: #303846;
                font-size: 12px;
                selection-background-color: #c8e6f7;
                selection-color: #20242c;
                outline: none;
            }

            QTableWidget#recordingTable::item {
                padding-left: 10px;
                border-bottom: 1px solid #f0f2f5;
            }

            QTableWidget#recordingTable::item:selected {
                background: #c8e6f7;
                color: #20242c;
                outline: none;
            }

            QLabel#selectableCellText {
                background: transparent;
                color: #303846;
                border: none;
                font-size: 12px;
                selection-background-color: #86c7ec;
                selection-color: #20242c;
            }

            QHeaderView::section {
                background: #e3ebf5;
                color: #475569;
                border: none;
                border-bottom: 1px solid #e9edf2;
                padding-left: 12px;
                font-size: 12px;
                font-weight: 600;
            }

            QLabel#emptyLabel {
                color: #9aa3af;
                font-size: 13px;
                font-size: 13px;
                padding: 36px;
                background: transparent;
            }

            QLabel#statusLabel {
                color: #89919d;
                font-size: 11px;
            }
        """)
