"""'시작하기' 카드 — 처음 쓰는 사람이 채울 순서 (qis/domain/start.py). 첫 화면이 무엇이든 넣을 수 있게 따로 둔 위젯 (지금은 협력사 F/U 맨 위).

쓰는 법: StartCard(db, nav, add_defect, ro, admin) 을 화면에 넣고, 화면을 다시 그릴 때 refresh(). 모두 끝났거나 보기 전용이면 스스로 숨음.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QPushButton

from ..domain import Db
from ..domain import start as START
from ..i18n import tr
from .theme import T


class StartCard(QFrame):
    def __init__(self, db: Db, nav: Callable[[str, dict | None], object], add_defect: Callable[[], object], ro: bool = False, admin: bool = True):
        """nav(화면, 거르기) — 주 창의 메뉴 이동. add_defect() — 불량 등록 창. admin: 회사 설정을 바꿀 수 있는 사람인지 (함께 쓰기의 권한)."""
        super().__init__(objectName="panel")
        self.db, self.ro = db, ro
        g = QGridLayout(self)
        g.setContentsMargins(16, 12, 16, 12)
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(8)
        g.addWidget(QLabel("<b style='font-size:15px'>시작하기</b>"), 0, 0, 1, 2)
        self.sub = QLabel("위에서부터 차례로 하세요. 모두 끝나면 이 안내는 사라집니다.", objectName="muted")
        g.addWidget(self.sub, 0, 2, 1, 2)
        go = {"company": lambda: nav("data", {"tab": "general"}), "sup": lambda: nav("master", {"tab": "sup"}),
              "part": lambda: nav("master", {"tab": "part"}), "defect": add_defect}
        self.rows: dict[str, tuple[QLabel, QPushButton]] = {}
        self.cells: dict[str, tuple[QLabel, QLabel, QLabel]] = {}
        for i, (k, t, why, bt, adm) in enumerate(START.STEPS, start=1):
            mark, b = QLabel(alignment=Qt.AlignCenter), QPushButton(bt)
            mark.setFixedWidth(52)
            b.clicked.connect(lambda _=False, k=k: go[k]())
            if adm and not admin:
                b.setEnabled(False)
                b.setToolTip("설정은 관리자만 바꿀 수 있습니다")
            name, note = QLabel(f"{i}. <b>{tr(t)}</b>"), QLabel(why, objectName="muted")
            g.addWidget(mark, i, 0)
            g.addWidget(name, i, 1)
            g.addWidget(note, i, 2)
            g.addWidget(b, i, 3)
            self.rows[k] = (mark, b)
            self.cells[k] = (mark, name, note)
        g.setColumnStretch(2, 1)

    def refresh(self) -> None:
        d = START.done(self.db)
        self.setVisible(not self.ro and not all(d.values()))
        cur = next((k for k in d if not d[k] and self.rows[k][1].isEnabled()), "")
        small = d.get("defect", False)        # 이미 쓰고 있음 (불량이 있음) — 끝난 줄은 숨기고 남은 것만 (표의 자리를 덜 차지하게)
        self.sub.setText("남은 것만 보입니다. 끝나면 이 안내는 사라집니다." if small else "위에서부터 차례로 하세요. 모두 끝나면 이 안내는 사라집니다.")
        for k, ws in self.cells.items():
            for x in ws:
                x.setVisible(not (small and d[k]))
        for k, (mark, b) in self.rows.items():
            mark.setText(f"<span style='color:{T['ok']}'><b>완료</b></span>" if d[k] else f"<span style='color:{T['pri']}'><b>지금</b></span>" if k == cur else "")
            b.setVisible(not d[k])
            b.setObjectName("primary" if k == cur else "")
            b.style().unpolish(b)
            b.style().polish(b)
