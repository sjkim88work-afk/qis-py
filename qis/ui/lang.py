"""영문 화면 — 화면 부품 (QLabel · 단추 · 고르기 상자 · 표 …) 에 글을 넣는 순간에 영문으로 바꿈 (사전: qis/i18n.py).

install() 은 영문으로 켤 때만, 화면을 만들기 전에 한 번 부른다. 한국어로 켜면 아무것도 바뀌지 않는다.
  · 넣기 (setText · addItem · setWindowTitle …): 영문으로 보이고, 원래 한국어는 부품에 기억해 둔다.
  · 꺼내기 (text() · currentText() · itemText()): 원래 한국어를 돌려준다 — 화면에서 읽어 저장하는 값이 바뀌지 않게.
  · 입력 칸 (QLineEdit · QPlainTextEdit) 의 내용은 건드리지 않는다. 표 칸은 그릴 때만 바꾼다 (모델 값은 그대로).
"""
from __future__ import annotations

from PySide6 import QtWidgets as W
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction

from .. import i18n
from ..i18n import tr, tr_html

_KO = "_ko"                                  # 부품에 기억하는 원래 글 (동적 속성 이름)
_ITEM_KO = Qt.UserRole + 77                  # 고르기 상자 항목의 원래 글
_DONE = [False]


def saved() -> str:
    """이 PC 에 기억한 언어 (없으면 한국어)."""
    from .fit import _settings
    v = str(_settings().value("ui/lang", i18n.DEFAULT) or i18n.DEFAULT)
    return v if v in i18n.LANGS else i18n.DEFAULT


def save(name: str) -> None:
    from .fit import _settings
    s = _settings()
    s.setValue("ui/lang", name if name in i18n.LANGS else i18n.DEFAULT)
    s.sync()


def start(name: str) -> None:
    """언어를 정하고, 영문이면 화면 부품에 끼워 넣음."""
    if i18n.use(name) != "ko" and not _DONE[0]:
        _DONE[0] = True
        install()


def _pair(cls, setter: str, getter: str | None, key: str = _KO) -> None:
    """setter 로 넣는 글을 바꾸고, getter 는 원래 글을 돌려줌."""
    raw_set = getattr(cls, setter)

    def put(self, t, *a):
        en = tr(t)
        if getter:
            self.setProperty(key, t if en != t else None)
        return raw_set(self, en, *a)
    setattr(cls, setter, put)
    if getter:
        raw_get = getattr(cls, getter)

        def get(self):
            now = raw_get(self)
            ko = self.property(key)
            return ko if ko and tr(ko) == now else now
        setattr(cls, getter, get)


def _ctor(cls, setter: str, names: tuple[str, ...] = ("text",)) -> None:
    """생성자의 글 인자 — 만들고 나서 넣는 것과 같게 (원래 글도 기억)."""
    raw = cls.__init__

    def init(self, *a, **k):
        t = next((x for x in a if isinstance(x, str)), None)
        for n in names:
            t = t if t is not None else k.get(n)
        if "toolTip" in k:
            k["toolTip"] = tr(k["toolTip"])
        raw(self, *a, **k)
        if isinstance(t, str) and tr(t) != t:
            getattr(cls, setter)(self, t)
    cls.__init__ = init


def _read_only() -> None:
    """읽기만 하는 칸 (보기 전용 창의 구분 · 상태) — 보이는 글만 영문, text() 는 원래 글. 고칠 수 있는 칸은 그대로."""
    E = W.QLineEdit
    raw_ro, raw_set, raw_get, raw_init = E.setReadOnly, E.setText, E.text, E.__init__

    def text(self):
        now = raw_get(self)
        ko = self.property(_KO)
        return ko if ko and tr(ko) == now else now

    def show(self, t):
        en = tr(t) if self.isReadOnly() else t
        self.setProperty(_KO, t if en != t else None)
        raw_set(self, en)

    def setReadOnly(self, v):
        t = text(self)
        raw_ro(self, v)
        if tr(t) != t:
            show(self, t)

    def init(self, *a, **k):
        raw_init(self, *a, **k)
        if k.get("readOnly"):
            show(self, raw_get(self))
    E.text, E.setText, E.setReadOnly, E.__init__ = text, show, setReadOnly, init


def _args(cls, name: str, static: bool = False) -> None:
    """글 인자를 모두 바꿔서 부름 (제목 · 안내 글처럼 다시 읽지 않는 것)."""
    raw = getattr(cls, name)

    def call(*a, **k):
        return raw(*[tr(x) if isinstance(x, str) else x for x in a], **{n: tr(x) if isinstance(x, str) else x for n, x in k.items()})
    setattr(cls, name, staticmethod(call) if static else call)


def _combo() -> None:
    C = W.QComboBox
    add, ins, set_text, item_text, cur = C.addItem, C.insertItem, C.setItemText, C.itemText, C.currentText
    find, set_cur = C.findText, C.setCurrentText

    made = C.__init__

    def init(self, *a, **k):
        if "toolTip" in k:
            k["toolTip"] = tr(k["toolTip"])
        made(self, *a, **k)
    C.__init__ = init

    def remember(self, i, t):
        if tr(t) != t:
            self.setItemData(i, t, _ITEM_KO)

    def addItem(self, *a):
        t = next((x for x in a if isinstance(x, str)), "")
        n = self.count()
        k = next((i for i, x in enumerate(a) if isinstance(x, str)), None)
        add(self, *[tr(x) if i == k else x for i, x in enumerate(a)])
        if self.count() > n:
            remember(self, self.count() - 1, t)

    def addItems(self, ts):
        for t in ts:
            addItem(self, t)

    def insertItem(self, at, *a):
        k = next((i for i, x in enumerate(a) if isinstance(x, str)), None)
        ins(self, at, *[tr(x) if i == k else x for i, x in enumerate(a)])
        if k is not None:
            remember(self, min(max(at, 0), self.count() - 1), a[k])

    def setItemText(self, i, t):
        set_text(self, i, tr(t))
        self.setItemData(i, t if tr(t) != t else None, _ITEM_KO)

    def itemText(self, i):
        return self.itemData(i, _ITEM_KO) or item_text(self, i)

    def currentText(self):
        now = cur(self)
        if not self.isEditable():
            i = self.currentIndex()
            return itemText(self, i) if i >= 0 else now
        for i in range(self.count()):                    # 적을 수 있는 상자: 목록에서 고른 글이면 원래 글
            if item_text(self, i) == now:
                return itemText(self, i)
        return now

    def findText(self, t, *a):
        i = find(self, t, *a)
        return i if i >= 0 else find(self, tr(t), *a)

    def setCurrentText(self, t):
        i = findText(self, t)
        if i >= 0:
            self.setCurrentIndex(i)
        else:
            set_cur(self, t)

    for f in (addItem, addItems, insertItem, setItemText, itemText, currentText, findText, setCurrentText):
        setattr(C, f.__name__, f)


def _message_box() -> None:
    M = W.QMessageBox
    for n in ("information", "warning", "critical", "question", "about"):
        _args(M, n, static=True)
    raw = M.__init__

    def init(self, *a, **k):
        raw(self, *[tr(x) if isinstance(x, str) else x for x in a], **{n: tr(x) if isinstance(x, str) else x for n, x in k.items()})
    M.__init__ = init
    for n in ("setText", "setInformativeText", "setDetailedText", "addButton", "setCheckBox"):
        _args(M, n)


class _TextDelegate(W.QStyledItemDelegate):
    """따로 그리지 않는 표 · 목록의 칸 글 (보이는 글만 — 모델 값은 그대로)."""

    def displayText(self, value, locale):
        return tr(value) if isinstance(value, str) else super().displayText(value, locale)


def _tables() -> None:
    for cls in (W.QTableWidget, W.QListWidget):
        raw = cls.__init__

        def init(self, *a, _raw=raw, **k):
            _raw(self, *a, **k)
            d = _TextDelegate(self)
            self.setItemDelegate(d)
        cls.__init__ = init
    T = W.QTableWidget
    labels, header = T.setHorizontalHeaderLabels, T.setHorizontalHeaderItem

    def setHorizontalHeaderLabels(self, ts):
        labels(self, [tr(t) for t in ts])

    def setHorizontalHeaderItem(self, c, it):
        it.setText(tr(it.text()))
        header(self, c, it)
    T.setHorizontalHeaderLabels, T.setHorizontalHeaderItem = setHorizontalHeaderLabels, setHorizontalHeaderItem

    # 표 칸의 도움말 (QTableWidgetItem.setToolTip) 은 모델 값 — 뜰 때 바꿈
    I = W.QTableWidgetItem
    tip = I.setToolTip
    I.setToolTip = lambda self, t: tip(self, tr(t))


def install() -> None:
    for cls in (W.QLabel, W.QPushButton, W.QToolButton, W.QCheckBox, W.QRadioButton):
        _pair(cls, "setText", "text")
    for cls in (W.QLabel, W.QPushButton, W.QCheckBox, W.QRadioButton):
        _ctor(cls, "setText")
    _pair(W.QGroupBox, "setTitle", "title")
    _ctor(W.QGroupBox, "setTitle", ("title",))
    _pair(W.QWidget, "setWindowTitle", "windowTitle", "_koTitle")
    raw = W.QDialog.__init__

    def dialog(self, *a, **k):
        t = k.pop("windowTitle", None)
        raw(self, *a, **k)
        if t is not None:
            self.setWindowTitle(t)
    W.QDialog.__init__ = dialog
    for n in ("setToolTip", "setStatusTip", "setAccessibleName"):
        _args(W.QWidget, n)
    for cls in (W.QLineEdit, W.QPlainTextEdit, W.QTextEdit):
        _args(cls, "setPlaceholderText")
        init = cls.__init__

        def edit(self, *a, _raw=init, **k):
            if "placeholderText" in k:
                k["placeholderText"] = tr(k["placeholderText"])
            _raw(self, *a, **k)
        cls.__init__ = edit
    _read_only()
    _args(W.QAbstractSpinBox, "setSpecialValueText")
    _args(W.QFormLayout, "addRow")
    _args(W.QTabWidget, "addTab")
    _args(W.QTabWidget, "setTabText")
    _pair(QAction, "setText", "text")
    menu_add = W.QMenu.addAction

    def addAction(self, *a, **k):
        t = next((x for x in a if isinstance(x, str)), None)
        act = menu_add(self, *[tr(x) if isinstance(x, str) else x for x in a], **k)
        if t is not None and isinstance(act, QAction) and tr(t) != t:
            act.setProperty(_KO, t)
        return act
    W.QMenu.addAction = addAction
    _args(W.QMenu, "addMenu")
    _args(W.QToolTip, "showText", static=True)
    for n in ("getOpenFileName", "getOpenFileNames", "getExistingDirectory"):
        _args(W.QFileDialog, n, static=True)
    _file_save()
    for n in ("getText", "getMultiLineText", "getItem"):
        _input(n)
    _combo()
    _message_box()
    _tables()


def _file_save() -> None:
    raw = W.QFileDialog.getSaveFileName

    def call(parent=None, caption="", dir="", filter="", *a, **k):       # noqa: A002 (Qt 이름) — 파일 이름 (dir) 은 바꾸지 않음
        return raw(parent, tr(caption), dir, tr(filter), *a, **k)
    W.QFileDialog.getSaveFileName = staticmethod(call)


def _input(name: str) -> None:
    raw = getattr(W.QInputDialog, name)

    def call(parent, title, label, *a, **k):                             # 처음 값 (a) 은 바꾸지 않음
        return raw(parent, tr(title), tr(label), *a, **k)
    setattr(W.QInputDialog, name, staticmethod(call))


def _texts(rows) -> set[str]:
    out: set[str] = set()

    def walk(v) -> None:
        if isinstance(v, str):
            if i18n.has_ko(v):
                out.add(v)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
    walk(rows)
    return out


_SETS: dict[str, set[str]] = {}               # 기록 묶음 → 적힌 한글


def refresh(db, colls=None) -> None:
    """기록에 적힌 한글 (사용자가 적은 글 · 이름) 을 모음 — 번역하지 않고 그대로 보일 것. colls: 바뀐 묶음만."""
    if not i18n.on():
        return
    for k in (set(colls) & set(db.c) if colls is not None else db.c):
        _SETS[k] = _texts(db.c[k])
    _SETS["settings"] = _texts(db.settings)
    if colls is None or "bom" in colls or "settings" in colls:
        _SETS["bom"] = _texts(db.bom)
    i18n.keep(set().union(*_SETS.values()))


def watch(db) -> None:
    """기록의 글을 읽어 두고, 저장할 때마다 다시 읽음 (영문일 때만)."""
    if not i18n.on():
        return
    _SETS.clear()
    refresh(db)
    db.listeners.insert(0, lambda colls: refresh(db, colls))


__all__ = ["install", "refresh", "save", "saved", "start", "tr", "tr_html", "watch"]
