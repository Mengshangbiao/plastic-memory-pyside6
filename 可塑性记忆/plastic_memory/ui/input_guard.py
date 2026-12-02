"""Keep derived UI updates out of an active native input-method composition."""

from plastic_memory.qt import QApplication, QEvent, QObject, QTimer


class InputGuard(QObject):
    def __init__(self, parent, on_commit):
        super().__init__(parent)
        self._widgets = []
        self._composing = set()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(on_commit)

    def watch(self, *widgets):
        for widget in widgets:
            self._widgets.append(widget)
            widget.installEventFilter(self)

    def editing(self, widget=None):
        widgets = [widget] if widget is not None else self._widgets
        return any(w in self._composing or w.hasFocus() for w in widgets)

    def commit(self):
        # Ask the platform IME to submit its preedit before reading form values.
        QApplication.inputMethod().commit()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.InputMethod:
            if event.preeditString():
                self._composing.add(obj)
            else:
                self._composing.discard(obj)
        elif event.type() == QEvent.Type.FocusOut:
            self._composing.discard(obj)
            self._timer.start(0)
        return False
