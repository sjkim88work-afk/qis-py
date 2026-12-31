"""불량 등록 · 수정 창 (v6.1 의 '불량 등록' · '불량 상세' 창과 같은 칸 · 순서).

규칙(기본값 · 자동 채움 · 저장 전 확인 · 저장할 기록)은 qis/domain/defect_form.py 에 있다. 이 창은 칸을 보여 주고
고친 값을 Form 에 넣고, 저장할 때 build() 결과를 Writer 로 저장한 뒤 Db 에 반영한다.
Writer 가 없으면(스키마 · 판이 맞지 않음) 보기 전용으로 연다.
"""
from __future__ import annotations

import sqlite3
from html import escape
from typing import Callable

from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtCore import QRegularExpression
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QGridLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QRadioButton,
                               QScrollArea, QTabWidget, QVBoxLayout, QWidget)

from ...domain import Db, rules as R
from ...domain import contain as K
from ...domain import defect_form as F
from ...domain import defect_list as L
from ...domain.js import locale_num, or_
from ...domain.model import Db as _Db  # noqa: F401
from ...domain.model import sup_referenced
from ...domain.relink import relinked
from ...remote import RemoteError, Unconfirmed
from ...domain import again
from ...write.writer import COLL_NAME, diff, label_of
from ..attach_box import AttachBox, photo_puts
from ...write.attach import FileOps
from ..rich import badge
from .. import guard, waiting
from ..fit import fit_dialog
from ..help import with_hint
from ..flow import FlowRow
from ..grid import FULL, AutoGrid
from ..widgets import Combo, grow_text, need_text
from ..dates import DateField
from ..picker import part_picker
from ..theme import T

NUM_RX = QRegularExpression(r"^-?(\d+(\.\d*)?|\.\d+)?$")
SEV_LABELS = {
    "impact": ("영향도", ["외관 경미", "외관 주요·조립성", "기능 저하", "안전·법규·기능 상실"]),
    "stage": ("유출 단계", ["수입검사", "공정", "출하검사", "고객·필드"]),
    "scope": ("발생 범위", ["단품", "LOT 일부", "LOT 전체", "복수 LOT·타 품목"]),
}


COLL_KO = {"defects": "불량", "ncrs": "NCR", "cases": "RCA", "actions": "RCA 조치", "suppliers": "협력사", "parts": "부품", "issues": "이슈",
           "qrqcs": "신속대응", "inspections": "정기검사", "saudits": "협력사 심사", "sapicks": "점검 대상 선정", "doc": "설정"}


def built_or_wait(parent, db: Db, key, make, wait: str, by=None):
    """다른 창 · 단추로도 다시 할 수 있는 일의 저장 묶음 (again.build). 앞의 것의 결과를 아직 모르는데 내용이 다르면 알리고 None."""
    try:
        return again.build(db, db, key, make, wait=wait, by=by)
    except again.Unsettled as e:
        QMessageBox.warning(parent, "저장하지 않았습니다", str(e))
        return None


def _name(db: Db, coll: str, rid: str, data: dict | None) -> str:
    """기록의 종류와 문서번호 — 'NCR NCR-2612-001 제목'."""
    if coll == "doc":
        return label_of(coll, rid, None)
    t = label_of(coll, rid, db.by_id(coll, rid) or data) or rid
    return f"{COLL_NAME.get(coll, coll)} {t[:60]}{'…' if len(t) > 60 else ''}"


def _names(v: list[str], n: int = 5) -> str:
    return ", ".join(v[:n]) + (f" 외 {len(v) - n}건" if len(v) > n else "")


def save_changes(db: Db, writer, changes: list, main: tuple | None = None, files=None) -> tuple[bool, str, list[str]]:
    """묶음을 저장하고 메모리(Db)에 반영. 돌려줌: (성공, 거부 문구, 알림).

    main = 사용자가 지금 고친 기록 (coll, id). 묶음에는 읽을 때의 정리 · 동기화로 바뀐 다른 기록도 함께 들어간다 (v6 과 같음).
    main 이 저장됐으면 성공 — 함께 보낸 다른 기록이 거부된 것은 알림으로만 알린다 (그 기록은 메모리에 넣지 않고 다음 저장 때 다시 보냄).
    함께 쓰기에서는 새로 만든 기록과 연결이 바뀌는 기록 (relink.relinked) 도 main 으로 봄 — 하나라도 거부되면 묶음 전체를 저장하지 않음.
    main 이 없으면 모두 저장돼야 성공. main 은 (coll, id) 하나 또는 그 목록 (함께 저장돼야 하는 기록 — 예: 이슈에서 등록한 불량과 그 이슈).
    files (qis.write.attach.FileOps): 함께 저장할 첨부 — main 이 거부되면 첨부도 저장하지 않음 (files/ · qis.db 처음 그대로).
    첨부를 받을 수 없으면 (형식 · 크기 · 같은 번호) 아무것도 저장하지 않고 실패.
    서버에 저장할 때 (qis.remote.RemoteWriter) 는 답이 올 때까지 기다림. 연결 · 로그인 · 서버의 거부는 (False, 글, []) — 메모리는 그대로."""
    mains = None if not main else [tuple(main)] if isinstance(main[0], str) else [tuple(m) for m in main]
    if mains is not None and db.revs is not None:        # 새로 만든 기록 · 연결이 바뀌는 기록은 늘 주된 기록 — 거부됐는데 저장했다고 하지 않게 (설정은 아래에서 알림)
        more = [(c, i) for c, i, d in changes if d is not None and c != "doc" and not db.revs.get((c, i))] + relinked(db, changes)
        mains += [k for k in dict.fromkeys(more) if k not in mains]
    # 읽을 때 합쳐서 뺀 협력사 지우기는 따로: 그 협력사를 가리키던 기록이 모두 저장된 뒤에만 보냄
    # (한 기록이라도 거부되면 협력사를 남겨 두고 다음 저장 때 다시 — 기록이 없는 협력사를 가리키지 않게)
    drops = set(getattr(db, "read_drops", []))
    held = [ch for ch in changes if ch[2] is None and (ch[0], ch[1]) in drops]
    main_err, side, saved, notes, lost = [], [], set(), [], []
    refused: dict[str, list[str]] = {}           # 함께 쓰기: 거부 문구 → 그 기록들 (어느 기록 때문인지 알림)

    def send(chs: list, files=None) -> None:
        payload = [{"coll": c, "id": i, "data": d} for c, i, d in chs]
        if db.revs is None:
            res = writer.sync(payload, files=files, owners=mains) if files else writer.sync(payload)
        else:                                    # 함께 쓰기 (qis/shared.py): 읽은 판을 함께 보내 다른 사람의 수정을 덮지 않음
            for p in payload:
                p["rev"] = db.revs.get((p["coll"], p["id"]), 0)
            res = writer.sync(payload, files=files, owners=mains, guard=mains, **({"db_id": db.db_id} if db.db_id else {}))
            if res["seq0"] == db.seq:            # 그사이 다른 사람의 저장이 없었음 → 새로 읽지 않아도 됨
                db.seq = res["seq"]
            if any(r.get("error") == "conflict" for r in res["results"]) and db.on_conflict:
                db.on_conflict()
        notes.extend(res.get("warnings") or [])
        if (res.get("files") or {}).get("trash_failed"):
            notes.append(f"뺀 첨부 {len(res['files']['trash_failed'])}개는 파일을 휴지통(_trash)으로 옮기지 못해 그대로 둡니다")
        for ch, r in zip(chs, res["results"]):
            coll, rid, data = ch
            if not r.get("ok"):
                m = r.get("message") or "저장하지 못했습니다"
                if mains is None or (coll, rid) in mains:
                    if db.revs is None:
                        main_err.append(m)
                    elif r.get("error") != "linked":
                        refused.setdefault(m, []).append(_name(db, coll, rid, data))
                elif db.revs is not None and coll == "doc":
                    lost.append(f"설정에 더하려던 것 (새 담당자 등) 은 저장하지 못했습니다 (고친 기록은 저장됨) — {m}")
                elif db.revs is not None and r.get("error") in ("conflict", "forbidden", "linked"):
                    pass                         # 읽을 때 정리된 다른 기록 — 다른 사람이 먼저 고쳤거나 관리자가 저장할 것. 새로 읽으면 맞춰짐
                else:
                    side.append(f"{COLL_KO.get(coll, coll)} {rid}: {m}")
                continue
            saved.add(coll)
            if db.revs is not None:
                db.revs[(coll, rid)] = r["rev"]
            if data is None:
                db.remove(coll, rid)
                continue
            data = r.get("data") or data          # 규칙이 번호를 다시 매긴 경우 그 내용
            if coll == "doc":
                if rid != "settings" or diff(db.settings, data):
                    db.put(coll, data, rid)
                continue
            old = db.stored.get(coll, {}).get(rid)   # DB 에 저장돼 있던 내용 (읽을 때의 정리 · 동기화 전)
            if old is None or diff(old, data):       # 실제로 저장됨 → seq 가 커지므로 메모리에서도 맨 뒤로 (다시 열 때와 같은 순서)
                db.put(coll, data, rid)
            else:                                    # 바뀐 것이 없으면 저장도 하지 않음 → 메모리 순서 그대로
                db.mark_saved(coll, rid, data)

    first = [ch for ch in changes if ch not in held]
    if first or files:                           # 첨부는 첫 묶음과 함께 (그 기록이 거부되면 첨부도 저장하지 않음)
        from ...write.attach import AttachRefused
        try:
            send(first, files or None)
        except AttachRefused as e:
            return False, str(e), []
        except RemoteError as e:
            # 저장됐는지 모르면 (Unconfirmed) 다시 누를 때 같은 묶음을 만들게 적어 둠. 새로 읽기는 주 창의 정해진 확인에 맡김
            again.settle(db, changes, ok=False, unsure=isinstance(e, Unconfirmed))
            if getattr(e, "code", "") == "other_db" and db.on_conflict:       # 서버의 기록이 통째로 바뀜 — 창이 닫히면 새로 읽게
                db.on_conflict()
            return False, str(e), []
        except OSError as e:
            if not files:
                raise
            return False, f"첨부 파일을 저장하지 못했습니다: {e}", []
        except sqlite3.Error as e:
            if db.revs is None:
                raise
            return False, f"공유 폴더에 저장하지 못했습니다. 네트워크 연결을 확인하고 다시 저장하세요. ({e})", []
    later = [ch for ch in held if not sup_referenced(db.stored, ch[1])]   # 저장된 기록 중 아직 가리키는 것이 없을 때만
    if later:
        try:
            send(later)
        except RemoteError as e:                 # 앞의 묶음은 저장됨. 지우기는 stored 에 남아 다음 저장 때 다시 보냄
            if not (first or files):
                again.settle(db, changes, ok=False, unsure=isinstance(e, Unconfirmed))
                return False, str(e), []
            notes.append(f"겹친 협력사 정리는 하지 못했습니다 (고친 기록은 저장됨, 다음 저장 때 다시 함) — {e}")
    main_err += [f"저장하지 못한 기록: {_names(v)}\n{m}" for m, v in refused.items()]
    if saved:
        db.saved(saved)                          # 메뉴 옆 숫자 등 (주 창이 등록 — 저장된 묶음 이름을 넘김)
    if not main_err:                             # 주된 기록이 거부됐으면 '고친 기록은 저장됨' 이 아님
        notes += lost
    if side:
        notes.append("함께 맞추려던 다른 기록은 저장하지 못했습니다 (고친 기록은 저장됨) — " + " / ".join(side))
    again.settle(db, changes, ok=not main_err, unsure=False)
    return not main_err, "\n".join(main_err), notes


class _Sent:
    """이미 보낸 저장의 결과를 save_changes 에 돌려줌."""

    def __init__(self, res, err):
        self.res, self.err = res, err

    def sync(self, *_, **__) -> dict:
        if self.err is not None:
            raise self.err
        return self.res


def send_changes(db: Db, writer, change: tuple, done: Callable, person: bool = True) -> waiting.Sending:
    """기록 하나를 뒤에서 저장 (서버에 저장할 때만) — 기다리지 않음. 끝나면 save_changes 처럼 메모리에 반영하고 done(성공, 거부 문구, 알림)."""
    (coll, rid, data), mine = change, db.db_id
    body = [{"coll": coll, "id": rid, "data": data, "rev": db.revs.get((coll, rid), 0)}]

    def fin(res, err):
        try:
            out = save_changes(db, _Sent(res, err), [change], main=(coll, rid))
        except Exception as e:  # noqa: BLE001 — 보낸 쪽이 글을 되돌려 놓게
            waiting.log.error("저장의 답을 넣지 못함: %s", waiting.place(e))
            out = False, "저장의 답을 읽지 못했습니다", []
        done(*out)
    return waiting.send(writer.client, lambda: writer.sync(body, owners=[(coll, rid)], guard=[(coll, rid)], db_id=mine), fin, person)


class DefectForm(QDialog):
    def __init__(self, db: Db, writer=None, rid: str | None = None, parent=None, notify: Callable[[str], None] | None = None,
                 readonly_reason: str = "", preset: dict | None = None, issue_id: str | None = None, qrqc_id: str | None = None,
                 insp_id: str | None = None, rcv_id: str | None = None):
        """preset · issue_id: 이슈 화면의 '불량 등록' (v6 issRoute 'defect') — 이슈 내용으로 채워 열고, 저장하면 이슈에 연결.
        preset · qrqc_id: 신속대응 상세 창의 '불량 등록' (v6 qqToDefect) — 저장하면 신속대응 (과 그 관련 이슈) 에 연결.
        preset · insp_id: 정기검사 불합격의 '불량 등록' (v6 inspToDefect) — 저장하면 검사 기록에 연결 (v6 inspAfterDefect).
        rcv_id: 입고 내역 줄의 '불량 등록' (v6 rcvDefect) — 수입검사 · 품번 · 입고 건을 채워 엶."""
        super().__init__(parent)
        self.db, self.writer, self.notify = db, writer, notify or (lambda m: None)
        self.form = F.open_form(db, rid, preset if not rid else None)
        F.ask_type(self.form, preset)
        if rcv_id and not rid:
            F.from_receipt(db, self.form, rcv_id)
        self.issue_id = issue_id if not rid else None
        self.qrqc_id = qrqc_id if not rid else None
        self.insp_id = insp_id if not rid else None
        self.ro = writer is None
        self.saved_id: str | None = None
        self.saved_any = False            # 저장이 실패했어도 불량 기록 자체는 저장됨 (연결만 거부) — 부른 창은 다시 그림
        self._new_id: str | None = None   # 새 불량이 일부만 저장된 뒤 다시 저장할 때 같은 번호(id)로 — 두 건이 생기지 않게
        self.offer: tuple | None = None   # 저장 뒤 안내 단추 (글, 단추 이름) — 이슈에서 등록한 귀책 미정 건의 'FAR 요청'
        self.setWindowTitle("불량 상세" if rid else "불량 등록")
        fit_dialog(self, 1040, 820, "defect_form")   # v6 창 너비 min(1040, 화면 − 32)
        outer = QVBoxLayout(self)
        if self.ro:
            msg = QLabel("보기 전용 — " + (readonly_reason or "이 DB 에는 저장할 수 없습니다"), objectName="muted")
            msg.setWordWrap(True)
            outer.addWidget(msg)
        i = db.by_id("issues", self.issue_id) if self.issue_id else None
        if i:
            self.banner = QLabel(f"이슈 {i.get('no') or ''} {i.get('title') or ''} — 이슈 내용 · 사진을 채웠습니다. 불량 유형 · 처리를 확인하고 저장하세요",
                                 objectName="banner")
            self.banner.setWordWrap(True)
            outer.addWidget(self.banner)
        # 탭 3개 — 등록 (발생 · 부품 · 불량 · 내용 · 사진) / 봉쇄 · 처리 · 귀책 / 심각도 (2026-12-31 사용성 점검: 긴 스크롤 대신 탭, 사진을 앞에)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)
        self.w: dict[str, QWidget] = {}
        self._build()
        self.scroll = self.tabs.widget(0)
        if i and i.get("photos") and not self.ro:
            self.copy_photos(list(i["photos"]))
        bar = QHBoxLayout()
        self.del_btn = QPushButton("삭제", objectName="danger")
        self.del_btn.setVisible(bool(rid) and not self.ro)
        self.del_btn.clicked.connect(self.delete)
        bar.addWidget(self.del_btn)
        bar.addStretch(1)
        cancel = QPushButton("닫기" if self.ro else "취소")
        cancel.clicked.connect(self.reject)
        bar.addWidget(cancel)
        self.save_btn = QPushButton("저장", objectName="primary")
        self.save_btn.setVisible(not self.ro)
        self.save_btn.clicked.connect(self.save)
        bar.addWidget(self.save_btn)
        outer.addLayout(bar)
        self._layout_by_source()
        self._refresh_sev()
        if self.ro:
            for wdg in self.w.values():
                wdg.setEnabled(False)
        self._first = None if self.ro else (guard.snapshot(self), self._photo_state())      # 닫을 때 바뀐 것이 있는지 견줌

    def _photo_state(self) -> tuple:
        return list(self.photos.ids()), sorted(map(str, self.photos.dirty))

    def reject(self) -> None:
        """취소 · Esc · ✕ — 쓰던 내용이 있으면 먼저 물음 (2026-12-31 사용성 점검: Esc 가 묻지 않고 버렸음)."""
        if self._first is not None and (guard.changed(self, self._first[0]) or self._photo_state() != self._first[1]) \
                and not guard.discard_ok(self):
            return
        super().reject()

    # ---- 칸 만들기 ----
    def _page(self, title: str) -> None:
        """새 탭 — 뒤에 만드는 칸 묶음은 이 탭에 들어감 (self.v)."""
        sc = QScrollArea(widgetResizable=True)
        sc.setObjectName("cardScroll")          # 새 스타일: 회색 바탕 위 칸 묶음 흰 카드 (v6.1 은 이 이름을 안 씀)
        body = QWidget()
        self.v = QVBoxLayout(body)
        sc.setWidget(body)
        self.tabs.addTab(sc, title)

    def show_widget(self, w: QWidget) -> None:
        """그 칸이 있는 탭을 열고 보이게 함."""
        for i in range(self.tabs.count()):
            sc = self.tabs.widget(i)
            if sc.isAncestorOf(w):
                self.tabs.setCurrentIndex(i)
                sc.ensureWidgetVisible(w, 40, 80)
                return

    def _group(self, title: str, note: str = "", fg4: bool = False, box: QGroupBox | None = None) -> AutoGrid:
        """칸 묶음. fg4 = v6 `.fg.fg4` (4열, 화면 820 이하 2열), 아니면 `.fg` (칸 190 이상으로 자동 열)."""
        g = box or QGroupBox(title + (f"  —  {note}" if note else ""))
        lay = AutoGrid(g, cols=4, narrow=(820, 2)) if fg4 else AutoGrid(g)
        self.v.addWidget(g)
        return lay

    def _line(self, key: str, num: bool = False, placeholder: str = "") -> QLineEdit:
        e = QLineEdit(self.form.values.get(key, ""), placeholderText=placeholder)
        if num:
            e.setValidator(QRegularExpressionValidator(NUM_RX, e))
        e.textEdited.connect(lambda t, k=key: self._set(k, t))
        self.w[key] = e
        return e

    def _text(self, key: str, h: int = 54, placeholder: str = "") -> QPlainTextEdit:
        e = QPlainTextEdit(self.form.values.get(key, ""))
        e.setPlaceholderText(placeholder)
        grow_text(e, h)          # 글에 맞춰 자람 (마감 2)
        e.textChanged.connect(lambda k=key, e=e: self._set(k, e.toPlainText(), quiet=True))
        self.w[key] = e
        return e

    def _combo(self, key: str, labels: dict | None = None, editable: bool = False) -> QComboBox:
        c = Combo(editable=editable)
        for x in self.form.lists.get(key, []):
            c.addItem((labels or {}).get(x, x), x)
        i = c.findData(self.form.values.get(key, ""))
        if editable:
            c.setEditText(self.form.values.get(key, ""))
            c.editTextChanged.connect(lambda t, k=key: self._set(k, t))
        else:
            c.setCurrentIndex(max(0, i))
            c.activated.connect(lambda _, k=key, c=c: self._set(k, c.currentData()))
        self.w[key] = c
        return c

    def _date(self, key: str) -> DateField:
        e = DateField(self.form.values.get(key, ""))
        e.dateChanged.connect(lambda _, k=key, e=e: self._set(k, e.iso()))
        self.w[key] = e
        return e

    def _build(self) -> None:
        db, f = self.db, self.form
        S = db.settings
        sup_lbl = {str(x.get("id")): f"{x.get('name') or ''}{' (' + x['code'] + ')' if x.get('code') else ''}"
                   for x in db.c["suppliers"]}
        sup_lbl[""] = "-"
        self._page("등록")
        # 발생 정보
        g = self._group("발생 정보", fg4=True)
        g.add(QLabel("발생일 *"), self._date("date"))
        g.add(QLabel("발생처"), self._combo("source"))
        g.add(QLabel("차종"), self._line("model"))
        f.lists["owner"] = list(dict.fromkeys([*(S.get("owners") or []), f.values.get("owner", "")]))
        g.add(QLabel("담당자"), self._combo("owner", editable=True))
        # 발견 품목
        self.fg_box = QGroupBox("발견 품목 (완성품 · ASSY)  —  공정 · 출하검사 · 고객에서 완성품으로 발견된 경우")
        g = self._group("", fg4=True, box=self.fg_box)
        fg = self._line("fgNo", placeholder="완성품에서 발견된 경우 (선택)")
        self.fg_pick = part_picker(fg, db, "fg")                      # 검색 목록 (v6 data-combo="fg")
        self.fg_pick.picked.connect(lambda t: self._set("fgNo", t))
        g.add(QLabel("완성품 품번"), fg)
        g.add(QLabel("완성품 품명"), self._line("fgName", placeholder="예: FRT DOOR MODULE LH"))
        g.add(QLabel("영향 완성품 수량"), self._line("fgQty", num=True, placeholder="영향받은 완성품 수"))
        # 원인 · 의심 부품
        self.part_box = QGroupBox("원인 · 의심 부품")
        g = self._group("", fg4=True, box=self.part_box)
        self.lb_pn, self.lb_pm, self.lb_dv = QLabel(), QLabel(), QLabel()
        pn = self._line("partNo")
        self.pn_pick = part_picker(pn, db, "dparts", fg=lambda: self.form.values.get("fgNo", ""))   # 품번 · 품명 · 차종 · 협력사로 찾음, 완성품 구성품 먼저
        self.pn_pick.picked.connect(lambda t: self._set("partNo", t))
        self.tbd = QCheckBox("부품 조사 중 (아직 모름)", checked=f.part_tbd)
        self.tbd.toggled.connect(lambda on: setattr(self.form, "part_tbd", on))
        self.w["partTbd"] = self.tbd
        g.add(self.lb_pn, pn)
        g.add(self.lb_pm, self._line("partName"))
        g.add(QLabel("협력사"), self._combo("supplierId", labels=sup_lbl))
        lot = QLabel(f"기존 LOT: {f.values.get('lot', '')}", objectName="muted") if f.has_lot else None
        g.add(self.lb_dv, self._date("delivDate"), lot)
        g.add(self.tbd, span=FULL)
        self.rcv = Combo()
        self.rcv.activated.connect(lambda _: self._pick_receipt())
        self.rcv_lbl = QLabel("이 품번의 최근 입고", objectName="muted")
        g.add(self.rcv_lbl, self.rcv, span=2)
        # 불량
        g = self._group("불량", fg4=True)
        g.add(QLabel("불량유형 *"), self._combo("type", labels={"": "— 고르세요 —"}))
        self.lb_qty, self.lb_insp = QLabel(), QLabel()
        g.add(self.lb_qty, self._line("qty", num=True))
        g.add(self.lb_insp, self._line("inspQty", num=True))
        if f.rid:
            st, v, _ = L.stage_badges(db, db.by_id("defects", f.rid))
            txt = badge(st["label"], st["cls"]) + (" " + badge(v["label"], v["cls"]) if v else "")
        else:
            txt = badge("처리 대기", "warn")
        g.add(QLabel("진행 단계 (자동)"), QLabel(txt))
        # 내용
        g = self._group("내용", "규격 · 실측은 NCR 통보서에 그대로 들어갑니다")
        g.add(QLabel("도면 규격 (Specification)"), self._text("spec", 44, "예: Ø12.0 ±0.05 / 작동력 3 ~ 5 N / 스크래치 없을 것"), span=2)
        g.add(QLabel("실측 · 실제 (Actual)"), self._text("actual", 44, "예: Ø12.12 (n=5 중 최대) / 작동력 8.2 N / 길이 3mm 스크래치"), span=2)
        g.add(QLabel("불량 내용 (현상)"), self._text("desc", 70), span=FULL)
        # 사진 (v6 phWrap · photoBox) — 저장할 때 기록과 함께 저장. 내용 바로 아래 (대부분의 불량에 사진이 있음)
        pg = QGroupBox("사진  —  클릭해서 선택 · 파일을 끌어다 놓기 · 캡처 후 Ctrl+V 붙여넣기 (자동으로 축소 · 압축 저장)")
        pl = QVBoxLayout(pg)
        self.photos = AttachBox(db, (db.by_id("defects", f.rid) or {}).get("photos") or [] if f.rid else [], editable=not self.ro,
                                mode="photo", paste="window", notify=self._toast,
                                confirm_remove="불량 창에서 저장을 눌러야 최종 삭제됩니다. 취소하면 사진이 유지됩니다.")
        pl.addWidget(self.photos)
        self.v.addWidget(pg)
        self.v.addStretch(1)
        self._page("봉쇄 · 처리 · 귀책")
        g = self._group("봉쇄 · 재고 처리")
        # 봉쇄 · 재고 처리 표 (v6 ctBoxHTML) — NCR 이 있으면 NCR 의 표를 보기만
        if f.contain_ro:
            ex = db.by_id("defects", f.rid) if f.rid else None
            n = K.def_contain(db, ex)["ncr"] if ex else None
            ct_lbl = QLabel(f"봉쇄 · 재고 처리 — NCR {escape(str((n or {}).get('no') or ''))} 의 표입니다. 고치는 곳은 NCR 창입니다",
                            objectName="muted")
        else:
            ct_lbl = QLabel("봉쇄 · 재고 처리 — 위치별 대상 · 선별 · 불량 수량과 처리")
        from ..tables import RowTable
        self.contain = RowTable(f.contain, [("loc", "위치", "text"), ("target", "대상 (EA)", "text"), ("sorted", "선별 (EA)", "text"),
                                            ("ng", "불량 (EA)", "text"), ("act", "처리", "choice", [(a, a or "-") for a in K.CT_ACT]),
                                            ("done", "완료일", "date")],
                                new_row=lambda: K.ct_row({}), add_label="+ 위치 추가", note=self._contain_note,
                                readonly=f.contain_ro or self.ro)
        self.w["contain"] = self.contain
        g.add(ct_lbl, self.contain, span=FULL)
        g.add(QLabel("식별 방법 · 메모 (임시조치)"), self._text("containment", 44), span=FULL)
        # 처리 · 귀책
        g = self._group("처리 · 귀책")
        g.add(with_hint("처리", "특채"), self._combo("disposition"))
        g.add(with_hint("귀책", "귀책", "FAR"), self._combo("resp"))
        self.esc_lbl = QLabel("수입검사 검출 판정")
        g.add(self.esc_lbl, self._combo("escJudge", labels={"": "판정 전", **{x: f"{'①②③'[i]} {x}" for i, x in enumerate(F.ESC_JUDGE)}}))
        g.add(QLabel("처리 완료일 (NCR 없는 건)"), self._date("doneDate"))
        self.closed = QCheckBox("수동 종결 (예외)", checked=f.closed)
        self.closed.toggled.connect(self._closed_toggled)
        self.w["closedChk"] = self.closed
        g.add(self.closed)
        self.close_reason = self._line("closedReason", placeholder="예: 중복 등록, 고객 특채 확정, 오판정 확인 등")
        g.add(self.close_reason, span=FULL)
        self.close_reason.setVisible(f.closed)
        # 심각도
        self.v.addStretch(1)
        self._page("심각도")
        self.sev_box = QGroupBox("심각도 평가  —  유출 단계 · 반복성은 자동, 영향도 · 범위는 필요할 때 조정")
        sg = QGridLayout(self.sev_box)
        self.v.addWidget(self.sev_box)
        self.sev_btn: dict[str, QButtonGroup] = {}
        self.sev_note: dict[str, QLabel] = {}
        self.sev_val: dict[str, QLabel] = {}
        rows = ["impact", "stage", "scope", "repeat"]
        for r, k in enumerate(rows):
            title = SEV_LABELS[k][0] if k in SEV_LABELS else "반복성"
            sg.addWidget(QLabel(f"<b>{title}</b>"), r, 0)
            h = FlowRow()                                              # 좁은 창에서는 줄바꿈 (마감 2)
            grp = QButtonGroup(self)
            S = db.settings
            win, rep = F.num(S.get("repeatWindow")) or 90, F.num(S.get("ncrRepeat")) or 3
            labs = SEV_LABELS[k][1] if k in SEV_LABELS else ["최초", f"{win}일 내 2회", f"{win}일 내 {rep}회 이상", "대책 후 재발"]
            for i, lab in enumerate(labs, 1):
                b = QRadioButton(f"{i} {lab}")
                b.setEnabled(k in ("impact", "scope"))
                grp.addButton(b, i)
                h.addWidget(b)
            if k in ("impact", "scope"):
                grp.idClicked.connect(lambda i, k=k: self._sev(k, i))
                for b in grp.buttons():
                    self.w[f"sev_{k}_{grp.id(b)}"] = b
            self.sev_btn[k] = grp
            box = QWidget()
            box.setLayout(h)
            sg.addWidget(box, r, 1)
            self.sev_note[k] = QLabel(objectName="muted")
            sg.addWidget(self.sev_note[k], r, 2)
            self.sev_val[k] = QLabel()
            sg.addWidget(self.sev_val[k], r, 3)
        self.special = QCheckBox("CC/SC(특별특성) 항목의 불량 — 점수와 관계없이 A", checked=bool(f.sev.get("special")))
        self.special.toggled.connect(lambda on: self._sev("special", on))
        self.w["special"] = self.special
        sg.addWidget(QLabel("<b>특별특성</b>"), 4, 0)
        sg.addWidget(self.special, 4, 1, 1, 3)
        h = QHBoxLayout()
        self.sev_sum = QLabel()
        h.addWidget(self.sev_sum, 1)
        h.addWidget(QLabel("수동 조정"))
        self.override = Combo()
        for x, lab in (("", "자동 판정 사용"), ("A", "A"), ("B", "B"), ("C", "C")):
            self.override.addItem(lab, x)
        self.override.setCurrentIndex(max(0, self.override.findData(f.sev.get("override") or "")))
        self.override.activated.connect(lambda _: self._sev("override", self.override.currentData()))
        self.w["override"] = self.override
        h.addWidget(self.override)
        self.reason = QLineEdit(str(f.sev.get("reason") or ""), placeholderText="조정 사유 (필수)")
        self.reason.textEdited.connect(lambda t: self._sev("reason", t))
        self.w["reason"] = self.reason
        h.addWidget(self.reason)
        hw = QWidget()
        hw.setLayout(h)
        sg.addWidget(hw, 5, 0, 1, 4)
        self.sev_final = QLabel()
        sg.addWidget(self.sev_final, 6, 0, 1, 4)
        self.v.addStretch(1)
        self._receipts()

    def _toast(self, m: str) -> None:
        QMessageBox.information(self, "사진", m)

    def copy_photos(self, ids: list) -> None:
        """이슈에서 연 불량 등록 (v6 issRoute 'defect'): 이슈 사진을 새 첨부로 복사해 넣음 (저장하면 이 불량의 사진)."""
        st = self.photos.store
        try:
            recs = st.get_many(ids) if st else []
        except RemoteError as e:
            recs = getattr(e, "got", [])
            self._toast(f"이슈의 사진을 불러오지 못해 넣지 않았습니다 — {e}")
        for r in recs:
            self.photos.items.append({"id": F.uid(), "name": r.get("name"), "caption": r.get("caption") or "", "data": r.get("data"),
                                      "thumb": r.get("thumb"), "createdAt": F.now_iso(), "isNew": True})
        self.photos.render()

    # ---- 칸을 고칠 때 ----
    def _set(self, key: str, value, quiet: bool = False) -> None:
        before = dict(self.form.values)
        F.set_value(self.db, self.form, key, value if value is not None else "")
        if quiet:
            return
        for k, v in self.form.values.items():       # 자동 채움으로 바뀐 칸을 화면에 반영
            if k != key and before.get(k) != v:
                self._show(k, v)
        if key in ("source", "fgNo", "fgName"):
            self._layout_by_source()
        if key == "partNo":
            self._receipts()
        self._refresh_sev()

    def _show(self, key: str, v: str) -> None:
        wdg = self.w.get(key)
        if isinstance(wdg, QLineEdit):
            wdg.setText(v)
        elif isinstance(wdg, QComboBox):
            if wdg.isEditable():
                wdg.setEditText(v)
            else:
                i = wdg.findData(v)
                wdg.setCurrentIndex(max(0, i))
        elif isinstance(wdg, DateField):
            wdg.blockSignals(True)
            wdg.set_iso(v)
            wdg.blockSignals(False)

    def _closed_toggled(self, on: bool) -> None:
        self.form.closed = on
        self.close_reason.setVisible(on)

    def _sev(self, k: str, v) -> None:
        F.set_sev(self.form, k, v)
        self._refresh_sev()

    def _receipts(self) -> None:
        rs = F.receipts_for(self.db, self.form.values.get("partNo", ""))
        self.rcv.clear()
        linked = self.form.rcv_id
        self.rcv.addItem("연결 안 함" if not linked else f"연결됨: {linked} (해제하려면 고르세요)", "")
        for r in rs:
            self.rcv.addItem(f"{r.get('date') or ''} · {r.get('docNo') or ''}{'-' + str(r['seq']) if r.get('seq') else ''} · "
                             f"{locale_num(F.num(r.get('qty')))}{r.get('unit') or ''}", r.get("id"))
        show = bool(rs) or bool(linked)
        self.rcv.setVisible(show)
        self.rcv_lbl.setVisible(show)

    def _pick_receipt(self) -> None:
        before = dict(self.form.values)
        F.pick_receipt(self.db, self.form, self.rcv.currentData() or "")
        for k, v in self.form.values.items():
            if before.get(k) != v:
                self._show(k, v)
        self._receipts()
        self._layout_by_source()

    def _layout_by_source(self) -> None:
        v = self.form.values
        inc = "수입" in v.get("source", "")
        has_fg = bool(v.get("fgNo", "").strip() or v.get("fgName", "").strip())
        self.fg_box.setVisible(not (inc and not has_fg))
        self.part_box.setTitle("입고 부품 (불량 부품)  —  수입검사 — 검사한 부품이 곧 불량 부품입니다" if inc else
                               "원인 · 의심 부품  —  확인 전이면 의심 부품을 넣거나 ‘부품 조사 중’ 을 체크하세요")
        self.lb_pn.setText("품번 *" if inc else "원인·의심 품번 *")
        self.lb_pm.setText("품명" if inc else "원인·의심 품명")
        self.lb_dv.setText("입고(납품)일자" if inc else "원인 부품 납품일자")
        self.lb_qty.setText("불량수량 *" if inc else "불량수량 (원인 부품 기준) *")
        self.lb_insp.setText(F.insp_label(self.form))
        show_esc = R.esc_ask({"source": v.get("source"), "resp": v.get("resp")})
        self.esc_lbl.setVisible(show_esc)
        self.w["escJudge"].setVisible(show_esc)

    def _refresh_sev(self) -> None:
        f, db = self.form, self.db
        d = F.sev_draft(db, f)
        sv = R.sev_of(F._Scratch(db), d)
        for k in ("impact", "stage", "scope", "repeat"):
            val = sv["f"][k]
            b = self.sev_btn[k].button(int(val)) if isinstance(val, int) else None
            if b:
                self.sev_btn[k].blockSignals(True)
                b.setChecked(True)
                self.sev_btn[k].blockSignals(False)
            self.sev_val[k].setText(f"<b>{val}</b>")
        S = db.settings
        self.sev_note["impact"].setText("직접 선택" if f.touched.get("impact") else f"유형 ‘{d['type']}’ 기본값" if d["type"] else "불량유형을 고르면 정해집니다")
        self.sev_note["stage"].setText(f"발생처 ‘{d['source']}’ 기준 (자동)")
        self.sev_note["scope"].setText("직접 선택" if f.touched.get("scope") else "수량·비율 기준 자동")
        self.sev_note["repeat"].setText(f"동일 협력사·유형 {S.get('repeatWindow')}일 내 {sv['rp']['n']}회"
                                        f"{' · 대책 종결 후 재발' if sv['rp']['re'] else ''} (자동)")
        forced = f"강제 A: {', '.join(sv['forced'])}" if sv["forced"] else f"(A ≥ {S.get('sevA')} · B ≥ {S.get('sevB')} · C 그 미만)"
        self.sev_sum.setText(f"합계 <b style='font-size:16px'>{sv['score']}</b>점 &nbsp; 자동 판정 "
                             f"{badge(sv['auto'], 'sv' + sv['auto'])} <span style='color:{T["sub"]}'>{escape(forced)}</span>")
        self.reason.setVisible(bool(f.sev.get("override")))
        extra = " (NCR 발행 시 회신 불요 통보)" if sv["grade"] == "C" else ""
        self.sev_final.setText(f"최종 등급 {badge(sv['grade'], 'sv' + sv['grade'])} → 대응 수준 <b>{sv['resp']}</b>{extra}")

    def _contain_note(self) -> str:
        o = K.ct_tot(self.form.contain)
        t = f"합계 — 대상 {locale_num(o['T'])} · 선별 {locale_num(o['S'])} · 불량 {locale_num(o['N'])}"
        return t + (f" · 남음 {locale_num(o['left'])} EA" if o["T"] else "")

    # ---- 저장 · 삭제 ----
    def _collect_texts(self) -> None:
        for k in ("spec", "actual", "desc", "containment"):
            self.form.values[k] = self.w[k].toPlainText()
        o = self.w.get("owner")
        if isinstance(o, QComboBox):
            self.form.values["owner"] = o.currentText()

    def _show_missing(self, lack: list[str]) -> None:
        """빠진 필수 칸을 한 번에 알리고 첫 칸으로."""
        QMessageBox.warning(self, "저장 전 확인", need_text([F.NEED_DEFECT[k] for k in lack]))
        w = self.w["partNo" if lack[0] == "part" else lack[0]]
        self.show_widget(w)
        w.setFocus()

    def _built(self):
        """저장할 묶음 — 불량과, 이 창을 연 이슈 · 신속대응 · 검사의 연결."""
        b = F.build(self.db, self.form, new_id=self._new_id)
        if b.error:
            return b
        if self.issue_id:
            from ...domain import issue_form as IF
            b = IF.link_defect(self.db, b, self.issue_id)
        if self.qrqc_id:
            from ...domain import qrqc_form as QF
            b = QF.link_defect(self.db, b, self.qrqc_id)
        if self.insp_id:
            from ...domain import insp as IN
            b = IN.link_defect(self.db, b, self.insp_id)
        return b

    def save(self) -> bool:
        if self.ro:
            return False
        self._collect_texts()
        lack = F.missing(self.db, self.form)
        if lack:
            self._show_missing(lack)
            return False
        self.form.photos = self.photos.ids()
        b = again.build(self.db, self, "save", self._built, given=self._new_id)
        if b.error:
            QMessageBox.warning(self, "저장 전 확인", b.error)
            return False
        main = [("defects", b.record["id"])]
        if self.issue_id:
            main.append(("issues", self.issue_id))       # 이슈 연결 · '분류' 기록도 함께 저장돼야 함
        if self.qrqc_id:
            iid = (self.db.by_id("qrqcs", self.qrqc_id) or {}).get("issueId")
            main += [(c, k) for c, k, _ in b.changes if (c, k) in (("qrqcs", self.qrqc_id), ("issues", iid))]   # 신속대응 · 관련 이슈 연결도 함께
        if self.insp_id and self.db.by_id("inspections", self.insp_id):
            main.append(("inspections", self.insp_id))   # 검사 기록 연결도 함께 저장돼야 함
        ph = self.photos
        files = FileOps(put=photo_puts(ph, b.record["id"]), drop=list(ph.removed), replace=set(ph.dirty))
        ok, err, warns = save_changes(self.db, self.writer, b.changes, main=main, files=files)
        if not ok:
            if not self.form.rid:
                self._new_id = b.record["id"]     # 다시 저장하면 같은 기록을 고쳐 쓰고 빠진 연결만 다시 보냄
                if self.db.by_id("defects", self._new_id):
                    self.saved_any = True
                    err += "\n\n불량 기록은 저장됐습니다. 다시 저장하면 같은 불량에 빠진 연결만 더합니다 (새 불량이 또 생기지 않음)."
            QMessageBox.critical(self, "저장하지 못했습니다", err)
            return False
        self.saved_id = b.record["id"]
        self.saved_any = True
        ph.committed()
        msg = b.message
        d = self.db.by_id("defects", self.saved_id)
        offer = F.ncr_offer(self.db, d) if d else ""
        if (self.issue_id or self.qrqc_id) and b.action:
            offer, self.offer = "", (b.offer, b.action)
        self.notify(" · ".join(x for x in (msg, offer, *warns) if x))
        if warns:
            QMessageBox.information(self, "저장 알림", "\n".join(warns))
        self.accept()
        return True

    def delete(self) -> bool:
        rid = self.form.rid
        d = self.db.by_id("defects", rid) if rid else None
        if not d or self.ro:
            return False
        dlg = DeleteDialog(self.db, d, self)
        if dlg.exec() != QDialog.Accepted:
            return False
        ch = again.build(self.db, self.db, ("delete", "defects", rid), lambda: F.delete_changes(self.db, rid, del_ncr=dlg.del_ncr(), del_cases=dlg.del_cases()))
        from ..undo import Track
        t = Track(self.db, self.writer)
        ok, err, warns = t.save(ch, main=("defects", rid))
        if not ok:
            QMessageBox.critical(self, "삭제하지 못했습니다", err)
            return False
        extra = [c[1] for c in ch if c[2] is None and c[0] in ("ncrs", "cases")]
        msg = "불량 기록 1건을 삭제했습니다" + (f" (연결 문서 {len(extra)}건 포함)" if extra else "")
        self.notify(msg)
        t.offer(msg)                             # 10초 안에 되돌리기 (v6 offerUndo)
        self.saved_id = None
        self.accept()
        return True


class DeleteDialog(QDialog):
    """삭제 확인 (v6 delDefectDialog): 함께 지워지는 것 · 연결 문서 처리 · 확인 체크."""

    def __init__(self, db: Db, d: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("불량 기록을 삭제할까요?")
        Lk = F.links(db, d)
        v = QVBoxLayout(self)
        own = [f"불량 기록 — {d.get('date') or ''} {d.get('source') or ''} · {or_(d.get('partNo'), d.get('fgNo'), '-')} "
               f"{or_(d.get('partName'), d.get('fgName'), '')} · {d.get('type') or ''} {locale_num(F.num(d.get('qty')))}개"]
        if Lk["photos"]:
            own.append(f"사진 {Lk['photos']}장 (기록에서 빠짐 — 사진 파일은 남음)")
        if Lk["logs"]:
            own.append(f"조사 · 진행 기록 {Lk['logs']}건")
        if Lk["costs"] or Lk["claim"]:
            own.append(f"비용 {Lk['costs']}건" + (f" ({L.won(Lk['cost'])}원)" if Lk["cost"] else "") + (" · 구상(청구·회수) 기록" if Lk["claim"] else ""))
        if Lk["inv"]:
            own.append("귀책 조사 기록 (FAR 요청·회신 · 판정)")
        if Lk["ica"]:
            own.append("사내 대책 기록")
        v.addWidget(QLabel("<b>이 불량과 함께 삭제되는 기록</b><ul>" + "".join(f"<li>{escape(x)}</li>" for x in own) + "</ul>"))
        v.addWidget(QLabel("<b>연결된 문서 — 처리 방법을 고르세요</b>"))
        self._ncr = None
        self._cases: list[QRadioButton] = []
        if Lk["ncr"]:
            n = Lk["ncr"]["n"]
            self._ncr = self._opt(v, f"NCR {n.get('no') or ''} · {R.ncr_label(n)} · {n.get('reqType') or '8D 보고서'}", "NCR도 삭제",
                                  Lk["ncr"]["others"] > 0, f"다른 불량 {Lk['ncr']['others']}건도 이 NCR에 연결되어 있어 삭제할 수 없습니다. 연결만 해제됩니다.")
        for x in Lk["cases"]:
            c = x["c"]
            self._cases.append(self._opt(v, f"RCA {c.get('CaseNo') or ''} · {c.get('Stage') or ''} · {c.get('Title') or ''}", "RCA도 삭제",
                                         x["others"] > 0, f"다른 불량·NCR {x['others']}건도 이 RCA에 연결되어 있어 삭제할 수 없습니다. 연결만 해제됩니다."))
        if not Lk["ncr"] and not Lk["cases"]:
            v.addWidget(QLabel("연결된 NCR · RCA가 없습니다.", objectName="muted"))
        self.chk = QCheckBox("연결된 문서와 함께 삭제되는 내용을 확인했습니다")
        v.addWidget(self.chk)
        if db.server_files is None:
            v.addWidget(QLabel("삭제하기 전 DB 사본이 backup/db 에 있습니다 (이번 실행의 첫 저장 전).", objectName="muted"))
        h = QHBoxLayout()
        h.addStretch(1)
        no = QPushButton("취소")
        no.clicked.connect(self.reject)
        self.ok = QPushButton("삭제", enabled=False)
        self.ok.clicked.connect(self.accept)
        self.chk.toggled.connect(self.ok.setEnabled)
        h.addWidget(no)
        h.addWidget(self.ok)
        v.addLayout(h)

    def _opt(self, v, label, del_label, blocked, why) -> QRadioButton:
        box = QGroupBox(label)
        lay = QVBoxLayout(box)
        keep = QRadioButton("연결만 해제 — 문서는 그대로 남깁니다", checked=True)
        dl = QRadioButton(del_label)
        dl.setEnabled(not blocked)
        grp = QButtonGroup(box)
        grp.addButton(keep)
        grp.addButton(dl)
        lay.addWidget(keep)
        lay.addWidget(dl)
        if blocked:
            lay.addWidget(QLabel(why, objectName="muted"))
        v.addWidget(box)
        return dl

    def del_ncr(self) -> bool:
        return bool(self._ncr and self._ncr.isChecked())

    def del_cases(self) -> list[bool]:
        return [b.isChecked() for b in self._cases]
