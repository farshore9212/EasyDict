"""Text from other programs -- selection, clipboard, screenshot -- for the query window."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QGuiApplication, QImage

from .i18n import tr
from .platform import ocr, selection
from .ui.screenshot import ScreenshotSession

if TYPE_CHECKING:
    from .app import EasydictApp

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff")


class TextCapture(QObject):
    def __init__(self, app: EasydictApp) -> None:
        super().__init__(app)
        self.app = app
        #: the screenshot being taken
        self.session: ScreenshotSession | None = None
        self._reading_selection = False
        self._restore_later = False         # the window was hidden for a screenshot
        self._ocr_seq = 0

    @property
    def busy(self) -> bool:
        return self.session is not None or self._reading_selection

    def close(self) -> None:
        if self.session is not None:
            self.session.close()
            self.session = None

    def clipboard_translate(self) -> None:
        """Translate the clipboard: text as is, an image (bitmap or a copied image file) via OCR."""
        clipboard = QGuiApplication.clipboard()
        mime = clipboard.mimeData()
        urls = mime.urls() if mime is not None and mime.hasUrls() else []
        text = clipboard.text().strip()
        image = clipboard.image() if mime is not None and mime.hasImage() else QImage()
        # A file copied in Explorer also shows up as text (its URL): check for it first,
        # moving the filesystem stat off the GUI thread so offline UNC paths cannot block UI.
        if len(urls) == 1 and urls[0].isLocalFile():
            local_path = urls[0].toLocalFile()
            if local_path.lower().endswith(IMAGE_SUFFIXES):
                self.app.selection_popup.hide()
                self._ocr_clipboard_file(local_path, fallback_text=text, fallback_image=image)
                return
        self._translate_clipboard_fallback(text, image)

    def _translate_clipboard_fallback(self, text: str, image: QImage) -> None:
        if text:
            self.app.show_for_text(ocr.join_soft_breaks(text))
            return
        if image.isNull():
            self.app.input_translate()
        else:
            self.app.selection_popup.hide()
            self._ocr_image(image, silent=False)

    def select_translate(self, from_popup: bool = False) -> None:
        if self._reading_selection:
            return
        self._reading_selection = True
        self.app.selection_popup.hide()
        restore = self.app.store.settings.restore_clipboard

        def done(text: Any) -> None:
            self._reading_selection = False
            if isinstance(text, Exception) or not text:
                if not from_popup:
                    self.app.input_translate()  # nothing selected: fall back to input translate
                return
            self.app.show_for_text(ocr.join_soft_breaks(text))

        self.app.run_bg(lambda: selection.get_selected_text(restore=restore), done)

    def snip_translate(self, silent: bool = False) -> None:
        if self.session is not None or self.app.quitting:
            return
        self.app.selection_popup.hide()
        was_visible = self.app.window.isVisible()
        # still pending: an earlier screenshot is being recognised, and this one supersedes it
        self._restore_later = was_visible or self._restore_later
        self.app.window.suppress_auto_hide = True
        self.app.window.hide()
        session = ScreenshotSession(self.app.palette.accent, self)
        self.session = session

        def finished(img: QImage) -> None:
            self.session = None
            session.deleteLater()
            self.app.window.suppress_auto_hide = False
            if silent:      # its result goes to the clipboard: nothing else brings the window back
                self._restore_window()
            self._ocr_image(img, silent)

        def cancelled() -> None:
            self.session = None
            session.deleteLater()
            self.app.window.suppress_auto_hide = False
            self._restore_window(activate=not silent)

        def start_snip() -> None:
            if not self.app.quitting and self.session is session:
                session.start()

        session.finished.connect(finished)
        session.cancelled.connect(cancelled)
        # give the window time to disappear before grabbing the screen
        QTimer.singleShot(150 if was_visible else 10, self, start_snip)

    def _restore_window(self, activate: bool = False) -> None:
        """Show the window again if a screenshot hid it."""
        restore, self._restore_later = self._restore_later, False
        if restore and not self.app.quitting and not self.app.window.isVisible():
            if activate:
                self.app.window.show_at(None)
            else:
                self.app.window.show_inactive()

    def _start_recognition(self) -> tuple[int, Callable[[QImage], str]]:
        """A number for :meth:`_ocr_done` (newer requests make this one stale) and the OCR call
        with the current settings, for a worker thread."""
        s = self.app.store.settings
        # The user's languages choose the engine (RapidOCR when its model reads them) and the
        # Windows recognizer (a CJK one wins: it also reads Latin) unless one is chosen.
        engine, langs, merge, language = s.ocr_engine, [s.first_language, s.second_language], s.ocr_merge_lines, s.ocr_language
        ocr.preload(engine)  # imports on the GUI thread, not in run_bg's worker
        self._ocr_seq += 1
        # Pass QImage directly so RapidOCR reads RGB888 without PNG encode/decode and
        # image prep/scaling runs off the GUI thread.
        return self._ocr_seq, lambda img: ocr.recognize(img, engine, langs=langs, merge=merge, language=language)

    def _ocr_image(self, img: QImage, silent: bool) -> None:
        seq, recognize = self._start_recognition()
        self.app.run_bg(lambda: recognize(img), lambda r: self._ocr_done(r, silent, seq))

    def _ocr_clipboard_file(self, path: str, fallback_text: str, fallback_image: QImage) -> None:
        seq, recognize = self._start_recognition()

        def work() -> tuple[bool, str]:
            if not os.path.isfile(path):
                return False, ""
            img = QImage(path)
            if img.isNull():
                return True, ""
            return True, recognize(img)

        def done(res: Any) -> None:
            if seq != self._ocr_seq:
                return
            if isinstance(res, Exception):
                self._ocr_done(res, False, seq)
                return
            exists, text = res
            if not exists:
                self._translate_clipboard_fallback(fallback_text, fallback_image)
                return
            self._ocr_done(text, False, seq)

        self.app.run_bg(work, done)

    def _ocr_done(self, result: Any, silent: bool, seq: int | None = None) -> None:
        if seq is not None and seq != self._ocr_seq:
            return
        if isinstance(result, Exception):
            self._restore_window()
            self.app.notify(tr("文字识别失败：{result}").format(result=result))
            return
        text = (result or "").strip()
        if not text:
            self._restore_window()
            self.app.notify(tr("没有识别到文字"))
            return
        self._restore_later = False
        s = self.app.store.settings
        if silent:
            QGuiApplication.clipboard().setText(text)
            self.app.notify(tr("识别的文字已复制到剪贴板：\n") + text[:80])
            return
        if s.auto_copy_ocr_text:
            QGuiApplication.clipboard().setText(text)
        self.app.show_for_text(text, query=s.auto_query_ocr)
